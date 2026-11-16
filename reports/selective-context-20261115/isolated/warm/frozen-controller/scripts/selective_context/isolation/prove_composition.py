"""Actual pinned OpenCode -> authored local Responses stub; never real credentials/network."""
import http.server
import json
import os
from pathlib import Path
import sys
import subprocess
import threading
import time

sys.path.insert(0,'/harness')
from container_common import BINARY, EXPECTED_BINARY_SHA, PrivateServer, sha  # noqa: E402

OUT=Path('/proof')
SOURCE='def chosen(value):\n    return value + "' + 'NATIVE_CONTEXT_SENTINEL_' * 40 + '"\n'
requests=[]


def events_for(item, function=False):
    response={'id':f'resp_fixture_{len(requests)}','object':'response','created_at':int(time.time()),
              'status':'completed','model':'gpt-6.1-sol','output':[item],
              'usage':{'input_tokens':7,'output_tokens':3,'input_tokens_details':{'cached_tokens':0},
                       'output_tokens_details':{'reasoning_tokens':0}}}
    events=[{'type':'response.created','response':{**response,'status':'in_progress','output':[]}},
            {'type':'response.output_item.added','output_index':0,'item':{**item,'status':'in_progress',**({'arguments':''} if function else {'content':[]})}}]
    if function:
        events += [{'type':'response.function_call_arguments.delta','item_id':item['id'],'output_index':0,'delta':item['arguments']},
                   {'type':'response.function_call_arguments.done','item_id':item['id'],'output_index':0,'arguments':item['arguments']}]
    else:
        events += [{'type':'response.content_part.added','item_id':item['id'],'output_index':0,'content_index':0,'part':{'type':'output_text','text':'','annotations':[]}},
                   {'type':'response.output_text.delta','item_id':item['id'],'output_index':0,'content_index':0,'delta':'AUTHORED_DONE'},
                   {'type':'response.output_text.done','item_id':item['id'],'output_index':0,'content_index':0,'text':'AUTHORED_DONE'}]
    return events+[{'type':'response.output_item.done','output_index':0,'item':item},
                   {'type':'response.completed','response':response}]


class Stub(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))))
        requests.append(body)
        (OUT/'wire.json').write_text(json.dumps(requests,indent=2))
        if len(requests)==1:
            tool=next(t for t in body['tools'] if t.get('type')=='function' and t['name'].split('_')[-1]=='read')
            item={'type':'function_call','id':'fc_fixture_read','call_id':'call_fixture_read',
                  'name':tool['name'],'arguments':json.dumps({'path':'fixture.py'}),'status':'completed'}
            events=events_for(item,True)
        else:
            item={'type':'message','id':'msg_fixture_done','role':'assistant','status':'completed',
                  'content':[{'type':'output_text','text':'AUTHORED_DONE','annotations':[]}]}
            events=events_for(item)
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.end_headers()
        for event in events:
            self.wfile.write(('data: '+json.dumps(event)+'\n\n').encode())
        self.wfile.flush()


