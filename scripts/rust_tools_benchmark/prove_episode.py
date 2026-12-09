"""One synthetic two-turn actual OpenCode/pause proof; no provider credentials."""
import argparse
import json
from pathlib import Path
import time
import uuid

import episode
import run

# This is the only probe source mounted in the container. Host plan/gold stay out.
INSIDE = r'''
import http.server,importlib.util,json,os,subprocess,sys,threading
from pathlib import Path
sys.path.insert(0,'/opt/harness')
import container_common as common
loader=importlib.util.spec_from_file_location('composition','/opt/composition.py')
composition=importlib.util.module_from_spec(loader);loader.loader.exec_module(composition)
wire=[];composition.requests=wire
class Stub(http.server.BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_POST(self):
  wire.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
  index=len(wire)
  if index in (1,3):
   code="from pathlib import Path; p=Path('fixture.py'); "
   code+=("p.write_text('first = 1\\n')" if index==1 else "assert 'first = 1' in p.read_text(); p.write_text(p.read_text()+'second = 2\\n')")
   import shlex
   item={'type':'function_call','id':f'fc_episode_{index}','call_id':f'call_episode_{index}',
    'name':'shell','arguments':json.dumps({'command':'python -c '+shlex.quote(code),'workdir':'/workspace'}),'status':'completed'}
   events=composition.events_for(item,True)
  else:
   item={'type':'message','id':f'msg_episode_{index}','role':'assistant','status':'completed',
    'content':[{'type':'output_text','text':'SYNTHETIC_DONE','annotations':[]}]}
   events=composition.events_for(item)
  Path('/state/evidence/synthetic-wire.json').write_text(json.dumps(wire))
  self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
  for event in events:self.wfile.write(('data: '+json.dumps(event)+'\n\n').encode())
  self.wfile.flush()
stub=http.server.ThreadingHTTPServer(('127.0.0.1',0),Stub)
threading.Thread(target=stub.serve_forever,daemon=True).start()
plugin=Path('/state/synthetic-plugin');plugin.mkdir()
(plugin/'package.json').write_text('{"type":"module","exports":"./index.js"}')
address=f'http://127.0.0.1:{stub.server_port}/authored'
(plugin/'index.js').write_text("export default {id:'cami.episode_stub',setup:async(api)=>{await api.session.hook('http.request',event=>{event.request=new Request("+json.dumps(address)+",event.request);});}};")
config_path=Path(os.environ['OPENCODE_CONFIG']);config=json.loads(config_path.read_text())
config['plugins'].append(str(plugin))
config['providers']['openai']['models']={'gpt-6.1-sol':{'modelID':'gpt-6.1-sol','package':'@opencode/ai/providers/openai/responses',
 'variants':[{'id':'high','settings':{'reasoningEffort':'high'}}],
 'capabilities':{'tools':True,'input':['text'],'output':['text'],'reasoning':{'supported':True,'effort':['high']}}}}
config_path.write_text(json.dumps(config))
loader=importlib.util.spec_from_file_location('worker','/opt/episode-worker.py')
worker=importlib.util.module_from_spec(loader);loader.loader.exec_module(worker)
original=common.PrivateServer
class Server(original):
 def wait_ready(self):
  result=super().wait_ready()
  self.request('POST','/api/credential',{'integrationID':'openai','value':{'type':'oauth','methodID':'chatgpt-headless',
   'refresh':'SYNTHETIC_REFRESH_NOT_A_CREDENTIAL','access':'SYNTHETIC_ACCESS_NOT_A_CREDENTIAL','expires':4102444800000},'activate':True})
  return result
common.PrivateServer=Server
counter="import time;from pathlib import Path;i=0\nwhile True:\n i+=1;Path('/state/background-count').write_text(str(i));time.sleep(.01)\n"
subprocess.Popen([sys.executable,'-c',counter],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
raise SystemExit(0 if worker.main() else 1)
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    root = args.out.resolve()
    root.mkdir(exist_ok=False)
    workspace, state = root / 'workspace', root / 'state'
    workspace.mkdir()
    (workspace / 'fixture.py').write_text('first = 0\n')
    (state / 'config/opencode').mkdir(parents=True)
    (state / 'evidence').mkdir()
    run.save(state / 'config/opencode/opencode.json', run.configuration('native'))
    run.save(state / 'task-proxy-env.json', {})
    (root / 'inside.py').write_text(INSIDE)
    # Not mounted. The second marker must not appear in first-turn evidence.
    plan = {'turns': [{'task_id': 'synthetic-stage-1', 'prompt': 'FIRST_PUBLIC_TURN'},
                      {'task_id': 'synthetic-stage-2', 'prompt': 'FUTURE_PROMPT_CANARY_2f8d'}]}
    run.save(root / 'host-only-plan.json', plan)
    (root / 'host-only-grader.py').write_text('HOST_ONLY_GRADER_CANARY\n')
    run.lifecycle.chown_owned(state)
    run.lifecycle.chown_owned(workspace)
    name = 'cami-episode-proof-' + uuid.uuid4().hex
    launch = ['docker', 'run', '--detach', '--pull=never', '--init', '--name', name,
              '--label', 'cami.rust.dev.owned=true', '--network=none', '--user=65534:65534',
              '--cap-drop=ALL', '--security-opt=no-new-privileges', '--read-only', '--memory=1200m',
              '--cpus=1', '--pids-limit=128', '--tmpfs', '/tmp:rw,nosuid,nodev,size=256m', '--workdir', '/workspace']
    mounts = [(workspace, '/workspace', False), (state, '/state', False), (root / 'inside.py', '/opt/worker.py', True),
              (run.HERE / 'worker.py', '/opt/episode-worker.py', True), (run.HARNESS, '/opt/harness', True),
              (Path('/root/.opencode/bin/opencode'), '/opt/opencode', True),
              (run.HERE / 'task_env_plugin', '/opt/task-env-plugin', True),
              (run.ROOT / 'scripts/selective_context/isolation/prove_composition.py', '/opt/composition.py', True)]
    for host, guest, readonly in mounts:
        launch += ['--mount', f'type=bind,src={host},dst={guest}' + (',readonly' if readonly else '')]
    environment = {'HOME': '/state/home', 'PYTHONPATH': '/opt/harness', 'PYTHONSAFEPATH': '1', 'PYTHONDONTWRITEBYTECODE': '1',
                   'OPENCODE_DB': '/state/data/opencode/session.db', 'OPENCODE_CONFIG_DIR': '/state/config/opencode',
                   'OPENCODE_CONFIG': '/state/config/opencode/opencode.json', 'OPENCODE_CONFIG_PROJECT_DISABLE': '1',
                   'OPENCODE_DISABLE_MODELS_FETCH': '1', 'OPENCODE_DISABLE_CLAUDE_CODE': '1',
                   'XDG_DATA_HOME': '/state/data', 'XDG_CONFIG_HOME': '/state/config', 'XDG_CACHE_HOME': '/state/cache',
                   'XDG_STATE_HOME': '/state/state', 'OPENCODE_TEST_HOME': '/state/home',
                   'CAMI_TASK_PROXY_ENV_FILE': '/state/task-proxy-env.json',
                   'CAMI_TASK_PROXY_AUDIT_FILE': '/state/evidence/task-proxy-normalization.jsonl'}
    for key, value in environment.items():
        launch += ['--env', key + '=' + value]
    launch += ['--entrypoint', 'python', args.image, '-c', 'import time;time.sleep(86400)']
    checks = []
    def call(argv, **kwargs):
        response = run.call(argv, **kwargs)
        if argv[1] == 'inspect' and argv[-1] == '{{.State.Paused}}' and response['stdout'].strip() == 'true':
            counter = state / 'background-count'
            before = counter.read_bytes()
            time.sleep(.04)
            after = counter.read_bytes()
            assert before == after, 'background writer moved while Paused=true'
            checks.append({'background_counter_frozen': True, 'counter_value': before.decode()})
        return response
    started = time.monotonic()
    passed = False
    try:
        launched = run.call(launch)
        run.save(root / 'launch.json', launched)
        assert launched['returncode'] == 0
        specification = {'mode': 'episode', 'arm': 'native', 'candidate_profile': 'replacement',
                         'model': {'providerID': 'openai', 'id': 'gpt-6.1-sol', 'variant': 'high'},
                         'timeout_seconds': 60, 'token_budget': 100000}
        process = episode.drive(name, specification, plan, workspace, state, root / 'episode', {}, call)
        run.save(root / 'process.json', process)
        assert process['returncode'] == 0
        run.save(root / 'container-inspect.json', run.call(['docker', 'inspect', name]))
    finally:
        removed = run.call(['docker', 'rm', '--force', name])
        run.save(root / 'container-remove.json', removed)
    assert removed['returncode'] == 0, 'grader cannot start before writers removed'
    # Controller-only synthetic cumulative oracle, after container removal.
    receipts = []
    for index in (1, 2):
        stage = root / 'episode' / str(index)
        capture = run.load(stage / 'capture.json')
        assert real_inventory(stage / 'source') == capture['inventory']
        code = (stage / 'source/fixture.py').read_text()
        namespace = {}
        exec(compile(code, 'synthetic-snapshot', 'exec'), namespace)
        assert namespace['first'] == 1
        if index == 2:
            assert namespace['second'] == 2
        receipt = run.load(stage / 'private-state/evidence/receipt.json')
        assert receipt['cumulative_usage']['usage_complete']
        receipts.append(receipt)
    assert 'second' not in (root / 'episode/1/source/fixture.py').read_text()
    first_messages = (root / 'episode/1/private-state/evidence/messages.json').read_text()
    assert plan['turns'][1]['prompt'] not in first_messages
    assert 'HOST_ONLY_GRADER_CANARY' not in first_messages
    assert receipts[0]['terminal_fence']['user_id'] != receipts[1]['terminal_fence']['user_id']
    assert receipts[0]['terminal_fence']['idle_id'] != receipts[1]['terminal_fence']['idle_id']
    assert sum(r['observed_token_delta'] for r in receipts) == receipts[-1]['cumulative_usage']['observed_tokens']
    mounts_observed = json.loads(run.load(root / 'container-inspect.json')['stdout'])[0]['Mounts']
    assert all(m['Source'] not in (str(root), str(root / 'host-only-plan.json'), str(root / 'host-only-grader.py')) for m in mounts_observed)
    passed = True
    run.save(root / 'receipt.json', {'passed': passed, 'real_model_calls': 0, 'real_credentials_read': False,
        'ordinary_user_turns': 2, 'snapshots_cumulative_quality': [True, True], 'writer_barriers': checks,
        'unique_turn_fences': [r['terminal_fence'] for r in receipts],
        'cumulative_observed_synthetic_tokens': receipts[-1]['cumulative_usage']['observed_tokens'],
        'stage_observed_synthetic_token_deltas': [r['observed_token_delta'] for r in receipts],
        'container_removed_before_quality': True, 'future_prompt_and_grader_unmounted': True,
        'client_interval_definition': 'Includes current-turn POST/poll/pagination/capture; episode span also includes IPC/pause/export/ACK.',
        'seconds': time.monotonic() - started, 'scope': 'Synthetic controls only; no real corpus or provider efficacy claim.'})
    print(json.dumps(run.load(root / 'receipt.json')))


def real_inventory(path):
    return run.real_cases.inventory(path, {})


if __name__ == '__main__':
    main()
