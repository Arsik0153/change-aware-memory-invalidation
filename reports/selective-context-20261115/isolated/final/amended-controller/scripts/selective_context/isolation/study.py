"""Sealed source-only native-context studies with isolated agents and offline grading."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time

ROOT = Path(__file__).resolve().parents[3]
RUN = ROOT / 'runs/selective-isolated'
REPORT = ROOT / 'reports/selective-context-20261115/isolated'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x') as stream:
        json.dump(value, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())


def load(path):
    return json.loads(path.read_text())


def normalize_task(text):
    old = str(ROOT / 'runs/selective-final/testenv/bin/python')
    return text.replace(old, 'python3')


def code_files():
    paths = [Path(__file__), ROOT / 'scripts/selective_context/isolation/container_session.py',
             ROOT / 'scripts/selective_context/isolation/grade.py', RUN / 'runtime/native_worker.py']
    paths += sorted((ROOT / 'scripts/opencode_benchmark/harness').glob('*.py'))
    paths += [ROOT / 'scripts/opencode_benchmark/controller/fixed_grader.py']
    return {str(p.relative_to(ROOT)): sha(p) for p in paths}


def verify_admission(admission):
    for relative, expected in admission['artifacts'].items():
        assert sha(RUN / relative) == expected, 'admission evidence changed: ' + relative


def validate_tasks(tasks):
    identifiers = set()
    for task in tasks:
        for field in ('id', 'repository', 'folder', 'task', 'input_hashes', 'metadata_sha256'):
            if field not in task:
                raise ValueError('task input contract missing ' + field)
        if task['id'] in identifiers:
            raise ValueError('duplicate task id')
        identifiers.add(task['id'])
        if any(not isinstance(task[k], str) or not task[k] for k in ('id','repository','folder','task')):
            raise ValueError('task input contract requires nonempty strings')
        hashes = task['input_hashes']
        if not isinstance(hashes, dict) or not hashes:
            raise ValueError('task input_hashes must be a nonempty map')
        for name, digest in [*hashes.items(), ('task.json', task['metadata_sha256'])]:
            if (not isinstance(name, str) or Path(name).is_absolute() or '..' in Path(name).parts
                    or not isinstance(digest, str) or len(digest) != 64
                    or any(c not in '0123456789abcdef' for c in digest)):
                raise ValueError('invalid task input_hashes/metadata_sha256')


def apply_controller_amendment(protocol, destination, amendment_path):
    amendment = load(amendment_path)
    assert sha(amendment_path) == load(amendment_path.with_name('controller-amendment-seal.json'))['sha256']
    assert amendment['original_protocol_sha256'] == sha(destination/'protocol.json')
    assert amendment['original_source_files'] == protocol['source_files']
    assert amendment['controller_source_files'] == code_files()
    changed = {p for p in protocol['source_files'] if code_files().get(p) != protocol['source_files'][p]}
    assert changed == {'scripts/selective_context/isolation/study.py'}
    assert set(protocol['source_files']) == set(code_files())
    for name, expected in amendment['maintenance_sources'].items():
        assert (ROOT/name).resolve().is_relative_to(ROOT) and sha(ROOT/name) == expected
    assert len(amendment['tasks']) == len(protocol['tasks'])
    for original, repaired in zip(protocol['tasks'], amendment['tasks']):
        assert all(repaired.get(k) == v for k, v in original.items()), 'amendment changed frozen task data'
        assert set(repaired)-set(original) <= {'input_hashes','metadata_sha256','canonical_hashes'}
    assert sha(ROOT/amendment['input_proof']['path']) == amendment['input_proof']['sha256']
    return {**protocol, 'tasks': amendment['tasks']}


def freeze(args):
    admission = load(REPORT/'runtime-admission.json')
    verify_admission(admission)
    assert admission['image'] == args.image
    for relative in admission['passed_controls']:
        assert load(RUN / relative)['passed'], 'endpoint/composition admission incomplete'
    boundary = load(RUN / admission['boundary'])
    assert all(boundary[k] for k in ('readonly_mount_enforced','host_canary_inaccessible',
                                    'direct_egress_blocked','nonprovider_egress_blocked','provider_route_reachable'))
    admitted = load(REPORT/'docker-admission-v4.json')
    assert len(admitted) == 30 and all(t['base']['code'] != 0 and t['gold']['code'] == 0 for t in admitted)
    assert args.image == load(REPORT/'native-runtime.json')['image']
    if args.phase == 'final':
        decision = load(REPORT/'development-v2/decision.json')
        assert decision['complete'] and decision['candidate'] == args.candidate
    manifest = load(args.manifest)
    tasks = manifest['tasks']
    validate_tasks(tasks)
    expected = 30 if args.phase == 'final' else 2
    assert len(tasks) == expected
    excluded = set(load(REPORT / 'cohort-exclusion.json')['excluded_exposed_tasks'])
    assert (not excluded.intersection(t['id'] for t in tasks)) if args.phase == 'final' else (excluded == {t['id'] for t in tasks})
    for task in tasks:
        task['task'] = normalize_task(task['task'])
    arms = ['plain', args.candidate] if args.phase == 'final' else ['plain', 'initial', 'working-set', 'incremental']
    order = []
    for ti, task in enumerate(tasks):
        for rep in range(5):
            offset = (ti + rep) % len(arms)
            for arm in arms[offset:] + arms[:offset]:
                order.append({'id': f'{ti+1:02d}-{rep+1}-{arm}', 'task_id': task['id'], 'rep': rep+1, 'arm': arm})
    protocol = {'schema': 'cami-isolated-native-study/1', 'phase': args.phase,
                'model': 'openai/gpt-6.1-sol#high', 'tasks': tasks, 'attempts': order,
                'image': args.image, 'runtime_identity': load(args.runtime_identity),
                'wheel_sha256': sha(ROOT / load(REPORT/'native-runtime.json')['wheel']),
                'grader_image': 'sha256:21fd60d05def7695a67e41efc6646febb92879c6217c48fa21e41e01b7583ab8',
                'candidate': args.candidate, 'network': load(RUN / 'network-ownership.json'),
                'source_files': code_files(), 'repetitions': 5, 'budget': 1800,
                'reported_token_budget': 2000000, 'admission_sha256': sha(REPORT/'runtime-admission.json'),
                'time_boundary': 'Before fresh source copy and initial Git commit, through native container startup/auth/session, every hook, model/tools, cleanup, offline canonical grading and durable result. Timing-receipt write excluded. Corpus admission and analysis are separate experimental setup costs.',
                'tokens': 'Observed disjoint native input+output+reasoning+cache.read+cache.write, never summing session and message totals. Partial/missing terminal usage remains unknown. Native normalizer loses provider field missingness; hidden provider retries and subscription billing not certified.',
                'estimator': 'Median task ratio of arm mean full costs over five repetitions; task-cluster bootstrap 95% interval. Failures retained. No successful-only denominator or task replacements.',
                'development_selection': 'First prefer candidates with no development quality loss and complete operational/usage records. Minimize geometric mean of total-time/plain and all-token/plain ratios; ties prefer incremental, then working-set, then initial. If none eligible, diagnostic fallback is incremental and no efficacy claim is allowed.',
                'target': 'Both time and all-token median task ratio and bootstrap upper bound <=0.5, complete observed usage/operational accounting, no observed overall or per-repository quality regression.',
                'isolation': 'Private rootless-capability agent container, internal network, provider-only opaque CONNECT relay. Only fresh base workspace, empty memory and private runtime state mounted. No gold, hidden tests, corpus Git history, host repository or Docker socket. Grading separately offline with trusted canonical tests.',
                'paired_settings': 'All arms use the same installed plugin, native tool configuration, 20-step agent, conditional source guidance, HTTP transport with no compression, admitted provider-default context-limit errors without the unsupported truncation parameter, Python 3.12.3 and pinned image. Plain profile inserts no CAMI source. Fresh state per attempt.',
                'limits': ['Public historical commit descriptions, not private user traffic; training exposure unknown.', 'Cold fresh task study does not estimate warm chronological cross-task reuse.', 'Source symbols indexed for Python; TypeScript natural-language symbol selection unsupported.', 'Shared VPS; host load recorded, no claimed dedicated benchmark host.', 'Provider token normalization and unseen retries prevent certifying actual billed totals.']}
    destination = REPORT / args.phase
    save(destination / 'protocol.json', protocol)
    save(destination / 'seal.json', {'sha256': sha(destination / 'protocol.json'), 'time_ns': time.time_ns()})
    for name, expected_hash in protocol['source_files'].items():
        assert sha(ROOT / name) == expected_hash
        copy = destination / 'frozen-controller' / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, copy)


def git_initial(work):
    environment = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    environment.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_SYSTEM='/dev/null')
    for argv in [['git', 'init', '-q', str(work)], ['git', '-C', str(work), 'add', '.'],
                 ['git', '-C', str(work), '-c', 'user.name=CAMI', '-c', 'user.email=cami@example.invalid', 'commit', '-qm', 'Initial source only']]:
        subprocess.run(argv, env=environment, check=True, capture_output=True)


def usage_from(evidence):
    result = {'tokens': None, 'known_tokens': None, 'usage_complete': False, 'usage': None}
    if not (evidence / 'usage.json').exists():
        return result
    usage = load(evidence / 'usage.json').get('session_tokens')
    if not isinstance(usage, dict):
        return result
    try:
        parts = {k: usage[k] for k in ('input', 'output', 'reasoning')}
        parts.update(cache_read=usage['cache']['read'], cache_write=usage['cache']['write'])
        if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in parts.values()):
            return result
        result.update(known_tokens=sum(parts.values()), usage=parts)
        session = load(evidence / 'session.json')
        messages = load(evidence / 'messages.json')
        assistants = [m for m in messages if m.get('type') == 'assistant']
        errors = sum(bool(m.get('error')) for m in assistants)
        result['provider_error_messages'] = errors
        terminal = (bool(session.get('time', {}).get('idle')) and session.get('outcome') == 'succeeded'
                    and bool(assistants) and not errors)
        if terminal:
            result.update(tokens=sum(parts.values()), usage_complete=True,
                          token_work=sum(parts[k] for k in ('input','output','reasoning','cache_write')))
    except (KeyError, TypeError, OSError, ValueError):
        pass
    return result


def run(args):
    destination = REPORT / args.phase
    assert sha(destination / 'protocol.json') == load(destination / 'seal.json')['sha256']
    protocol = load(destination / 'protocol.json')
    amendment = getattr(args, 'controller_amendment', None)
    if amendment:
        protocol = apply_controller_amendment(protocol, destination, amendment)
    else:
        assert protocol['source_files'] == code_files(), 'runtime/controller changed after sealing'
    validate_tasks(protocol['tasks'])
    assert protocol['admission_sha256'] == sha(REPORT/'runtime-admission.json')
    verify_admission(load(REPORT/'runtime-admission.json'))
    stopped = []
    signal.signal(signal.SIGTERM, lambda signum, frame: stopped.append(signum))
    tasks = {t['id']: t for t in protocol['tasks']}
    specification = importlib.util.spec_from_file_location('isolated_grader', ROOT / 'scripts/selective_context/isolation/grade.py')
    grader = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(grader)
    runtime = destination / 'runtime-identity.json'
    if not runtime.exists():
        save(runtime, protocol['runtime_identity'])
    for attempt in protocol['attempts']:
        if stopped or (destination/'STOP_AFTER_ATTEMPT').exists():
            return  # Current attempt was durably captured before stopping.
        target = RUN / args.phase / 'attempts' / attempt['id']
        if (target / 'timing.json').exists():
            continue
        if target.exists():
            raise ValueError('Incomplete owned attempt needs audit; never silently replay: ' + str(target))
        started = time.monotonic()
        target.mkdir(parents=True)
        save(target / 'start.json', {'attempt': attempt, 'time_ns': time.time_ns(), 'loadavg': os.getloadavg()})
        task = tasks[attempt['task_id']]
        fixture = Path(task['folder'])
        result = {**attempt, 'status': 'failed', 'quality': False, 'operational': False}
        try:
            assert sha(fixture / 'task.json') == task['metadata_sha256']
            actual = {str(p.relative_to(fixture/'base')): sha(p) for p in (fixture/'base').rglob('*') if p.is_file()}
            assert actual == task['input_hashes'], 'base source changed before model admission'
            for name, expected in task.get('canonical_hashes', {}).items():
                assert sha(fixture/'gold'/name) == expected, 'canonical check changed before model admission'
            work = target / 'work'
            shutil.copytree(fixture / 'base', work)
            git_initial(work)
            memory = target / 'memory'
            memory.mkdir()
            prompt = target / 'task.txt'
            prompt.write_text(task['task'])
            command = [str(ROOT / '.venv/bin/python'), str(ROOT / 'scripts/selective_context/isolation/container_session.py'),
                       '--isolated-network', protocol['network']['network'], '--native-mode', attempt['arm'],
                       '--native-worker', str(RUN / 'runtime/native_worker.py'), '--arm', 'plain',
                       '--workspace', str(work), '--state-dir', str(target / 'state'), '--memory-dir', str(memory),
                       '--out', str(target / 'session'), '--run-model', '--prompt-file', str(prompt),
                       '--image', protocol['image'], '--runtime-manifest', str(runtime),
                       '--cami-source', str(RUN / 'runtime/source'), '--adapter-dir', str(RUN / 'runtime/adapter'),
                       '--timeout-seconds', '900', '--reported-token-budget', str(protocol['reported_token_budget'])]
            save(target / 'command.json', command)
            with (target / 'host.log').open('x') as log:
                # The owned lifecycle enforces model/tool deadlines and stops its
                # container in finally. Killing that parent would bypass cleanup.
                process = subprocess.run(command, stdout=log, stderr=log)
            result['returncode'] = process.returncode
            evidence = target / 'session/evidence'
            result.update(usage_from(evidence))
            audits = [json.loads(s) for s in (evidence / 'context-projection.jsonl').read_text().splitlines()] if (evidence / 'context-projection.jsonl').exists() else []
            result['context_statuses'] = [a['status'] for a in audits]
            result['context_hook_ms'] = sum(a.get('elapsedMs', 0) for a in audits)
            result['removed_intervals'] = sum(len(a.get('removals', [])) for a in audits)
            status = 'plain' if attempt['arm'] == 'plain' else 'projected'
            messages = load(evidence/'messages.json') if (evidence/'messages.json').exists() else []
            assistant_count = sum(m.get('type') == 'assistant' for m in messages)
            session_id = load(evidence/'created-session.json')['data']['id'] if (evidence/'created-session.json').exists() else None
            coverage = (bool(audits) and len(audits) == assistant_count
                        and [a.get('requestSequence') for a in audits] == list(range(1, assistant_count+1))
                        and all(a.get('sessionID') == session_id for a in audits))
            result['audit_coverage_complete'] = coverage
            result['assistant_requests'] = assistant_count
            result['operational'] = process.returncode == 0 and coverage and all(a['status'] == status for a in audits)
            removal = target/'session/owned-container-remove.json'
            result['container_cleanup_proven'] = removal.exists() and load(removal)['returncode'] == 0
            grade = grader.grade(work, fixture, target / 'grade')
            result['quality'] = grade['quality_pass']
            for name, expected in task.get('canonical_hashes', {}).items():
                assert sha(fixture/'gold'/name) == expected, 'canonical check changed during execution'
            result['status'] = 'terminal'
        except Exception as error:
            result['error'] = type(error).__name__ + ': ' + str(error)
            # Preserve all usage already published even when grading/controller fails.
            result.update(usage_from(target / 'session/evidence'))
        save(target / 'result.json', result)
        save(target / 'timing.json', {'seconds': time.monotonic() - started, 'loadavg': os.getloadavg()})
        print(json.dumps({k: result.get(k) for k in ('id','quality','operational','tokens','error')}), flush=True)
        if not result.get('container_cleanup_proven', False):
            raise RuntimeError('Owned container cleanup not proven; next attempt not admitted')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['freeze', 'run'])
    parser.add_argument('--phase', choices=['development', 'development-v2', 'final'], required=True)
    parser.add_argument('--manifest', type=Path)
    parser.add_argument('--runtime-identity', type=Path)
    parser.add_argument('--image')
    parser.add_argument('--candidate', choices=['initial','working-set','incremental'], default='incremental')
    parser.add_argument('--controller-amendment', type=Path)
    options = parser.parse_args()
    (freeze if options.operation == 'freeze' else run)(options)
