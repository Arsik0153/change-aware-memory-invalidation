"""One prospective fresh pair, using the unchanged sealed v1 runtime and harness."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
BASE = ROOT / 'runs/rust-tools-retention-completion-20261210-v2'
OLD = ROOT / 'runs/rust-tools-retention-episode-20261210-v1'
sys.path.insert(0, str(ROOT / 'scripts/rust_tools_benchmark'))
import run


def freeze():
    prior = OLD / 'sealed/protocol.json'
    protocol = run.verify(prior)
    plan = run.load(OLD / 'sealed/episode.json')
    BASE.mkdir(exist_ok=False)
    sealed = BASE / 'sealed'
    sealed.mkdir()
    plan.update(id='retention-completion-requests-line-relay-v2',
                timeout_seconds=1800, observed_token_budget=2000000)
    run.save(sealed / 'episode.json', plan)
    protocol.update(git_commit=run.call(['git', 'rev-parse', 'HEAD'])['stdout'].strip(),
                    timeout_seconds=1800, observed_token_budget=2000000,
                    episode_manifest={'path': str(sealed / 'episode.json'),
                                      'sha256': run.sha(sealed / 'episode.json')},
                    attempts=[{'id': plan['id'] + '-' + arm, 'arm': arm} for arm in ('native', 'rust')])
    protocol['primary']['comparison'] = 'One fresh ordered native then Rust pair; descriptive same-task diagnostic, not reproducible efficacy evidence.'
    protocol['completion'] = {
        'prior_protocol': {'path': str(prior), 'sha256': run.sha(prior)},
        'prior_report': {'path': str(ROOT / 'reports/rust-tools-retention-20261210-v1/receipt.json'),
                         'sha256': run.sha(ROOT / 'reports/rust-tools-retention-20261210-v1/receipt.json')},
        'recovery': 'Final native assistant lacks usage; deleted private database and no T3 terminal snapshot make honest full-total continuation impossible.',
        'cap_rationale': 'Prior native stopped at >=764841 tokens and 674.097 s during T3 after its focused tests passed. 2M tokens is >2.6x that lower bound and 1800 s >2.6x spent time; finite safety ceilings, not guarantees. Same enlarged caps apply to Rust.',
        'claim': 'If both episodes complete and all three cumulative snapshots pass, report native/Rust complete client-span and observed-token ratios for this one fresh pair only. Also report full workflow. Otherwise no equal-quality complete ratio.',
        'repeat_policy': 'Exactly one fresh pair; no retries, replacements, winner selection, repairs, product changes or further iteration. All failed requests/commands, unknown usage and any provider-reported retries remain in raw evidence.',
        'resource_policy': {'poll_seconds': 5, 'minimum_available_bytes': 768 * 1024**2,
                            'minimum_free_disk_bytes': 5 * 1024**3,
                            'action': 'Stop only this arm launch.json container after label verification; let unchanged harness export and clean. No next arm after guard breach.'},
        'production_settings': 'Same optimized release binary, working-set optional plugin, native tools and execute batching; no call forcing. Both use common production HTTP adapter, disabled auto-compaction as in v1, no warm session reuse. Native read/grep/glob retained, candidate replaces them with context/read/history/apply; shell/patch/execute fallback remains.',
        'measurement_limits': 'Observed input/output/reasoning/cache.read/cache.write disjoint normalization, each raw assistant ID counted once; hidden provider retries/billing and tool-specific attribution unknown. Paid request serialization not captured. Model alias is not an immutable weights attestation. Shared-server load recorded. Fixed order and one authored episode do not establish adoption or general 2x efficacy.',
        'monitor_source': {'path': str(Path(__file__)), 'sha256': run.sha(Path(__file__))},
        'expected_pair_minutes': [20, 35],
        'hard_model_pair_minutes': 60,
    }
    run.save(sealed / 'protocol.json', protocol)
    run.save(sealed / 'seal.json', {'sha256': run.sha(sealed / 'protocol.json')})
    for path in sealed.iterdir():
        path.chmod(0o444)
    run.verify(sealed / 'protocol.json')
    print(json.dumps({'protocol': str(sealed / 'protocol.json'), 'sha256': run.sha(sealed / 'protocol.json'), 'model_calls': 0}))


def stop_owned(arm):
    launch = BASE / arm / 'attempt/launch.json'
    if not launch.exists():
        return {'status': 'no_worker_launch'}
    argv = run.load(launch)['argv']
    name = argv[argv.index('--name') + 1]
    inspected = run.call(['docker', 'inspect', name, '--format', '{{json .Config.Labels}}'])
    if inspected['returncode']:
        return {'status': 'worker_already_absent', 'container': name}
    if json.loads(inspected['stdout']).get('cami.rust.dev.owned') != 'true':
        raise RuntimeError('refuse stop without ownership label')
    return {'container': name, 'stop': run.call(['docker', 'stop', '--time', '10', name], timeout=20)}


def execute_pair():
    protocol_path = BASE / 'sealed/protocol.json'
    protocol = run.verify(protocol_path)
    admission = run.load(BASE / 'admission.json')
    assert admission['protocol_sha256'] == run.sha(protocol_path) and admission['paid_execution_authorized'] is True
    assert protocol['completion']['monitor_source']['sha256'] == run.sha(Path(__file__))
    assert not any((BASE / arm).exists() for arm in ('native', 'rust')), 'no reuse/retry'
    policy = protocol['completion']['resource_policy']
    started = time.monotonic()
    guard_breached = False
    records = []
    for arm in ('native', 'rust'):
        resources = run.resource_snapshot()
        if resources['MemAvailable'] < policy['minimum_available_bytes'] or resources['free_disk_bytes'] < policy['minimum_free_disk_bytes']:
            run.save(BASE / f'{arm}-not-admitted.json', resources)
            break
        command = [sys.executable, str(ROOT / 'scripts/rust_tools_benchmark/run.py'), 'episode',
                   '--protocol', str(protocol_path), '--manifest', str(BASE / 'sealed/episode.json'),
                   '--out', str(BASE / arm), '--arm', arm, '--run-model']
        arm_started = time.monotonic()
        with (BASE / f'{arm}-controller.log').open('x') as output, (BASE / f'{arm}-resources.jsonl').open('x') as monitor:
            process = subprocess.Popen(command, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT)
            poll = 0
            while True:
                sample = {'time_ns': time.time_ns(), 'elapsed_seconds': time.monotonic() - arm_started,
                          'resources': run.resource_snapshot(), 'controller_returncode': process.poll()}
                launch = BASE / arm / 'attempt/launch.json'
                if poll % 6 == 0 and launch.exists():
                    argv = run.load(launch)['argv']
                    name = argv[argv.index('--name') + 1]
                    stats = run.call(['docker', 'stats', '--no-stream', '--format', '{{json .}}', name], timeout=5)
                    sample['docker_stats'] = stats
                if (sample['resources']['MemAvailable'] < policy['minimum_available_bytes']
                        or sample['resources']['free_disk_bytes'] < policy['minimum_free_disk_bytes']):
                    guard_breached = True
                    sample['guard_breach'] = stop_owned(arm)
                monitor.write(json.dumps(sample) + '\n')
                monitor.flush()
                if process.poll() is not None:
                    break
                time.sleep(policy['poll_seconds'])
                poll += 1
            records.append({'arm': arm, 'returncode': process.returncode, 'seconds': time.monotonic() - arm_started,
                            'guard_breached': guard_breached, 'command': command})
        run.save(BASE / 'pair-ledger.json', {'seconds': time.monotonic() - started, 'arms': records})
        if guard_breached:
            break


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['freeze', 'run'])
    args = parser.parse_args()
    freeze() if args.mode == 'freeze' else execute_pair()
