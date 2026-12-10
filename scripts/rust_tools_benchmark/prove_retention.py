"""Offline product projection/recall on two ordinary turns, no real provider."""
import argparse
import http.server
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time


def inside():
    sys.path.insert(0, '/opt/harness')
    from container_common import PrivateServer, sha, BINARY, EXPECTED_BINARY_SHA
    loader = importlib.util.spec_from_file_location('composition', '/opt/composition.py')
    composition = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(composition)
    out = Path('/proof')
    work = Path('/workspace')
    historical = 'HISTORICAL λ\r\n' + '# exact original evidence\n' * 700
    (work / 'fixture.py').write_text(historical, newline='')
    wire = []
    composition.requests = wire

    class Stub(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def do_POST(self):
            wire.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
            index = len(wire)
            if index in (1, 3):
                import re
                name = 'shell' if index == 1 else 'code_tools_code_history'
                tool = next(t for t in wire[-1]['tools'] if t.get('type') == 'function' and t['name'] == name)
                if index == 1:
                    arguments = {'command': 'cat fixture.py', 'workdir': '/workspace'}
                else:
                    match = re.search(r'code_history\(ref=\\"([a-f0-9]{64})\\"', json.dumps(wire[-1]))
                    if not match:
                        raise ValueError('outgoing archive receipt missing')
                    arguments = {'ref': match.group(1), 'max_bytes': 131072}
                turn = 1 if index == 1 else 2
                item = {'type': 'function_call', 'id': f'fc_boundary_{turn}', 'call_id': f'call_boundary_{turn}',
                        'name': tool['name'], 'arguments': json.dumps(arguments), 'status': 'completed'}
                events = composition.events_for(item, True)
            else:
                item = {'type': 'message', 'id': f'msg_boundary_{index}', 'role': 'assistant', 'status': 'completed',
                        'content': [{'type': 'output_text', 'text': 'AUTHORED_DONE', 'annotations': []}]}
                events = composition.events_for(item)
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.end_headers()
            for event in events:
                self.wfile.write(('data: ' + json.dumps(event) + '\n\n').encode())
            self.wfile.flush()

    stub = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Stub)
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    plugin = out / 'recorder'
    plugin.mkdir()
    (plugin / 'package.json').write_text('{"type":"module","exports":"./index.js"}')
    address = f'http://127.0.0.1:{stub.server_port}/authored'
    (plugin / 'index.js').write_text('''import {appendFileSync} from 'node:fs';
const record=(file,value)=>appendFileSync('/proof/'+file,JSON.stringify(value)+'\\n');
export default {id:'cami.boundary_observation',setup:async(api)=>{
 const listen=(async()=>{
  const stream=await api.event.subscribe({types:['session.idle','session.execution.succeeded','session.execution.interrupted','session.execution.failed','session.compaction.ended']});
  record('events.jsonl',{kind:'subscription',asyncIterable:typeof stream?.[Symbol.asyncIterator]==='function'});
  for await(const event of stream){
   record('events.jsonl',{kind:'event',event});
   const sid=event?.data?.sessionID??event?.sessionID;
   if(sid){
    try{record('events.jsonl',{kind:'event_snapshot',eventType:event.type,sessionID:sid,raw:await api.session.context({sessionID:sid}),session:await api.session.get({sessionID:sid})});}
    catch(error){record('events.jsonl',{kind:'snapshot_error',error:String(error)});}
   }
  }
 })().catch(error=>record('events.jsonl',{kind:'subscription_error',error:String(error)}));
 const shapes=(value,p='',found=[])=>{
  if(value===undefined){found.push({path:p,kind:'undefined'});return found;}
  if(!value||typeof value!=='object')return found;
  const proto=Object.getPrototypeOf(value);
  const chain=[];for(let q=proto;q&&q!==Object.prototype;q=Object.getPrototypeOf(q)){chain.push(Reflect.ownKeys(q).map(k=>({key:String(k),type:typeof k,getter:!!Object.getOwnPropertyDescriptor(q,k).get})));}
  if(!Array.isArray(value)&&proto!==Object.prototype&&proto!==null)found.push({path:p,kind:'prototype',name:proto?.constructor?.name,chain,nonenumerable:Reflect.ownKeys(value).filter(k=>!Object.getOwnPropertyDescriptor(value,k).enumerable).map(String),keys:Reflect.ownKeys(proto).map(String),parentKeys:Reflect.ownKeys(Object.getPrototypeOf(proto)||{}).map(String)});
  for(const key of Reflect.ownKeys(value)){
   const d=Object.getOwnPropertyDescriptor(value,key);
   if(typeof key!=='string'||d.get||d.set)found.push({path:p+'/'+String(key),kind:'descriptor'});
   if('value'in d)shapes(d.value,p+'/'+String(key),found);
  }
  return found;
 };
 await api.session.hook('context',async event=>{
  const raw=await api.session.context({sessionID:event.sessionID});
  const session=await api.session.get({sessionID:event.sessionID});
  record('context.jsonl',{sessionID:event.sessionID,raw,session,messages:event.messages,shapeFacts:shapes(event.messages),undefinedShape:JSON.parse(JSON.stringify(event.messages,(key,value)=>value===undefined?'UNDEFINED_PRODUCER_FIELD':value)),inventory:await api.plugin.list(),tools:event.tools,app:api.app,model:event.model,agent:event.agent});
 });
 await api.session.hook('http.request',event=>{event.request=new Request(ADDRESS,event.request);});
}};'''.replace('ADDRESS', json.dumps(address)))
    import hashlib
    files = [plugin / 'package.json', plugin / 'index.js']
    trust = out / 'trust.json'
    trust.write_text(json.dumps({'version': 1, 'adapters': [{'source': str(plugin), 'entry': str(plugin / 'index.js'), 'files': [{'path': str(f), 'sha256': hashlib.sha256(f.read_bytes()).hexdigest()} for f in files], 'contract': 'identity-preserving-permissions/1', 'closure_complete': True, 'operator_attestation': 'Authored static local observation closure; context read-only, HTTP request routes only to offline stub, no permission hooks.'}]}))
    trusted = json.loads(trust.read_text())
    trusted['adapters'].extend(json.loads(Path('/opt/task-env-trust.json').read_text())['adapters'])
    trust.write_text(json.dumps(trusted))
    root = Path('/tmp/boundary')
    root.mkdir()
    environment = {k: v for k, v in os.environ.items() if not k.startswith(('OPENCODE_', 'OPENAI_', 'CODEX_', 'ANTHROPIC_', 'CAMI_'))}
    for key, name in [('XDG_CONFIG_HOME', 'config'), ('XDG_DATA_HOME', 'data'), ('XDG_CACHE_HOME', 'cache'),
                      ('XDG_STATE_HOME', 'state'), ('OPENCODE_TEST_HOME', 'home')]:
        path = root / name
        path.mkdir()
        environment[key] = str(path)
    model = {'modelID': 'gpt-6.1-sol', 'package': '@opencode/ai/providers/openai/responses',
             'variants': [{'id': 'high', 'settings': {'reasoningEffort': 'high'}}],
             'capabilities': {'tools': True, 'input': ['text'], 'output': ['text'],
                              'reasoning': {'supported': True, 'effort': ['high']}}}
    config = {'model': 'openai/gpt-6.1-sol#high', 'warming': False, 'snapshots': False,
              'update': 'disable', 'share': 'disabled', 'compaction': {'auto': False},
              'plugins': [str(plugin), '/opt/task-env-plugin', '/opt/working_set_plugin'], 'mcp': {'servers': {'code_tools': {'type': 'local', 'command': ['/opt/cami-code-tools', '--root', '/workspace', '--profile', 'working-set', '--history-root', '/tmp/boundary/archive'], 'cwd': '/workspace', 'codemode': False}}}, 'permissions': [{'action': '*', 'resource': '*', 'effect': 'allow'}],
              'agents': {'research': {'mode': 'primary', 'steps': 8, 'system': 'Authored offline boundary control.'}},
              'providers': {'openai': {'settings': {'transport': 'http', 'encoding': 'none'}, 'models': {'gpt-6.1-sol': model}}}}
    path = root / 'config/opencode/opencode.json'
    path.parent.mkdir()
    path.write_text(json.dumps(config))
    environment.update(OPENCODE_DB=str(root / 'synthetic-only.sqlite3'), OPENCODE_CONFIG=str(path),
                       OPENCODE_CONFIG_DIR=str(path.parent), OPENCODE_CONFIG_PROJECT_DISABLE='1',
                       OPENCODE_DISABLE_MODELS_FETCH='1', OPENCODE_DISABLE_CLAUDE_CODE='1', OPENCODE_DISABLE_AUTOUPDATE='1')
    overlay = root / 'task-proxy-env.json'
    overlay.write_text('{}')
    environment.update(CAMI_TASK_PROXY_ENV_FILE=str(overlay), CAMI_TASK_PROXY_AUDIT_FILE=str(out / 'task-proxy-audit.jsonl'), CAMI_RETENTION_TOOL_PREFIX='code_tools_')
    environment.update(CAMI_RETENTION_BINARY='/opt/cami-code-tools', CAMI_RETENTION_ROOT='/workspace', CAMI_RETENTION_ARCHIVE='/tmp/boundary/archive', CAMI_RETENTION_TRUST_MANIFEST=str(trust))
    private = root / 'private'
    private.mkdir()
    assert sha(BINARY) == EXPECTED_BINARY_SHA
    server = PrivateServer(environment, work, private)
    snapshots = []
    try:
        server.wait_ready()
        server.request('POST', '/api/credential', {'integrationID': 'openai', 'value': {
            'type': 'oauth', 'methodID': 'chatgpt-headless', 'refresh': 'SYNTHETIC_REFRESH_NOT_A_CREDENTIAL',
            'access': 'SYNTHETIC_ACCESS_NOT_A_CREDENTIAL', 'expires': 4102444800000}, 'activate': True})
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            entries = server.request('GET', '/api/plugin?location%5Bdirectory%5D=%2Fworkspace')['data']
            if all(any(x.get('id') == name and x.get('state', {}).get('status') == 'active' for x in entries) for name in ['cami.boundary_observation', 'cami.working_set']):
                break
            time.sleep(.05)
        else:
            raise TimeoutError('recorder activation')
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            catalog = server.request('GET', '/api/mcp?location%5Bdirectory%5D=%2Fworkspace')['data']
            if catalog and all(item.get('status', {}).get('status') == 'connected' for item in catalog):
                break
            time.sleep(.05)
        else:
            raise TimeoutError('MCP catalog connection')
        (out / 'mcp-catalog.json').write_text(json.dumps(catalog, indent=2))
        (out / 'plugin-inventory.json').write_text(json.dumps(entries, indent=2))
        session = server.request('POST', '/api/session', {'location': {'directory': '/workspace'},
            'title': 'Two ordinary user turns', 'agent': 'research',
            'model': {'providerID': 'openai', 'id': 'gpt-6.1-sol', 'variant': 'high'}})['data']
        sid = session['id']
        for index in range(2):
            prior = server.request('GET', f'/api/session/{sid}')['data'].get('time', {}).get('idle')
            server.request('POST', f'/api/session/{sid}/prompt', {'text': f'Ordinary user turn {index + 1}: inspect available evidence, then finish.'})
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                final = server.request('GET', f'/api/session/{sid}')['data']
                if final.get('time', {}).get('idle') and final['time']['idle'] != prior and final.get('outcome') in ('succeeded', 'failed', 'interrupted'):
                    break
                time.sleep(.05)
            else:
                raise TimeoutError('ordinary turn boundary')
            assert final['outcome'] == 'succeeded', final.get('outcome')
            raw = server.request('GET', f'/api/session/{sid}/message?order=asc&limit=100')['data']
            snapshots.append({'turn': index + 1, 'session': final, 'messages': raw})
            if index == 0:
                (work / 'fixture.py').write_text('FRESH DIFFERENT SOURCE\n')
                server.request('POST', f'/api/session/{sid}/synthetic', {'text': 'SYNTHETIC_BOUNDARY_SENTINEL', 'resume': False})
        (out / 'wire.json').write_text(json.dumps(wire, indent=2))
        (out / 'raw-turns.json').write_text(json.dumps(snapshots, indent=2))
        assert len(wire) == 4, len(wire)
        rows = [json.loads(x) for x in (out / 'context.jsonl').read_text().splitlines()]
        assert len(rows) == 4, len(rows)
        # Observation only: do not infer IDs or a turn boundary from plain role=user text.
        audit = [json.loads(line) for line in (root / 'archive/audit.jsonl').read_text().splitlines()]
        (out / 'audit.json').write_text(json.dumps(audit, indent=2))
        projected = [row for row in audit if row.get('status') == 'projected']
        assert projected, audit
        third = json.dumps(wire[2])
        assert 'Context retention receipt' in third and 'call_boundary_1' in third
        # Original function-call/result pair was replaced, not silently rewritten.
        assert not any(item.get('type') == 'function_call' and item.get('call_id') == 'call_boundary_1' for item in wire[2]['input'])
        raw1 = snapshots[0]['messages']
        raw2 = snapshots[1]['messages']
        byid = {message['id']: message for message in raw2}
        assert all(byid.get(message['id']) == message for message in raw1), 'persisted old raw changed'
        raw_text = json.dumps(raw2, ensure_ascii=False)
        assert historical.splitlines()[0] in raw_text and 'code_tools_code_history' in raw_text
        calls = [part for message in raw2 if message.get('type') == 'assistant' for part in message.get('content', []) if part.get('type') == 'tool']
        history = next(part for part in calls if part['name'] == 'code_tools_code_history')
        assert history['state']['status'] == 'completed', history
        content = history['state']['content'][0]['text']
        record = json.loads(content.rsplit('\n[cami ', 1)[0])
        original_call = next(part for part in calls if part['id'] == 'call_boundary_1')
        assert record['value']['raw_assistant']['content'][0] == original_call
        assert historical in record['value']['outgoing_exchange'][1]['content'][0]['result']['value']
        assert 'FRESH DIFFERENT SOURCE' not in content
        summary = {'passed': True,
                   'image': 'sha256:e84fabb04fc671ebc051ba72b18d67635e099482534390c64f11b1e6873af41d',
                   'plugin_sha256': {name: sha(Path('/opt/working_set_plugin') / name) for name in ['package.json', 'plugin.js', 'admission.js', 'projection.js', 'permissions.js']},
                   'task_env_sha256': {name: sha(Path('/opt/task-env-plugin') / name) for name in ['package.json', 'index.js']},
                   'task_env_trust_sha256': sha(Path('/opt/task-env-trust.json')),
                   'tool_names': [tool['name'] for tool in wire[2]['tools'] if tool.get('type') == 'function'],
                   'task_env_hook_executed': (out / 'task-proxy-audit.jsonl').exists(), 'scope': 'normal serial two-turn projection plus exact history recall; trusted local HTTP observation adapter',
                   'opencode_sha256': sha(BINARY), 'rust_sha256': sha(Path('/opt/cami-code-tools')),
                   'real_model_calls': 0, 'real_credentials_read': False, 'network': 'none', 'ordinary_turns': 2,
                   'synthetic_provider_requests': len(wire), 'projected_callbacks': len(projected),
                   'raw_history_unchanged': True, 'exact_original_recall': True, 'changed_live_source_not_substituted': True,
                   'compaction_interrupt_races_executed': False, 'quality_or_efficacy_claim': False}
        (out / 'result.json').write_text(json.dumps(summary, indent=2))
        print(json.dumps(summary))
    finally:
        server.stop()
        import shutil
        shutil.copytree(private, out / 'private-synthetic-runtime', dirs_exist_ok=True)
        stub.shutdown()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--inside', action='store_true')
    parser.add_argument('--output')
    args = parser.parse_args()
    if args.inside:
        inside()
        return
    root = Path(__file__).resolve().parents[2]
    out = Path(args.output).resolve() if args.output else Path(__file__).resolve().parent
    out.mkdir(exist_ok=True)
    out.chmod(0o777)
    work = out / 'workspace'
    work.mkdir(mode=0o777)
    work.chmod(0o777)
    image = 'sha256:e84fabb04fc671ebc051ba72b18d67635e099482534390c64f11b1e6873af41d'
    argv = ['docker', 'run', '--name', 'cami-retention-product-20261209-v1', '--rm', '--pull=never', '--network=none',
            '--user=65534:65534', '--read-only', '--memory=1000m', '--cpus=1', '--pids-limit=128',
            '--cap-drop=ALL', '--security-opt=no-new-privileges', '--tmpfs', '/tmp:rw,nosuid,nodev,size=256m', '--workdir', '/workspace']
    for host, guest, readonly in [(out, '/proof', False), (work, '/workspace', False), (Path(__file__).resolve(), '/prove.py', True),
            (root / 'scripts/opencode_benchmark/harness/container_common.py', '/opt/harness/container_common.py', True),
            (root / 'scripts/selective_context/isolation/prove_composition.py', '/opt/composition.py', True),
            (Path('/root/.opencode/bin/opencode'), '/opt/opencode', True),
            (root / 'rust/code-tools/target/release/cami-code-tools', '/opt/cami-code-tools', True),
            (root / 'integrations/opencode/working_set_plugin', '/opt/working_set_plugin', True),
            (root / 'runs/rust-tools-retention-episode-20261210-v1/frozen/task-env-plugin', '/opt/task-env-plugin', True),
            (root / 'runs/rust-tools-retention-episode-20261210-v1/frozen/task-env-trust.json', '/opt/task-env-trust.json', True)]:
        argv += ['--mount', f'type=bind,src={host},dst={guest}' + (',readonly' if readonly else '')]
    argv += ['--entrypoint', 'python', image, '/prove.py', '--inside']
    (out / 'command.json').write_text(json.dumps(argv, indent=2))
    started = time.monotonic()
    with (out / 'process.log').open('w') as stream:
        try:
            result = subprocess.run(argv, stdout=stream, stderr=subprocess.STDOUT, timeout=90)
            code = result.returncode
        except subprocess.TimeoutExpired:
            code = 124
            subprocess.run(['docker', 'rm', '-f', 'cami-retention-product-20261209-v1'], capture_output=True)
    (out / 'process.json').write_text(json.dumps({'returncode': code, 'seconds': time.monotonic() - started, 'container_attempts': 1}, indent=2))
    raise SystemExit(code)


if __name__ == '__main__':
    main()
