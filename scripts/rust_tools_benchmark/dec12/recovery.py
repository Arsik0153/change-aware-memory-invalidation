"""Prospective resource/receipt overlay; original frozen controller stays unchanged."""
import argparse
import datetime
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import live

BASE_RESOURCES = live.resources
BASE_SAVE = live.run.save
BASE_VERIFY = live.verify


def resources(folder):
    try:
        value = BASE_RESOURCES(folder)
        counters = {line.split()[0]: int(line.split()[1]) for line in Path('/proc/vmstat').read_text().splitlines()
                    if line.startswith(('pswpin ', 'pswpout '))}
        page = os.sysconf('SC_PAGE_SIZE')
        value.update(swap_in_bytes=counters['pswpin'] * page, swap_out_bytes=counters['pswpout'] * page)
        full = next(line for line in Path('/proc/pressure/memory').read_text().splitlines() if line.startswith('full '))
        fields = dict(item.split('=', 1) for item in full.split()[1:])
        value['memory_psi_full_avg10_percent'] = float(fields['avg10'])
        if not 0 <= value['memory_psi_full_avg10_percent'] <= 100:
            raise ValueError('PSI bound')
        value['telemetry_complete'] = True
        return value
    except Exception as error:
        return {'telemetry_complete': False, 'telemetry_error': type(error).__name__, 'MemAvailable': 0,
                'free_disk_bytes': 0, 'evidence_bytes': 0, 'monotonic_ns': time.monotonic_ns()}


def admit(folder):
    value = resources(folder)
    if not value['telemetry_complete'] or value['MemAvailable'] < 768 * 1024**2 or value['free_disk_bytes'] < 5 * 1024**3 or value['evidence_bytes'] >= 2 * 1024**3:
        raise RuntimeError('amended resource admission failed')
    return value


def guard(readings):
    value = readings[-1]
    cause = None
    if not value.get('telemetry_complete'):
        cause = 'missing resource telemetry'
    elif value['MemAvailable'] < 512 * 1024**2:
        cause = 'MemAvailable below512MiB'
    elif value['free_disk_bytes'] < 5 * 1024**3:
        cause = 'disk below5GiB'
    elif value['evidence_bytes'] >= 2 * 1024**3:
        cause = 'evidence at2GiB'
    elif len(readings) >= 6:
        recent = readings[-6:]
        if any(not row.get('telemetry_complete') for row in recent):
            cause = 'missing resource telemetry'
        else:
            intervals = []
            for before, after in zip(recent, recent[1:]):
                seconds = (after['monotonic_ns'] - before['monotonic_ns']) / 1e9
                if seconds <= 0 or after['swap_out_bytes'] < before['swap_out_bytes'] or after['swap_in_bytes'] < before['swap_in_bytes']:
                    cause = 'nonmonotonic resource telemetry'
                    break
                intervals.append({'seconds': seconds,
                    'swap_in_bytes_per_second': (after['swap_in_bytes'] - before['swap_in_bytes']) / seconds,
                    'swap_out_bytes_per_second': (after['swap_out_bytes'] - before['swap_out_bytes']) / seconds,
                    'active_pressure': after['MemAvailable'] < 768 * 1024**2 or after['memory_psi_full_avg10_percent'] >= 5})
            value['recent_swap_intervals'] = intervals
            if not cause and sum(row['seconds'] for row in intervals) >= 5 and all(
                    row['swap_out_bytes_per_second'] > 16 * 1024**2 and row['active_pressure'] for row in intervals):
                cause = 'sustained swap-out with active memory pressure'
    if cause:
        value['guard_trigger'] = cause
    return cause is not None


def save(path, value):
    if path.name == 'STOPPED.json':
        if path.exists():
            # First causal record is immutable; later errors remain separate.
            path = path.with_name('STOPPED-followup-' + uuid.uuid4().hex + '.json')
        elif isinstance(value, dict) and isinstance(value.get('resources'), dict):
            value = {**value, 'first_cause': value['resources'].get('guard_trigger', value.get('reason'))}
    return BASE_SAVE(path, value)


def prepare(args):
    protocol = BASE_VERIFY(args.protocol.resolve())
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    stopped = args.failed_run / 'STOPPED.json'
    if not stopped.exists():
        raise ValueError('recovery requires retained stopped infrastructure attempt')
    records = list(args.failed_run.glob('*/result.json'))
    if len(records) != 1 or (records[0].parent / 'worker-process.json').exists():
        raise ValueError('only the zero-model pre-worker failure is covered')
    amendment = {'schema': 'cami-dec12-resource-recovery/1', 'created_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'protocol': {'path': str(args.protocol.resolve()), 'sha256': live.sha(args.protocol)},
        'failed_run': str(args.failed_run.resolve()), 'failed_stop_sha256': live.sha(stopped),
        'overlay_sha256': live.sha(Path(__file__)), 'schedule': protocol['attempts'],
        'scope': 'Only prospective resource guard telemetry and first-stop-cause preservation; product, tool/model configurations, tasks, order, grading, budgets and hard resource floors unchanged',
        'guard': {'admission_MemAvailable_bytes': 768 * 1024**2, 'active_stop_MemAvailable_bytes': 512 * 1024**2,
                  'min_disk_bytes': 5 * 1024**3, 'max_evidence_bytes': 2 * 1024**3,
                  'swap': 'Five observed intervals totaling at least5seconds, each pswpout>16MiB/s and each active pressure: MemAvailable<768MiB or memory PSI full avg10>=5%; pswpin diagnostic only; missing/nonmonotonic telemetry fails safe',
                  'memory_cgroup_bytes': 1200 * 1024**2},
        'frozen_changes': False, 'model_outcomes_available': False, 'paid_restart_authorized': False}
    shutil.copyfile(Path(__file__), args.out / 'overlay.py')
    save(args.out / 'amendment.json', amendment)
    save(args.out / 'seal.json', {'sha256': live.sha(args.out / 'amendment.json')})
    print(json.dumps({'amendment': str(args.out / 'amendment.json'), 'sha256': live.sha(args.out / 'amendment.json'), 'real_model_calls': 0}))


