"""Capture actual serialized tool inventories through an offline Responses stub."""
import argparse
import hashlib
import http.server
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading
import time


def canonical_sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def inside():
    sys.path.insert(0, '/opt/harness')
    from container_common import PrivateServer, sha

    loader = importlib.util.spec_from_file_location('composition', '/opt/composition.py')
    composition = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(composition)
    specification = json.loads(Path('/spec.json').read_text())
    observed = {}
    for arm, base in specification['configurations'].items():
        bodies = []

        class Stub(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                bodies.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                item = {'type': 'message', 'id': 'msg_offline_done', 'role': 'assistant', 'status': 'completed',
                        'content': [{'type': 'output_text', 'text': 'AUTHORED_DONE', 'annotations': []}]}
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                for event in composition.events_for(item):
                    self.wfile.write(('data: ' + json.dumps(event) + '\n\n').encode())
                self.wfile.flush()

        stub = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Stub)
        threading.Thread(target=stub.serve_forever, daemon=True).start()
        local = Path('/tmp') / ('inventory-' + arm)
        local.mkdir()
        plugin = local / 'recorder'
        plugin.mkdir()
        (plugin / 'package.json').write_text('{"type":"module","exports":"./index.js"}')
        address = f'http://127.0.0.1:{stub.server_port}/authored'
        (plugin / 'index.js').write_text('''export default {id:'cami.inventory_probe',setup:async(api)=>{
await api.session.hook('http.request',event=>{event.request=new Request(ADDRESS,event.request);});
}};'''.replace('ADDRESS', json.dumps(address)))
        config = json.loads(json.dumps(base))
        config['plugins'].append(str(plugin))
        config['providers']['openai']['models'] = {'gpt-6.1-sol': {
            'modelID': 'gpt-6.1-sol', 'package': '@opencode/ai/providers/openai/responses',
            'variants': [{'id': 'high', 'settings': {'reasoningEffort': 'high'}}],
            'capabilities': {'tools': True, 'input': ['text'], 'output': ['text'],
                             'reasoning': {'supported': True, 'effort': ['high']}}}}
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith(('OPENCODE_', 'OPENAI_', 'CODEX_', 'ANTHROPIC_'))}
        for key, suffix in [('XDG_CONFIG_HOME', 'config'), ('XDG_DATA_HOME', 'data'), ('XDG_CACHE_HOME', 'cache'),
                            ('XDG_STATE_HOME', 'state'), ('OPENCODE_TEST_HOME', 'home')]:
            path = local / suffix
            path.mkdir()
            environment[key] = str(path)
        path = local / 'config/opencode/opencode.json'
        path.parent.mkdir()
        path.write_text(json.dumps(config))
        overlay_path = local / 'task-proxy-env.json'
        overlay_path.write_text('{}')
        environment.update(OPENCODE_DB=str(local / 'synthetic-only.sqlite3'), OPENCODE_CONFIG=str(path),
                           OPENCODE_CONFIG_DIR=str(path.parent), OPENCODE_CONFIG_PROJECT_DISABLE='1',
                           OPENCODE_DISABLE_MODELS_FETCH='1', OPENCODE_DISABLE_CLAUDE_CODE='1',
                           CAMI_TASK_PROXY_ENV_FILE=str(overlay_path),
                           CAMI_TASK_PROXY_AUDIT_FILE=str(local / 'task-proxy-normalization.jsonl'))
        private = local / 'private'
        private.mkdir()
        server = PrivateServer(environment, Path('/workspace'), private)
        try:
            server.wait_ready()
            server.request('POST', '/api/credential', {'integrationID': 'openai', 'value': {
                'type': 'oauth', 'methodID': 'chatgpt-headless', 'refresh': 'SYNTHETIC_REFRESH_NOT_A_CREDENTIAL',
                'access': 'SYNTHETIC_ACCESS_NOT_A_CREDENTIAL', 'expires': 4102444800000}, 'activate': True})
            query = '?location%5Bdirectory%5D=%2Fworkspace'
            deadline = time.monotonic() + 20
            while True:
                catalog = server.request('GET', '/api/mcp' + query)['data']
                if (arm == 'native' and not catalog) or (len(catalog) == 1 and catalog[0]['status']['status'] == 'connected'):
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError('offline MCP registry')
                time.sleep(.1)
            time.sleep(1)
            session = server.request('POST', '/api/session', {'location': {'directory': '/workspace'},
                'title': 'Offline inventory proof', 'agent': 'research', 'model': specification['model']})['data']
            server.request('POST', f'/api/session/{session["id"]}/prompt', {'text': 'Authored offline control. Reply DONE.'})
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                final = server.request('GET', f'/api/session/{session["id"]}')['data']
                if final.get('time', {}).get('idle'):
                    break
                time.sleep(.1)
            assert final.get('outcome') == 'succeeded' and len(bodies) == 1, (arm, final.get('outcome'), len(bodies))
            names = sorted(t['name'] for t in bodies[0]['tools'] if t.get('type') == 'function')
            Path(f'/proof/wire-{arm}.json').write_text(json.dumps(bodies, indent=2) + '\n')
            observed[arm] = {'tool_names': names, 'base_configuration_sha256': canonical_sha(base),
                             'input_properties': {tool['name']: sorted(tool.get('parameters', {}).get('properties', {}))
                                                  for tool in bodies[0]['tools'] if tool.get('type') == 'function'},
                             'synthetic_requests': len(bodies), 'native_normalized_synthetic_tokens': final['tokens']}
        finally:
            server.stop()
            stub.shutdown()
    native = {'execute', 'glob', 'grep', 'patch', 'read', 'shell', 'skill'}
    assert set(observed['native']['tool_names']) == native
    candidate = set(observed['rust']['tool_names'])
    primary = 'context' if specification['rust_profile'] == 'context' else 'find'
    expected = {'execute', 'patch', 'shell', 'skill', 'code_tools_code_read', 'code_tools_code_apply', 'code_tools_code_' + primary}
    if specification['candidate_profile'] == 'additive':
        expected |= {'read', 'grep', 'glob'}
    assert candidate == expected, {'actual': sorted(candidate), 'expected': sorted(expected)}
    if specification['rust_profile'] == 'context':
        properties = observed['rust']['input_properties']
        assert set(properties['code_tools_code_context']) == {'names', 'paths', 'max_bytes', 'cursor'}
        assert set(properties['code_tools_code_read']) == {'files', 'max_bytes', 'cursor'}
    result = {'passed': True, 'scope': 'Actual serialized tools in the pinned binary through synthetic local Responses; no real inference',
              'profiles': observed, 'candidate_profile': specification['candidate_profile'],
              'rust_profile': specification['rust_profile'],
              'rust_sha256': sha(Path('/opt/code-tools')), 'opencode_sha256': sha(Path('/opt/opencode')), 'image': specification['image'],
              'real_model_calls': 0, 'real_credentials_read': False, 'network': 'none'}
    Path('/proof/readiness.json').write_text(json.dumps(result, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inside', action='store_true')
    parser.add_argument('--image')
    parser.add_argument('--rust-binary', type=Path)
    parser.add_argument('--candidate-profile', choices=['additive', 'replacement'], default='replacement')
    parser.add_argument('--rust-profile', choices=['compatibility', 'context'], default='compatibility')
    parser.add_argument('--agent-steps', type=int, default=16)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    if args.inside:
        inside()
        return
    import run

    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    args.out.chmod(0o777)
    work = args.out / 'workspace'
    work.mkdir(mode=0o777)
    specification = {'image': args.image, 'candidate_profile': args.candidate_profile, 'rust_profile': args.rust_profile,
        'model': {'providerID': 'openai', 'id': 'gpt-6.1-sol', 'variant': 'high'},
        'configurations': {arm: run.configuration(arm, args.candidate_profile, args.agent_steps, args.rust_profile) for arm in ('native', 'rust')}}
    run.save(args.out / 'specification.json', specification)
    argv = ['docker', 'run', '--rm', '--pull=never', '--network=none', '--user=65534:65534', '--cap-drop=ALL',
            '--security-opt=no-new-privileges', '--read-only', '--memory=1200m', '--cpus=1', '--pids-limit=128',
            '--tmpfs', '/tmp:rw,nosuid,nodev,size=256m', '--workdir', '/workspace']
    for host, guest, readonly in [(args.out, '/proof', False), (work, '/workspace', False), (Path(__file__).resolve(), '/prove.py', True),
        (run.HARNESS, '/opt/harness', True), (Path('/root/.opencode/bin/opencode'), '/opt/opencode', True),
        (args.rust_binary.resolve(), '/opt/code-tools', True), (args.out / 'specification.json', '/spec.json', True),
        (run.HERE / 'task_env_plugin', '/opt/task-env-plugin', True),
        (run.ROOT / 'scripts/selective_context/isolation/prove_composition.py', '/opt/composition.py', True)]:
        argv += ['--mount', f'type=bind,src={host},dst={guest}' + (',readonly' if readonly else '')]
    argv += ['--entrypoint', 'python', args.image, '/prove.py', '--inside']
    result = run.call(argv, timeout=100)
    run.save(args.out / 'process.json', result)
    assert result['returncode'] == 0, 'offline proof failed; inspect retained process receipt'
    print(json.dumps(run.load(args.out / 'readiness.json')))


if __name__ == '__main__':
    main()