def main():
    work=OUT/'workspace'
    work.mkdir()
    (work/'fixture.py').write_text(SOURCE)
    subprocess.run(['git', 'init', '-q', str(work)], check=True)
    plugin=OUT/'recorder'
    plugin.mkdir()
    (plugin/'package.json').write_text('{"type":"module","exports":"./index.js"}')
    server_stub=http.server.ThreadingHTTPServer(('127.0.0.1',0),Stub)
    threading.Thread(target=server_stub.serve_forever,daemon=True).start()
    address=f'http://127.0.0.1:{server_stub.server_port}/authored'
    (plugin/'index.js').write_text('''import {appendFileSync} from 'node:fs';
export default {id:'cami.authored_composition',setup:async(api)=>{
 await api.session.hook('context',event=>{
  appendFileSync('/proof/context.jsonl',JSON.stringify({sessionID:event.sessionID,model:event.model,agent:event.agent,messages:event.messages,system:event.system,options:event.options})+'\\n');
  if (!process.env.CAMI_AUTHORED_NATIVE) event.options.truncation='disabled';
 });
 await api.session.hook('http.request',event=>{event.request=new Request(ADDRESS,event.request);});
}};'''.replace('ADDRESS',json.dumps(address)))
    environment={k:v for k,v in os.environ.items() if not k.startswith(('OPENCODE_','OPENAI_','CODEX_','ANTHROPIC_'))}
    for key,suffix in [('XDG_CONFIG_HOME','config'),('XDG_DATA_HOME','data'),('XDG_CACHE_HOME','cache'),('XDG_STATE_HOME','state'),('OPENCODE_TEST_HOME','home')]:
        path=Path('/tmp/authored-composition')/suffix
        path.mkdir(parents=True,exist_ok=True)
        environment[key]=str(path)
    environment.update(OPENCODE_DB='/tmp/authored-composition/synthetic-only.sqlite3',
                       OPENCODE_CONFIG_PROJECT_DISABLE='1',OPENCODE_DISABLE_MODELS_FETCH='1',
                       OPENCODE_DISABLE_CLAUDE_CODE='1',OPENCODE_DISABLE_AUTOUPDATE='1')
    model={'modelID':'gpt-6.1-sol','package':'@opencode/ai/providers/openai/responses',
           'variants':[{'id':'high','settings':{'reasoningEffort':'high'}}],
           'capabilities':{'tools':True,'input':['text'],'output':['text'],
                           'reasoning':{'supported':True,'effort':['high']}}}
    configuration={'model':'openai/gpt-6.1-sol#high','update':'disable','share':'disabled',
                   'warming':False,'snapshots':False,'compaction':{'auto':False},
                   'plugins':[str(plugin)],
                   'agents':{'research':{'mode':'primary','steps':3,
                             'system':'Authored local composition control. Follow the user task.'}},
                   'providers':{'openai':{'settings':{'transport':'http','encoding':'none'},
                                          'models':{'gpt-6.1-sol':model}}}}
    native = os.environ.get('CAMI_AUTHORED_NATIVE') == '1'
    if native:
        configuration['plugins'].insert(0, '/opt/cami-context')
        environment['CAMI_CONTEXT_PROFILES'] = str(OUT / 'profiles')
    config=Path(environment['XDG_CONFIG_HOME'])/'opencode/opencode.json'
    config.parent.mkdir()
    config.write_text(json.dumps(configuration))
    private=Path('/tmp/authored-composition/private')
    private.mkdir()
    assert sha(BINARY)==EXPECTED_BINARY_SHA
    server=PrivateServer(environment,work,private)
    try:
        server.wait_ready()
        server.request('POST','/api/credential',{'integrationID':'openai','value':{
            'type':'oauth','methodID':'chatgpt-headless','refresh':'SYNTHETIC_REFRESH_NOT_A_CREDENTIAL',
            'access':'SYNTHETIC_ACCESS_NOT_A_CREDENTIAL','expires':4102444800000},'activate':True})
        session=server.request('POST','/api/session',{'location':{'directory':str(work)},'title':'Authored context composition',
            'agent':'research','model':{'providerID':'openai','id':'gpt-6.1-sol','variant':'high'}})['data']
        if native:
            profiles = OUT / 'profiles'
            profiles.mkdir()
            (profiles / (session['id'] + '.json')).write_text(json.dumps({
                'schema':'cami-native-context/1', 'sessionID':session['id'],
                'activation':'authored-control', 'workspace':str(work),
                'state':str(OUT/'memory'), 'task':'Read fixture.py using the native read tool, then finish.', 'budget':1800,
                'mode':'incremental', 'model':'openai/gpt-6.1-sol#high',
                'auditFile':str(OUT/'projection.jsonl')}))
        server.request('POST',f"/api/session/{session['id']}/prompt",{'text':'Read fixture.py using the native read tool, then finish.'})
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            result=server.request('GET',f"/api/session/{session['id']}")['data']
            if result.get('outcome') in ['succeeded','failed','interrupted'] and result.get('time',{}).get('idle'):
                break
            time.sleep(.1)
        messages=server.request('GET',f"/api/session/{session['id']}/message?order=asc&limit=100")['data']
        (OUT/'messages.json').write_text(json.dumps(messages,indent=2))
        assert len(requests)==2 and result['outcome']=='succeeded'
        outputs=[x for x in requests[1]['input'] if x.get('type')=='function_call_output']
        assert outputs and outputs[0]['call_id']=='call_fixture_read'
        if native:
            assert '[CAMI repeated fixture.py:1-2;' in outputs[0]['output']
            assert 'NATIVE_CONTEXT_SENTINEL' not in outputs[0]['output']
            wire_text = json.dumps(requests[1]['input'])
            assert wire_text.count('NATIVE_CONTEXT_SENTINEL_') == 40
            audits = [json.loads(line) for line in (OUT/'projection.jsonl').read_text().splitlines()]
            assert len(audits) == 2 and all(a['status'] == 'projected' for a in audits)
            assert audits[1]['removals'] and audits[1]['reusedLines'] >= 2
        else:
            assert 'NATIVE_CONTEXT_SENTINEL' in outputs[0]['output']
        assert ('truncation' not in requests[1]) if native else requests[1]['truncation']=='disabled'
        (OUT/'result.json').write_text(json.dumps({'passed':True,'binary_sha256':EXPECTED_BINARY_SHA,
            'provider_requests_to_authored_stub':len(requests),'real_model_calls':0,'real_credentials_read':False,
            'network':'none','native_read_in_actual_next_wire_input':True,'call_id_preserved':True,
            'truncation_disabled_serialized':not native, 'provider_default_truncation':native,
            'source_projection_enabled':native,
            'full_source_once_and_native_reference':native},indent=2))
    finally:
        server.stop()
        server_stub.shutdown()


if __name__=='__main__':
    main()
