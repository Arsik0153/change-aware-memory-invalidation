"""No-provider proof of task/provider proxy separation in actual OpenCode shells."""
import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import time

KEYS = ['HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY',
        'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy']


def inside():
    sys.path.insert(0, '/opt/harness')
    sys.path.insert(0, '/opt')
    from container_common import PrivateServer, sha
    from worker import wait_plugins

    specification = json.loads(Path('/spec.json').read_text())
    records = []
    modes = [('ordinary', {}), ('project', {'HTTP_PROXY': 'http://authored-project.invalid:9123',
                                          'no_proxy': 'authored-project.invalid'})]
    if specification.get('readiness_only'):
        modes = [('native', {}), ('rust', {})]
    for mode, overlay in modes:
        arm = mode if specification.get('readiness_only') else 'native'
        local = Path('/tmp') / mode
        local.mkdir()
        overlay_path = local / 'task-proxy.json'
        overlay_path.write_text(json.dumps(overlay))
        audit_path = local / 'audit.jsonl'
        config_path = local / 'config/opencode/opencode.json'
        config_path.parent.mkdir(parents=True)
        config_path.write_text(json.dumps(specification['configurations'][arm]))
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith(('OPENCODE_', 'OPENAI_', 'CODEX_', 'ANTHROPIC_'))}
        environment.pop('PYTHONSAFEPATH', None)
        for key, suffix in [('XDG_CONFIG_HOME', 'config'), ('XDG_DATA_HOME', 'data'), ('XDG_CACHE_HOME', 'cache'),
                            ('XDG_STATE_HOME', 'state'), ('OPENCODE_TEST_HOME', 'home')]:
            path = local / suffix
            path.mkdir(exist_ok=True)
            environment[key] = str(path)
        environment.update({key: 'http://authored-transport.invalid:8080' for key in KEYS if key.lower() != 'no_proxy'})
        environment.update(NO_PROXY='localhost,127.0.0.1', no_proxy='localhost,127.0.0.1',
                           CAMI_TASK_PROXY_ENV_FILE=str(overlay_path), CAMI_TASK_PROXY_AUDIT_FILE=str(audit_path),
                           OPENCODE_DB=str(local / 'sessions.db'), OPENCODE_CONFIG=str(config_path),
                           OPENCODE_CONFIG_DIR=str(config_path.parent), OPENCODE_CONFIG_PROJECT_DISABLE='1',
                           OPENCODE_DISABLE_MODELS_FETCH='1', OPENCODE_DISABLE_CLAUDE_CODE='1')
        private = local / 'private'
        private.mkdir()
        server = PrivateServer(environment, Path('/workspace'), private)
        rows = []
        try:
            server.wait_ready()
            deadline = time.monotonic() + 30
            while True:
                catalog = server.request('GET', '/api/mcp?location%5Bdirectory%5D=%2Fworkspace')['data']
                if (arm == 'native' and not catalog) or (arm == 'rust' and len(catalog) == 1 and catalog[0]['status']['status'] == 'connected'):
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError('offline MCP readiness')
                time.sleep(.1)
            readiness = wait_plugins(server, arm, 'replacement')
            session = server.request('POST', '/api/session', {'location': {'directory': '/workspace'},
                'title': 'Authored offline shell environment control', 'agent': 'research',
                'model': {'providerID': 'openai', 'id': 'gpt-6.1-sol', 'variant': 'high'}})['data']
            probe = 'import os,json; keys=' + repr(KEYS) + '; expected=' + repr(overlay) + '; '
            probe += 'assert {key:os.environ[key] for key in keys if key in os.environ}==expected; print("TASK_DEFAULTS_PASS")'
            explicit = ('HTTP_PROXY=http://authored-explicit.invalid:9443 NO_PROXY=authored-explicit.invalid python -c ' +
                        shlex.quote('import os; assert os.environ["HTTP_PROXY"]=="http://authored-explicit.invalid:9443"; '
                                    'assert os.environ["NO_PROXY"]=="authored-explicit.invalid"; print("EXPLICIT_ASSIGNMENTS_PASS")'))
            commands = ['python -c ' + shlex.quote(probe), explicit]
            if mode == 'ordinary':
                commands.append('python -m pytest -q tests/test_utils.py tests/test_adapters.py '
                                'tests/test_structures.py tests/test_hooks.py --basetemp=/workspace/.pytest-tmp')
                commands.append("python -m pytest -q tests/test_requests.py tests/test_utils.py "
                                "-k 'merge_environment_settings or proxy_env_vars_override_default or bypass or environ or proxies'")
            for index, command in enumerate(commands):
                server.request('POST', f'/api/session/{session["id"]}/shell', {'command': command})
                deadline = time.monotonic() + 70
                while time.monotonic() < deadline:
                    entries = server.request('GET', f'/api/session/{session["id"]}/message?order=asc&limit=100')['data']
                    shells = [entry for entry in entries if entry['type'] == 'shell' and entry.get('time', {}).get('completed')]
                    if len(shells) == index + 1:
                        break
                    time.sleep(.1)
                else:
                    raise TimeoutError('authored shell did not finish')
                shell = shells[-1]
                rows.append({'exit': shell.get('exit'), 'status': shell.get('status'), 'output': shell.get('output')})
                Path(f'/proof/partial-{mode}.json').write_text(json.dumps(rows, indent=2) + '\n')
                assert shell['status'] == 'exited' and shell['exit'] == 0, rows[-1]
            final = server.request('GET', f'/api/session/{session["id"]}')['data']
            assert not [entry for entry in entries if entry['type'] == 'assistant']
            audits = [json.loads(line) for line in audit_path.read_text().splitlines()]
            assert len(audits) == len(commands)
            assert all(row['provider_environment_unchanged'] and row['restored_keys'] == [key for key in KEYS if key in overlay]
                       and row['removed_keys'] == [key for key in KEYS if key not in overlay] for row in audits)
            records.append({'mode': mode, 'shells': rows, 'normalization': audits,
                            'plugin_readiness': readiness, 'mcp': catalog,
                            'session_tokens': final['tokens'], 'assistant_requests': 0})
        finally:
            server.stop()
    result = {'passed': True, 'real_provider_calls': 0, 'real_credentials_read': False, 'network': 'none',
              'opencode_sha256': sha(Path('/opt/opencode')), 'image': specification['image'], 'records': records,
              'scope': 'Actual supported session-shell boundary, project overlay and command overrides; no model latency/token claim.'}
    Path('/proof/result.json').write_text(json.dumps(result, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inside', action='store_true')
    parser.add_argument('--image')
    parser.add_argument('--project', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--readiness-only', action='store_true')
    parser.add_argument('--rust-binary', type=Path)
    parser.add_argument('--rust-profile', choices=['compatibility', 'context'], default='compatibility')
    args = parser.parse_args()
    if args.inside:
        inside()
        return
    import run

    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=False)
    project = output / 'workspace'
    shutil.copytree(args.project, project, symlinks=True)
    run.lifecycle.chown_owned(project)
    output.chmod(0o777)
    configurations = {arm: run.configuration(arm, 'replacement', rust_profile=args.rust_profile) for arm in ('native', 'rust')}
    run.save(output / 'specification.json', {'configurations': configurations, 'image': args.image,
                                            'readiness_only': args.readiness_only})
    argv = ['docker', 'run', '--rm', '--pull=never', '--network=none', '--user=65534:65534', '--cap-drop=ALL',
            '--security-opt=no-new-privileges', '--read-only', '--memory=1200m', '--cpus=1', '--pids-limit=128',
            '--tmpfs', '/tmp:rw,nosuid,nodev,size=256m', '--workdir', '/workspace']
    for host, guest, readonly in [(output, '/proof', False), (project, '/workspace', False),
        (Path(__file__).resolve(), '/probe.py', True), (run.HARNESS, '/opt/harness', True),
        (Path('/root/.opencode/bin/opencode'), '/opt/opencode', True),
        (run.HERE / 'worker.py', '/opt/worker.py', True),
        (run.HERE / 'task_env_plugin', '/opt/task-env-plugin', True), (output / 'specification.json', '/spec.json', True)]:
        argv += ['--mount', f'type=bind,src={host},dst={guest}' + (',readonly' if readonly else '')]
    if args.rust_binary:
        argv += ['--mount', f'type=bind,src={args.rust_binary.resolve()},dst=/opt/code-tools,readonly']
    argv += ['--entrypoint', 'python', args.image, '/probe.py', '--inside']
    receipt = run.call(argv, timeout=160)
    run.save(output / 'process.json', receipt)
    assert receipt['returncode'] == 0, 'offline shell proof failed; inspect retained process receipt'
    print(json.dumps(run.load(output / 'result.json')))


if __name__ == '__main__':
    main()
