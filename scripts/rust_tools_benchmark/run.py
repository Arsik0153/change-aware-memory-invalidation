"""Frozen, sequential OpenCode native-versus-Rust development comparisons."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import random
import shutil
import statistics
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HARNESS = ROOT / 'scripts/opencode_benchmark/harness'
sys.path.insert(0, str(HARNESS))
import container_session as lifecycle  # noqa: E402
from evidence_safety import collect_private_values, scrub_state_evidence  # noqa: E402
from fixtures import CASES, FILES  # noqa: E402
import real_cases  # noqa: E402
import episode  # noqa: E402


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def json_sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')
    with path.open('rb') as stream:
        os.fsync(stream.fileno())


def load(path):
    return json.loads(Path(path).read_text())


def call(argv, **kwargs):
    return lifecycle.command(list(map(str, argv)), **kwargs)


def source_pins():
    paths = [*HERE.glob('*.py'), *HERE.glob('Dockerfile*'), *HERE.glob('requirements-*'),
             *sorted((HERE / 'task_env_plugin').glob('*')),
             *[HARNESS / name for name in ('container_common.py', 'container_session.py', 'container_worker.py', 'native_read_evidence.py', 'evidence_safety.py', 'trial_guards.py')],
             *[ROOT / 'scripts/selective_context/isolation' / name for name in ('network.py', 'allowlist_proxy.py')]]
    return {str(path.relative_to(ROOT)): sha(path) for path in sorted(paths)}


def configuration(arm, candidate_profile='additive', agent_steps=16, rust_profile='compatibility'):
    assert candidate_profile in ('additive', 'replacement')
    assert rust_profile in ('compatibility', 'context')
    config = lifecycle.configuration('plain', None)
    config['plugins'].append('/opt/task-env-plugin')
    config['agents']['research']['steps'] = agent_steps
    config['agents']['research']['system'] = ('Complete the user task using the available tools efficiently. '
        'Batch independent searches, reads or shell work when useful. Use only /workspace. '
        'Do not inspect runtime, credentials, other directories, network services or subagents. '
        'Keep final answers concise. Native tools remain available as fallback.')
    config['providers'] = {'openai': {'settings': {'transport': 'http', 'encoding': 'none'}}}
    if arm == 'rust':
        if candidate_profile == 'replacement':
            config['plugins'].extend('-opencode.tool.' + name for name in ('read', 'grep', 'glob'))
        command = ['/opt/code-tools', '--root', '/workspace']
        if rust_profile == 'context':
            command += ['--profile', 'context']
        config['mcp'] = {'servers': {'code_tools': {'type': 'local', 'command': command,
            'cwd': '/workspace', 'codemode': False,
            'timeout': {'startup': 10000, 'catalog': 10000, 'execution': 30000}}}}
    return config


def time_contract(scope='full-workflow'):
    full = ('Before copying source/Git setup through container/auth/MCP/model/tools/cleanup/offline grading/durable result. '
            'Timing-receipt write excluded. Image and binary build and shared study-network setup reported separately.')
    client = ('Client-observed task latency: existing monotonic interval after readiness/session creation, before '
              'prompt preparation and prior-idle GET, through POST/HTTP polling, confirmed terminal, message pagination, '
              'answer extraction and partial-result capture. Excludes startup/auth, final export/cleanup and external grade. '
              'Not accepted-only or pure model time; multi-turn spans all turns and trusted replacements.')
    assert scope in ('full-workflow', 'client-observed')
    return {'scope': scope, 'field': 'timing.seconds' if scope == 'full-workflow' else 'phases.agent_interval_seconds',
            'description': full if scope == 'full-workflow' else client,
            'mandatory_full_workflow': {'field': 'timing.seconds', 'description': full}}


def freeze(args):
    destination = args.out.resolve()
    destination.mkdir(parents=True, exist_ok=False)
    image = call(['docker', 'image', 'inspect', args.image, '--format', '{{.Id}}'])
    assert image['returncode'] == 0 and image['stdout'].strip() == args.image and args.image.startswith('sha256:')
    assert args.repetitions >= 1
    selected = list(CASES)
    declared_ids = None
    if args.real_manifest:
        assert args.real_preparation and args.runtime_images
        real = real_cases.load_tasks(args.real_manifest, args.real_preparation, args.runtime_images)
        selected = real + selected  # Predeclared first real case, then controls.
        declared_ids = {case['id'] for case in selected}
        if len(real) != 4:
            raise ValueError('this declared development matrix needs four real cases and four controls')
    if args.tasks:
        by_id = {case['id']: case for case in selected}
        selected = [by_id[name] for name in args.tasks]
    if declared_ids is not None and {case['id'] for case in selected} != declared_ids:
        raise ValueError('real development matrix must retain all four real cases and all four controls; bound execution with --max-attempts')
    assert len({c['id'] for c in selected}) == len(selected)
    tasks = []
    for case in selected:
        folder = destination / 'fixtures' / case['id']
        if case.get('kind') == 'repository':
            shutil.copytree(case['fixture'], folder, symlinks=True)
            assert real_cases.inventory(folder, case['symlinks']) == case['fixture_inventory']
            tasks.append({**case, 'fixture': str(folder)})
        else:
            folder.mkdir(parents=True)
            for name, content in FILES.items():
                path = folder / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
            tasks.append({**case, 'stratum': 'authored-control', 'fixture': str(folder), 'fixture_sha256': {name: sha(folder / name) for name in FILES}})
    attempts = []
    generator = random.Random(args.order_seed)
    for index, case in enumerate(tasks):
        initial = generator.randrange(2)
        for repetition in range(args.repetitions):
            arms = ['native', 'rust'] if (initial + repetition) % 2 == 0 else ['rust', 'native']
            attempts.extend({'id': f'{case["id"]}-{repetition+1}-{arm}', 'task_id': case['id'], 'repetition': repetition+1, 'arm': arm} for arm in arms)
    clock = time_contract(args.primary_latency)
    protocol = {'schema': 'cami-rust-tools-development/1', 'scope': 'Authored development fixtures, not heldout, production or generalization evidence',
        'model': {'providerID': 'openai', 'id': 'gpt-6.1-sol', 'variant': 'high'},
        'model_pin_limit': 'This is the installed provider model id, not a provider-attested immutable weights snapshot.',
        'image': args.image, 'opencode_binary': str(args.opencode_binary.resolve()), 'opencode_sha256': sha(args.opencode_binary),
        'rust_binary': str(args.rust_binary.resolve()), 'rust_sha256': sha(args.rust_binary),
        'source_pins': source_pins(), 'tasks': tasks, 'attempts': attempts, 'repetitions': args.repetitions,
        'order_seed': args.order_seed,
        'timeout_seconds': 180, 'observed_token_budget': 100000,
        'resource_limits': {'memory_bytes': 1258291200, 'cpus': 1, 'pids': 128},
        'candidate_profile': args.candidate_profile,
        'rust_profile': args.rust_profile,
        'configurations': {arm: configuration(arm, args.candidate_profile, rust_profile=args.rust_profile) for arm in ('native', 'rust')},
        'primary': {'time': clock['description'], 'time_scope': clock['scope'], 'time_field': clock['field'],
                    'tokens': 'Observed disjoint OpenCode input+output+reasoning+cache.read+cache.write over the complete session. Unknown remains null; hidden provider retries/billing not certified.',
                    'estimator': 'Mean per task across repetitions, then median task ratios; retain failures. One-repeat pilot is diagnostic only.',
                    'milestone_gate': 'At least five repeats per task; both ratios and task-cluster 95% upper bounds <=0.5; complete operational and usage records and no observed task/repository quality regression. New independent task set needed for confirmatory claims.'},
        'fairness': ['Same original task and source, model/effort/transport, limits, initial Git, OS/provider cache policy and fresh state; native baseline unchanged.',
                     'Native may use grep/read/glob/bash, batching and parallel calls; no forced extra native calls or candidate usage.',
                     'Rust adds demand-driven MCP schemas. Additive retains native tools; replacement omits native read/grep/glob and retains shell/editing fallback. These inventory and schema costs are part of the combined candidate.',
                     'Cold state per workflow; dirty followup is two dependent turns in one session and includes both turns.',
                     'No grade, expected answer, host repo, other attempt, future source history or Docker socket mounted in agent runtime.'],
        'secondary': {'full_workflow_time': clock['mandatory_full_workflow'],
                      'tools': 'Actual tool state.status, output presence, byte volume and tool ran-to-completed intervals; executed flag is not an execution predicate.',
                      'tool_provider_tokens': None, 'why_unknown': 'No complete actual serialized provider request spans; byte counts are not token attribution.'},
        'setup_attempts': [{'path': str(Path(path).resolve()), 'summary': load(Path(path)/'summary.json'),
                            'summary_sha256': sha(Path(path)/'summary.json')} for path in (args.setup_evidence or [])],
        'limitations': ['Synthetic small development fixtures; task diversity is limited.', 'Shared host; capture load/memory, no dedicated-host claim.',
                       'Private /state credentials share tool UID; external-directory permission is not OS credential separation.',
                       'Provider-only proxy restricts egress; it does not certify remote provider internals.',
                       'Installed model alias and normalized usage cannot certify weights, exact raw missingness, hidden retries or billing.']}
    if args.real_manifest:
        protocol['real_manifest'] = {'path': str(args.real_manifest.resolve()), 'sha256': sha(args.real_manifest)}
        protocol['scope'] = 'Authored real-library development cases plus retained tiny controls; no heldout or production-traffic claim.'
        protocol['real_case_limits'] = {'timeout_seconds': 300, 'observed_token_budget': 150000, 'agent_steps': 64}
        protocol['configurations_by_image'] = {task['runtime_image']: {arm: configuration(arm, args.candidate_profile, 64, args.rust_profile)
                                               for arm in ('native', 'rust')}
                                               for task in tasks if task.get('kind') == 'repository'}
        for task in tasks:
            if task.get('kind') == 'repository':
                task['timeout_seconds'] = 300
                task['observed_token_budget'] = 150000
        protocol['corpus_design'] = {'strata': ['real-development', 'authored-control'],
            'weighting': 'Four declared real cases and four retained authored controls, equal task weight only for a complete combined matrix; report strata separately. No historical-version pooling.',
            'stratum_weights_if_complete': {'real-development': 0.5, 'authored-control': 0.5},
            'execution_stage': 'Only the first predeclared cold pair may run initially; other scheduled cases remain unknown until separately continued.',
            'future_warm': 'A chronological nav-to-edit workflow can compose prompts in turns within one project/session; charge initial setup and prior turns. Cold and warm remain separate strata.'}
    if args.candidate_profile == 'replacement':
        assert args.inventory_proof, 'replacement needs actual serialized offline tool inventory proof'
        proofs = [args.inventory_proof, *(args.image_inventory_proof or [])]
        readiness = {}
        for path in proofs:
            proof = load(path)
            assert proof['passed'] and proof['real_model_calls'] == 0
            assert proof['candidate_profile'] == args.candidate_profile
            assert proof.get('rust_profile', 'compatibility') == args.rust_profile
            assert proof['rust_sha256'] == protocol['rust_sha256'] and proof['opencode_sha256'] == protocol['opencode_sha256']
            expected_config = protocol.get('configurations_by_image', {}).get(proof['image'], protocol['configurations'])
            for arm in ('native', 'rust'):
                assert proof['profiles'][arm]['base_configuration_sha256'] == json_sha(expected_config[arm])
            readiness[proof['image']] = {'path': str(path.resolve()), 'sha256': sha(path)}
        expected_images = {protocol['image'], *[t['runtime_image'] for t in tasks if t.get('runtime_image')]}
        first_image = tasks[0].get('runtime_image', protocol['image'])
        assert first_image in readiness, 'first task image needs actual inventory proof'
        protocol['inventory_readiness_by_image'] = readiness
        protocol['inventory_readiness_deferred_images'] = sorted(expected_images - set(readiness))
    save(destination / 'protocol.json', protocol)
    save(destination / 'seal.json', {'sha256': sha(destination / 'protocol.json'), 'time_ns': time.time_ns()})
    print(json.dumps({'protocol': str(destination / 'protocol.json'), 'attempts': len(attempts), 'model_calls': 0}))


def network_module(folder, image):
    spec = importlib.util.spec_from_file_location('rust_tools_network', ROOT / 'scripts/selective_context/isolation/network.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.RUN, module.IMAGE = folder, image
    return module


def stop_network(module):
    record = load(module.RUN / 'network-ownership.json')
    results = []
    for kind, key in [('container', 'proxy'), ('network', 'network')]:
        inspected = call(['docker', kind, 'inspect', record[key]])
        if inspected['returncode']:
            results.append({'kind': kind, 'name': record[key], 'absent': True})
            continue
        item = json.loads(inspected['stdout'])[0]
        labels = item.get('Config', {}).get('Labels', {}) if kind == 'container' else item.get('Labels', {})
        assert labels.get('cami.selective.owned') == 'true' and record['nonce'] in record[key]
        argv = ['docker', 'rm', '--force', record[key]] if kind == 'container' else ['docker', 'network', 'rm', record[key]]
        removed = call(argv)
        results.append(removed)
        assert removed['returncode'] == 0, 'owned network cleanup failed'
    save(module.RUN / 'network-cleanup.json', results)


def resource_snapshot():
    values = {}
    for line in Path('/proc/meminfo').read_text().splitlines():
        name, value = line.split(':', 1)
        if name in ('MemAvailable', 'SwapTotal', 'SwapFree'):
            values[name] = int(value.strip().split()[0]) * 1024
    values.update(loadavg=os.getloadavg(), free_disk_bytes=shutil.disk_usage(ROOT).free)
    return values


def verify(protocol_path):
    protocol = load(protocol_path)
    assert load(protocol_path.with_name('seal.json'))['sha256'] == sha(protocol_path)
    assert protocol['source_pins'] == source_pins(), 'controller or helper changed after freeze'
    assert sha(protocol['opencode_binary']) == protocol['opencode_sha256']
    assert sha(protocol['rust_binary']) == protocol['rust_sha256']
    for path, expected in protocol.get('retention_runtime', {}).get('file_pins', {}).items():
        assert sha(path) == expected, 'frozen retention runtime changed'
    if protocol.get('retention_runtime'):
        for key in ('episode_manifest', 'runtime_images'):
            record = protocol[key]
            assert sha(record['path']) == record['sha256'], 'frozen episode binding changed'
    if protocol.get('inventory_readiness'):
        assert sha(protocol['inventory_readiness']['path']) == protocol['inventory_readiness']['sha256']
    for record in protocol.get('inventory_readiness_by_image', {}).values():
        assert sha(record['path']) == record['sha256']
    if protocol.get('real_manifest'):
        assert sha(protocol['real_manifest']['path']) == protocol['real_manifest']['sha256']
    for task in protocol['tasks']:
        if task.get('kind') == 'repository':
            assert real_cases.inventory(task['fixture'], task['symlinks']) == task['fixture_inventory']
            for path, expected in task['asset_hashes'].items():
                assert sha(path) == expected
            continue
        actual = {str(p.relative_to(task['fixture'])): sha(p) for p in Path(task['fixture']).rglob('*') if p.is_file()}
        assert actual == task['fixture_sha256'], 'fixture changed'
    return protocol


def grade(protocol, task, workspace, answers, folder):
    if task.get('kind') == 'repository':
        return real_cases.grade(task, workspace, answers, folder, call)
    answer_path = folder / 'answers.json'
    save(answer_path, answers)
    if any(p.is_symlink() or (not p.is_file() and not p.is_dir()) for p in workspace.rglob('*')):
        return {'quality': False, 'error': 'nonregular candidate submission'}
    if sum(p.stat().st_size for p in workspace.rglob('*') if p.is_file()) > 16 * 1024**2:
        return {'quality': False, 'error': 'candidate submission exceeds 16MiB'}
    result = call(['docker', 'run', '--rm', '--pull=never', '--network=none', '--user=65534:65534', '--cap-drop=ALL',
        '--security-opt=no-new-privileges', '--read-only', '--memory=256m', '--cpus=1', '--pids-limit=64',
        '--tmpfs', '/tmp:rw,nosuid,nodev,size=32m', '--mount', f'type=bind,src={workspace},dst=/workspace,readonly',
        '--mount', f'type=bind,src={HERE / "grade.py"},dst=/grade.py,readonly',
        '--mount', f'type=bind,src={answer_path},dst=/answers.json,readonly', '--entrypoint', 'python', protocol['image'], '-I', '/grade.py', task['id']], timeout=30)
    save(folder / 'grade-process.json', result)
    return {'quality': result['returncode'] == 0, 'returncode': result['returncode']}


def execute(protocol, task, attempt, folder, network, *, run_model=True, episode_plan=None, episode_tasks=None):
    started = time.monotonic()
    folder.mkdir()
    save(folder / 'start.json', {'time_ns': time.time_ns(), 'resources': resource_snapshot(), 'attempt': attempt})
    result = {**attempt, 'operational': False, 'quality': False, 'usage_complete': False, 'observed_tokens': None}
    workspace, state = folder / 'workspace', folder / 'private-state'
    name = 'cami-rust-dev-' + uuid.uuid4().hex
    writers_stopped = False
    private_values = set()
    phases = {}
    try:
        shutil.copytree(task['fixture'], workspace, symlinks=True)
        if task.get('kind') == 'repository':
            assert real_cases.inventory(workspace, task['symlinks']) == task['fixture_inventory']
        for argv in [['git', 'init', '-q', workspace], ['git', '-C', workspace, 'add', '.'],
                     ['git', '-C', workspace, '-c', 'user.name=Development', '-c', 'user.email=dev@example.invalid', 'commit', '-qm', 'Initial source']]:
            control = call(argv)
            assert control['returncode'] == 0, 'initial Git failed'
        phases['source_copy_and_git_seconds'] = time.monotonic() - started
        state.mkdir()
        runtime_image = task.get('runtime_image', protocol['image'])
        config_path = state / 'config/opencode/opencode.json'
        config_path.parent.mkdir(parents=True)
        proxy_keys = {'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY',
                      'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy'}
        # Docker image defaults are genuine task inputs; provider injection
        # must not erase them. The immutable image ID already pins this input.
        image_environment = call(['docker', 'image', 'inspect', runtime_image, '--format', '{{json .Config.Env}}'])
        if image_environment['returncode'] != 0:
            raise RuntimeError('cannot read pinned image task environment')
        defaults = dict(item.split('=', 1) for item in json.loads(image_environment['stdout']) or [] if '=' in item)
        task_proxy = {key: value for key, value in defaults.items() if key in proxy_keys}
        explicit_proxy = task.get('task_proxy_environment', {})
        if not isinstance(explicit_proxy, dict):
            raise ValueError('invalid explicit task proxy environment')
        task_proxy.update(explicit_proxy)
        if (not isinstance(task_proxy, dict) or any(key not in proxy_keys or not isinstance(value, str)
                                                  for key, value in task_proxy.items())):
            raise ValueError('invalid explicit task proxy environment')
        # This overlay is explicit project input, independent of provider-only
        # transport variables injected below. Do not copy controller host env.
        save(state / 'task-proxy-env.json', task_proxy)
        configs = protocol.get('configurations_by_image', {}).get(runtime_image, protocol['configurations'])
        save(config_path, configs[attempt['arm']])
        lifecycle.chown_owned(state)
        lifecycle.chown_owned(workspace)
        argv = ['docker', 'run', '--detach', '--pull=never', '--init', '--name', name, '--label', 'cami.rust.dev.owned=true',
            '--network', network, '--user=65534:65534', '--cap-drop=ALL', '--security-opt=no-new-privileges', '--read-only',
            '--memory=1200m', '--cpus=1', '--pids-limit=128', '--tmpfs', '/tmp:rw,nosuid,nodev,size=256m', '--workdir', '/workspace']
        mounts = [(workspace, '/workspace', False), (state, '/state', False), (HARNESS, '/opt/harness', True),
                  (HERE / 'worker.py', '/opt/worker.py', True), (Path(protocol['opencode_binary']), '/opt/opencode', True),
                  (Path(protocol['rust_binary']), '/opt/code-tools', True),
                  (Path(protocol.get('retention_runtime', {}).get('task_env_plugin', HERE / 'task_env_plugin')), '/opt/task-env-plugin', True)]
        retention = protocol.get('retention_runtime') if attempt['arm'] == 'rust' else None
        if retention:
            mounts.extend([(Path(retention['plugin']), '/opt/working-set-plugin', True),
                           (Path(retention['trust_manifest']), '/opt/retention-trust.json', True)])
        # Both arms have the same generic runtime mounts; only MCP registration differs.
        for host, guest, readonly in mounts:
            argv += ['--mount', f'type=bind,src={host},dst={guest}' + (',readonly' if readonly else '')]
        env = {'PYTHONPATH': '/opt/harness', 'PYTHONSAFEPATH': '1', 'PYTHONDONTWRITEBYTECODE': '1',
               'OPENCODE_DB': '/state/data/opencode/session.db', 'OPENCODE_CONFIG_DIR': '/state/config/opencode',
               'OPENCODE_CONFIG': '/state/config/opencode/opencode.json', 'OPENCODE_CONFIG_PROJECT_DISABLE': '1',
               'OPENCODE_DISABLE_CLAUDE_CODE': '1', 'OPENCODE_DISABLE_MODELS_FETCH': '1', 'OPENCODE_LOG_LEVEL': 'none',
               'XDG_DATA_HOME': '/state/data', 'XDG_CONFIG_HOME': '/state/config', 'XDG_CACHE_HOME': '/state/cache',
            'XDG_STATE_HOME': '/state/state', 'OPENCODE_TEST_HOME': '/state/home',
               'HOME': '/state/home',
               'CAMI_TASK_PROXY_ENV_FILE': '/state/task-proxy-env.json',
               'CAMI_TASK_PROXY_AUDIT_FILE': '/state/evidence/task-proxy-normalization.jsonl',
               'HTTP_PROXY': 'http://provider-proxy:8080', 'HTTPS_PROXY': 'http://provider-proxy:8080',
               'ALL_PROXY': 'http://provider-proxy:8080', 'NO_PROXY': 'localhost,127.0.0.1'}
        if retention:
            env.update(CAMI_RETENTION_BINARY='/opt/code-tools', CAMI_RETENTION_ROOT='/workspace',
                       CAMI_RETENTION_ARCHIVE='/state/retention-archive',
                       CAMI_RETENTION_TOOL_PREFIX='code_tools_',
                       CAMI_RETENTION_AUDIT='/state/evidence/retention-audit.jsonl',
                       CAMI_RETENTION_TRUST_MANIFEST='/opt/retention-trust.json')
        for key, value in env.items():
            argv += ['--env', key + '=' + value]
        argv += ['--entrypoint', 'python', runtime_image, '-c', 'import time;time.sleep(86400)']
        launch = call(argv)
        phases['container_launch_seconds'] = launch['wall_seconds']
        save(folder / 'launch.json', launch)
        assert launch['returncode'] == 0, 'container startup failed'
        # No auth body is materialized by this controller or written to evidence.
        if run_model:
            transfer = lifecycle.credential_pipe(name, state, lifecycle.shared_service_url(), binary=Path(protocol['opencode_binary']))
            phases['credential_transfer_seconds'] = transfer['wall_seconds']
            save(folder / 'credential-transfer.json', transfer)
            assert transfer['status'] == 'passed', 'credential import failed'
        private_values = collect_private_values(state, expect_credential=run_model)
        task_timeout = task.get('timeout_seconds', protocol['timeout_seconds'])
        specification = {'arm': attempt['arm'], 'candidate_profile': protocol['candidate_profile'],
                         'model': protocol['model'], 'turns': task['turns'] if run_model else [],
                         'timeout_seconds': task_timeout, 'token_budget': task.get('observed_token_budget', protocol['observed_token_budget'])}
        if retention:
            specification['retention'] = True
        if task.get('kind') == 'repository':
            specification['runtime_subject'] = {'module': task['subject_module'], 'source_prefix': task['source_prefix']}
        if episode_plan is not None:
            specification.pop('turns')
            specification.update(mode='episode', timeout_seconds=episode_plan['timeout_seconds'],
                                 token_budget=episode_plan['observed_token_budget'])
            process = episode.drive(name, specification, episode_plan, workspace, state,
                                    folder / 'episode', task['symlinks'], call)
        else:
            process = call(['docker', 'exec', '-i', name, 'python', '/opt/worker.py'],
                           input_bytes=json.dumps(specification).encode(), timeout=task_timeout + 100)
        phases['worker_inclusive_seconds'] = process['wall_seconds']
        process['stdout'] = process['stderr'] = '[Private diagnostics; sanitized worker evidence is exported after stopping writers.]'
        save(folder / 'worker-process.json', process)
        result['worker_returncode'] = process['returncode']
    except BaseException as error:
        result['error'] = type(error).__name__ + ': ' + str(error)
    finally:
        removal = call(['docker', 'rm', '--force', name])
        phases['container_cleanup_seconds'] = removal['wall_seconds']
        save(folder / 'container-remove.json', removal)
        writers_stopped = removal['returncode'] == 0
        result['container_cleanup_proven'] = writers_stopped
        try:
            if writers_stopped and state.exists():
                if episode_plan is not None:
                    private_values |= collect_private_values(state, expect_credential=run_model)
                publication = scrub_state_evidence(state, expect_credential=run_model, initial_private_values=private_values)
                save(folder / 'publication.json', publication)
                if publication['status'] == 'passed':
                    shutil.copytree(state / 'evidence', folder / 'evidence')
                    worker = load(folder / 'evidence/manifest.json')
                    result.update({k: worker.get(k) for k in ('usage_complete', 'observed_tokens', 'known_observed_tokens', 'session_tokens', 'assistant_requests', 'tools', 'failed_tool_calls', 'failed_commands', 'provider_tiers', 'tool_attributable_provider_tokens')})
                    result['operational'] = worker['status'] == 'passed' and result.get('worker_returncode') == 0
                    phases.update({k: worker.get(k) for k in ('startup_seconds', 'agent_interval_seconds', 'server_cleanup_seconds')})
                    if run_model and episode_plan is None:
                        grade_started = time.monotonic()
                        result.update(grade(protocol, task, workspace, worker.get('answers', []), folder))
                        phases['offline_grading_seconds'] = time.monotonic() - grade_started
                    elif episode_plan is None:
                        result['no_model_verified'] = worker.get('assistant_requests') == 0 and worker.get('known_observed_tokens') == 0
                else:
                    result['publication_error'] = publication['status']
        except BaseException as error:
            result['publication_or_grade_error'] = type(error).__name__ + ': ' + str(error)
        if writers_stopped and episode_plan is not None:
            grade_started = time.monotonic()
            outcomes = episode.finalize(folder / 'episode', episode_plan, episode_tasks, task['symlinks'],
                private_values, scrub_state_evidence,
                lambda stage_task, source, answer, stage: grade(protocol, stage_task, source, [answer], stage))
            result['episode_turns'] = outcomes
            result['quality'] = all(row['status'] == 'graded' and row['quality'] for row in outcomes)
            result['last_observed_episode_tokens_lower_bound'] = next((row['known_observed_tokens'] for row in reversed(outcomes)
                if row.get('known_observed_tokens') is not None), None)
            phases['episode_finalization_and_grading_seconds'] = time.monotonic() - grade_started
        if writers_stopped and state.exists():
            shutil.rmtree(state)
        if writers_stopped and episode_plan is not None:
            diagnostics = folder / 'episode/worker-stderr.private'
            if diagnostics.exists():
                save(folder / 'episode/diagnostics-retention.json', {'private_stderr_bytes': diagnostics.stat().st_size,
                                                                  'private_stderr_sha256': sha(diagnostics), 'body_published': False})
                diagnostics.unlink()
        result['state_removed'] = not state.exists()
        result['phases'] = phases
        save(folder / 'result.json', result)
        save(folder / 'timing.json', {'seconds': time.monotonic() - started, 'resources': resource_snapshot()})
    return result


def run_episode(args):
    """Explicit new episode invocation; never reuse an old cold attempt folder."""
    assert args.run_model, 'explicit --run-model required; no paid episode currently admitted by PM'
    protocol = verify(args.protocol.resolve())
    if protocol.get('retention_runtime'):
        if sha(args.manifest) != protocol['episode_manifest']['sha256'] or args.stage_manifest:
            raise ValueError('retention episode must use its sealed plan and admitted protocol stages')
    plan = load(args.manifest)
    tasks = {task['id']: task for task in protocol['tasks']}
    if args.stage_manifest:
        if not args.real_preparation or not args.runtime_images:
            raise ValueError('episode stage manifest requires canonical preparation and runtime images')
        stages = real_cases.load_tasks(args.stage_manifest, args.real_preparation, args.runtime_images)
        if set(tasks) & {stage['id'] for stage in stages}:
            raise ValueError('episode stage IDs must not replace existing protocol tasks')
        tasks.update({stage['id']: stage for stage in stages})
    task = episode.validate(plan, tasks)
    require_inventory(protocol, task)
    resources = resource_snapshot()
    if resources['MemAvailable'] < 768 * 1024**2 or resources['free_disk_bytes'] < 5 * 1024**3:
        raise RuntimeError('episode resource admission failed')
    args.out = args.out.resolve()
    args.out.mkdir(exist_ok=False)
    save(args.out / 'host-episode-manifest.json', plan)
    save(args.out / 'binding.json', {'protocol_sha256': sha(args.protocol), 'episode_manifest_sha256': sha(args.manifest),
        'stage_manifest_sha256': sha(args.stage_manifest) if args.stage_manifest else None,
        'runtime_images_sha256': sha(args.runtime_images) if args.runtime_images else None,
        'latency': 'Episode client span includes inter-turn IPC/pause/export/ACK; per-turn client intervals separate. Full workflow mandatory.',
        'tokens': 'Final cumulative normalized session total once; stage deltas diagnostic, no cumulative double counting.',
        'quality': 'Every stage grader must assert cumulative public prefix semantics; no live source reset or reference repair.'})
    network = network_module(args.out / 'network', protocol['image'])
    setup_started = time.monotonic()
    try:
        network.start()
        save(network.RUN / 'setup-time.json', {'seconds': time.monotonic() - setup_started})
        name = load(network.RUN / 'network-ownership.json')['network']
        result = execute(protocol, task, {'id': plan['id'], 'arm': args.arm}, args.out / 'attempt', name,
                         episode_plan=plan, episode_tasks=tasks)
        print(json.dumps({key: result.get(key) for key in ('operational', 'quality', 'observed_tokens', 'episode_turns')}))
    finally:
        if (network.RUN / 'network-ownership.json').exists():
            cleanup_started = time.monotonic()
            stop_network(network)
            save(network.RUN / 'cleanup-time.json', {'seconds': time.monotonic() - cleanup_started})


def preflight(args):
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    fixture = args.out / 'fixture'
    fixture.mkdir()
    for name, content in FILES.items():
        path = fixture / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    protocol = {'image': args.image, 'rust_binary': str(args.rust_binary.resolve()),
                'opencode_binary': str(args.opencode_binary.resolve()),
                'candidate_profile': args.candidate_profile, 'rust_profile': args.rust_profile,
                'model': {'providerID': 'openai', 'id': 'gpt-6.1-sol', 'variant': 'high'},
                'configurations': {arm: configuration(arm, args.candidate_profile, rust_profile=args.rust_profile) for arm in ('native', 'rust')},
                'timeout_seconds': 60, 'observed_token_budget': 100000}
    network = network_module(args.out / 'network', protocol['image'])
    records = []
    try:
        network.start()
        name = load(network.RUN / 'network-ownership.json')['network']
        for arm in ('native', 'rust'):
            result = execute(protocol, {'fixture': str(fixture), 'turns': [], 'id': 'preflight'},
                             {'id': arm, 'arm': arm}, args.out / arm, name, run_model=False)
            records.append(result)
            assert result['operational'] and result['no_model_verified'] and result['container_cleanup_proven'] and result['state_removed'], result
    finally:
        if (network.RUN / 'network-ownership.json').exists():
            stop_network(network)
        save(args.out / 'preflight.json', {'records': records, 'model_calls': 0})
    print(json.dumps({'preflight': str(args.out), 'passed': True, 'model_calls': 0}))


def require_inventory(protocol, task):
    if protocol.get('retention_runtime'):
        proof = load(protocol['retention_runtime']['proof'])
        if (not proof.get('passed') or proof.get('real_model_calls') != 0
                or proof.get('rust_sha256') != protocol['rust_sha256']
                or proof.get('opencode_sha256') != protocol['opencode_sha256']
                or not proof.get('raw_history_unchanged') or not proof.get('exact_original_recall')):
            raise RuntimeError('retention actual projection/recall proof missing')
        return
    if protocol['candidate_profile'] == 'replacement':
        image = task.get('runtime_image', protocol['image'])
        if image not in protocol.get('inventory_readiness_by_image', {}):
            raise RuntimeError('task image inventory proof is deferred; no paid execution admitted')


def run(args):
    assert args.run_model, 'explicit --run-model required'
    protocol = verify(args.protocol.resolve())
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    if (args.out / 'STOPPED.json').exists():
        raise ValueError('study explicitly stopped; preserve it and create a new protocol')
    identity = {'protocol_sha256': sha(args.protocol)}
    binding = args.out / 'protocol-binding.json'
    if binding.exists():
        assert load(binding) == identity
    else:
        save(binding, identity)
    network = network_module(args.out / ('network-' + uuid.uuid4().hex), protocol['image'])
    setup_started = time.monotonic()
    try:
        network.start()
        save(network.RUN / 'setup-time.json', {'seconds': time.monotonic() - setup_started})
        name = load(network.RUN / 'network-ownership.json')['network']
        tasks = {task['id']: task for task in protocol['tasks']}
        attempts = 0
        for attempt in protocol['attempts']:
            folder = args.out / attempt['id']
            if (folder / 'timing.json').exists():
                continue  # Immutable terminal attempt, including failures; never rerun.
            if folder.exists():
                raise ValueError('incomplete attempt requires audit, never silently retry')
            require_inventory(protocol, tasks[attempt['task_id']])
            resources = resource_snapshot()
            if resources['MemAvailable'] < 768 * 1024**2 or resources['free_disk_bytes'] < 5 * 1024**3:
                raise RuntimeError('resource admission failed before new model session')
            if sum(p.stat().st_size for p in args.out.rglob('*') if p.is_file()) > 1700 * 1024**2:
                raise RuntimeError('evidence retention admission limit; preserve existing artifacts before continuing')
            result = execute(protocol, tasks[attempt['task_id']], attempt, folder, name)
            print(json.dumps({'id': attempt['id'], 'quality': result['quality'], 'operational': result['operational'], 'observed_tokens': result['observed_tokens']}), flush=True)
            attempts += 1
            if not result['container_cleanup_proven'] or not result['state_removed'] or not result['operational'] or not result['usage_complete']:
                raise RuntimeError('operational/usage failure; diagnose before any more paid attempts')
            if attempts >= args.max_attempts:
                break
    finally:
        if (network.RUN / 'network-ownership.json').exists():
            stopped = time.monotonic()
            stop_network(network)
            save(network.RUN / 'cleanup-time.json', {'seconds': time.monotonic() - stopped})


def analyze(args):
    protocol = load(args.protocol)
    rows = []
    for attempt in protocol['attempts']:
        folder = args.out / attempt['id']
        row = {**attempt, 'seconds': None, 'observed_tokens': None, 'quality': None, 'operational': None, 'status': 'not_started'}
        if (folder / 'result.json').exists():
            row.update(load(folder / 'result.json'))
        if (folder / 'timing.json').exists():
            row['seconds'] = load(folder / 'timing.json')['seconds']
            row['status'] = 'terminal'
        rows.append(row)
    ratios = []
    for task in protocol['tasks']:
        group = [row for row in rows if row['task_id'] == task['id']]
        metrics = {}
        for metric in ('seconds', 'observed_tokens'):
            by_arm = {arm: [r[metric] for r in group if r['arm'] == arm] for arm in ('native', 'rust')}
            metrics[metric] = (statistics.mean(by_arm['rust']) / statistics.mean(by_arm['native'])
                               if all(v is not None for values in by_arm.values() for v in values) and statistics.mean(by_arm['native']) else None)
        ratios.append({'task_id': task['id'], **metrics})
    result = {'schema': 'cami-rust-tools-development-results/1', 'scheduled': len(rows),
              'terminal': sum(r['seconds'] is not None for r in rows), 'rows': rows, 'task_ratios': ratios,
              'median_task_ratios': {m: statistics.median([r[m] for r in ratios]) if all(r[m] is not None for r in ratios) else None for m in ('seconds', 'observed_tokens')},
              'efficacy_claim_allowed': False, 'reason': 'Development only; tiny pilots and disclosed tasks cannot establish independent efficacy.',
              'tool_attributable_provider_tokens': None, 'limitations': protocol['limitations']}
    save(args.out / 'analysis.json', result)
    print(json.dumps({key: value for key, value in result.items() if key != 'rows'}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    freeze_parser = sub.add_parser('freeze')
    freeze_parser.add_argument('--image', required=True)
    freeze_parser.add_argument('--rust-binary', type=Path, required=True)
    freeze_parser.add_argument('--opencode-binary', type=Path, default=Path('/root/.opencode/bin/opencode'))
    freeze_parser.add_argument('--out', type=Path, required=True)
    freeze_parser.add_argument('--repetitions', type=int, default=1)
    freeze_parser.add_argument('--order-seed', type=int, default=20261209)
    freeze_parser.add_argument('--tasks', nargs='+')
    freeze_parser.add_argument('--setup-evidence', nargs='*')
    freeze_parser.add_argument('--candidate-profile', choices=['additive', 'replacement'], default='additive')
    freeze_parser.add_argument('--rust-profile', choices=['compatibility', 'context'], default='compatibility')
    freeze_parser.add_argument('--primary-latency', choices=['full-workflow', 'client-observed'], default='full-workflow')
    freeze_parser.add_argument('--inventory-proof', type=Path)
    freeze_parser.add_argument('--image-inventory-proof', type=Path, action='append')
    freeze_parser.add_argument('--real-manifest', type=Path)
    freeze_parser.add_argument('--real-preparation', type=Path)
    freeze_parser.add_argument('--runtime-images', type=Path)
    check_parser = sub.add_parser('preflight')
    check_parser.add_argument('--image', required=True)
    check_parser.add_argument('--rust-binary', type=Path, required=True)
    check_parser.add_argument('--opencode-binary', type=Path, default=Path('/root/.opencode/bin/opencode'))
    check_parser.add_argument('--out', type=Path, required=True)
    check_parser.add_argument('--candidate-profile', choices=['additive', 'replacement'], default='additive')
    check_parser.add_argument('--rust-profile', choices=['compatibility', 'context'], default='compatibility')
    episode_parser = sub.add_parser('episode')
    episode_parser.add_argument('--protocol', type=Path, required=True)
    episode_parser.add_argument('--manifest', type=Path, required=True)
    episode_parser.add_argument('--stage-manifest', type=Path)
    episode_parser.add_argument('--real-preparation', type=Path)
    episode_parser.add_argument('--runtime-images', type=Path)
    episode_parser.add_argument('--out', type=Path, required=True)
    episode_parser.add_argument('--arm', choices=['native', 'rust'], required=True)
    episode_parser.add_argument('--run-model', action='store_true')
    for name in ('run', 'analyze'):
        command = sub.add_parser(name)
        command.add_argument('--protocol', type=Path, required=True)
        command.add_argument('--out', type=Path, required=True)
        if name == 'run':
            command.add_argument('--run-model', action='store_true')
            command.add_argument('--max-attempts', type=int, default=2)
    args = parser.parse_args()
    {'freeze': freeze, 'run': run, 'analyze': analyze, 'preflight': preflight, 'episode': run_episode}[args.operation](args)


if __name__ == '__main__':
    main()