def verify(path):
    amendment = live.run.load(path)
    if live.run.load(path.with_name('seal.json'))['sha256'] != live.sha(path) or amendment['overlay_sha256'] != live.sha(Path(__file__)):
        raise ValueError('amendment/code seal mismatch')
    protocol = BASE_VERIFY(Path(amendment['protocol']['path']))
    if live.sha(Path(amendment['protocol']['path'])) != amendment['protocol']['sha256'] or protocol['attempts'] != amendment['schedule']:
        raise ValueError('original frozen schedule changed')
    return amendment, protocol


def transfer(args):
    amendment, protocol = verify(args.amendment.resolve())
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    admit(args.out)
    began = time.monotonic()
    workspace, state = args.out / 'workspace', args.out / 'private-state'
    workspace.mkdir()
    state.mkdir()
    config = state / 'config/opencode/opencode.json'
    config.parent.mkdir(parents=True)
    save(config, protocol['configurations']['native'])
    save(state / 'task-proxy-env.json', {})
    live.run.lifecycle.chown_owned(state)
    live.run.lifecycle.chown_owned(workspace)
    first = Path(amendment['failed_run']) / protocol['attempts'][0]['id']
    old = live.run.load(first / 'launch.json')['argv']
    name = 'cami-dec12-transfer-' + uuid.uuid4().hex
    argv = list(old)
    argv[argv.index('--name') + 1] = name
    argv[argv.index('--network') + 1] = 'none'
    argv = [item.replace(str(first / 'private-state'), str(state)).replace(str(first / 'workspace'), str(workspace)) for item in argv]
    readings, stop = [], threading.Event()
    def monitor():
        while not stop.wait(1):
            readings.append(resources(args.out))
            if guard(readings):
                save(args.out / 'STOPPED.json', {'reason': readings[-1]['guard_trigger'], 'resources': readings[-1]})
                live.run.call(['docker', 'rm', '--force', name])
                return
    thread = threading.Thread(target=monitor, daemon=True)
    result = {'real_model_calls': 0, 'model_prompts_submitted': 0, 'network': 'none',
              'credential_body_saved': False, 'credential_body_decoded': False, 'account_or_auth_settings_changed': False}
    try:
        launch = live.run.call(argv)
        save(args.out / 'launch.json', launch)
        if launch['returncode']:
            raise RuntimeError('private import-only container launch failed')
        thread.start()
        result['transfer'] = live.run.lifecycle.credential_pipe(name, state, live.run.lifecycle.shared_service_url(), binary=Path(protocol['opencode_binary']))
        result['passed'] = result['transfer']['status'] == 'passed' and not (args.out / 'STOPPED.json').exists()
    finally:
        stop.set()
        if thread.is_alive():
            thread.join(timeout=3)
        removed = live.run.call(['docker', 'rm', '--force', name])
        save(args.out / 'container-remove.json', removed)
        inspected = live.run.call(['docker', 'inspect', name, '--format', '{{.Id}}'])
        result['container_absent'] = inspected['returncode'] != 0
        if result['container_absent'] and state.exists():
            shutil.rmtree(state)
        result['private_state_removed'] = not state.exists()
        result['seconds'] = time.monotonic() - began
        save(args.out / 'resources.json', readings)
        save(args.out / 'result.json', result)
    print(json.dumps(result))


def execute(args):
    amendment, _ = verify(args.amendment.resolve())
    if not args.run_model:
        raise ValueError('explicit paid restart authorization and --run-model required')
    live.resources, live.active_resource_stop, live.admit = resources, guard, admit
    live.run.save = save
    live.verify = lambda path: verify(args.amendment.resolve())[1]
    args.protocol = Path(amendment['protocol']['path'])
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    binding = {'amendment_sha256': live.sha(args.amendment), 'protocol_sha256': amendment['protocol']['sha256']}
    path = args.out / 'amendment-binding.json'
    if path.exists() and live.run.load(path) != binding:
        raise ValueError('recovery invocation amendment binding changed')
    if not path.exists():
        save(path, binding)
    live.execute(args)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    p = sub.add_parser('prepare')
    p.add_argument('--protocol', type=Path, required=True)
    p.add_argument('--failed-run', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    for mode in ('transfer', 'run'):
        p = sub.add_parser(mode)
        p.add_argument('--amendment', type=Path, required=True)
        p.add_argument('--out', type=Path, required=True)
        p.add_argument('--run-model', action='store_true')
        p.add_argument('--max-attempts', type=int, default=4)
    args = parser.parse_args()
    if args.operation == 'prepare':
        prepare(args)
    elif args.operation == 'transfer':
        transfer(args)
    else:
        execute(args)


if __name__ == '__main__':
    main()
