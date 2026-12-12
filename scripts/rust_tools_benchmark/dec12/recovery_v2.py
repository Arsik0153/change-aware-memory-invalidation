"""Narrow v2 overlay: immediate telemetry checks and atomic first-stop publication."""
import argparse
import datetime
import json
import os
from pathlib import Path
import shutil
import threading
import uuid

import recovery as base

ORIGINAL_GUARD = base.guard
ORIGINAL_VERIFY = base.verify
STOP_LOCK = threading.Lock()


def guard(readings):
    # Fail immediately on bad adjacent observations, including samples2..5.
    for before, after in zip(readings, readings[1:]):
        invalid = not before.get('telemetry_complete') or not after.get('telemetry_complete')
        if not invalid:
            invalid = (after['monotonic_ns'] <= before['monotonic_ns'] or
                       after['swap_out_bytes'] < before['swap_out_bytes'] or
                       after['swap_in_bytes'] < before['swap_in_bytes'])
        if invalid:
            readings[-1]['guard_trigger'] = 'missing or nonmonotonic resource telemetry'
            return True
    return ORIGINAL_GUARD(readings)


def save(path, value):
    if path.name != 'STOPPED.json':
        return base.BASE_SAVE(path, value)
    if isinstance(value, dict) and isinstance(value.get('resources'), dict):
        value = {**value, 'first_cause': value['resources'].get('guard_trigger', value.get('reason'))}
    with STOP_LOCK:
        temporary = path.with_name('.STOPPED-' + uuid.uuid4().hex + '.tmp')
        base.BASE_SAVE(temporary, value)
        try:
            # Atomic exclusive link also protects against another publisher process.
            try:
                os.link(temporary, path)
            except FileExistsError:
                base.BASE_SAVE(path.with_name('STOPPED-followup-' + uuid.uuid4().hex + '.json'), value)
        finally:
            temporary.unlink(missing_ok=True)


def prepare(args):
    previous, protocol = ORIGINAL_VERIFY(args.previous_amendment.resolve())
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    proof = base.live.run.load(args.transfer_proof)
    if not proof.get('passed') or proof.get('model_prompts_submitted') != 0 or proof['transfer']['export_returncode'] != 0 or proof['transfer']['import_returncode'] != 0:
        raise ValueError('successful zero-prompt secure transfer proof required')
    amendment = {**previous, 'schema': 'cami-dec12-resource-recovery/2',
        'created_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'previous_amendment': {'path': str(args.previous_amendment.resolve()), 'sha256': base.live.sha(args.previous_amendment)},
        'previous_overlay_sha256': previous['overlay_sha256'], 'overlay_sha256': base.live.sha(Path(__file__)),
        'transfer_proof': {'path': str(args.transfer_proof.resolve()), 'sha256': base.live.sha(args.transfer_proof)},
        'corrections': ['Check adjacent telemetry monotonicity from the second sample',
                        'Publish first STOPPED atomically under a lock; retain later causes separately'],
        'guard_policy_changed_from_v1': False, 'transfer_mechanism_changed': False,
        'schedule': protocol['attempts'], 'paid_restart_authorized': False}
    shutil.copyfile(Path(__file__), args.out / 'overlay.py')
    save(args.out / 'amendment.json', amendment)
    save(args.out / 'seal.json', {'sha256': base.live.sha(args.out / 'amendment.json')})
    print(json.dumps({'amendment': str(args.out / 'amendment.json'), 'sha256': base.live.sha(args.out / 'amendment.json'), 'real_model_calls': 0}))


def verify(path):
    amendment = base.live.run.load(path)
    if base.live.run.load(path.with_name('seal.json'))['sha256'] != base.live.sha(path) or amendment['overlay_sha256'] != base.live.sha(Path(__file__)):
        raise ValueError('v2 amendment/code seal mismatch')
    previous = Path(amendment['previous_amendment']['path'])
    if base.live.sha(previous) != amendment['previous_amendment']['sha256']:
        raise ValueError('v1 amendment changed')
    original, protocol = ORIGINAL_VERIFY(previous)
    if (amendment['previous_overlay_sha256'] != original['overlay_sha256'] or amendment['protocol'] != original['protocol']
            or amendment['guard'] != original['guard'] or amendment['schedule'] != protocol['attempts']):
        raise ValueError('v2 exceeds narrow resource/receipt correction scope')
    proof = Path(amendment['transfer_proof']['path'])
    if base.live.sha(proof) != amendment['transfer_proof']['sha256']:
        raise ValueError('secure transfer readiness changed')
    return amendment, protocol


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    p = sub.add_parser('prepare')
    p.add_argument('--previous-amendment', type=Path, required=True)
    p.add_argument('--transfer-proof', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p = sub.add_parser('run')
    p.add_argument('--amendment', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--run-model', action='store_true')
    p.add_argument('--max-attempts', type=int, default=4)
    args = parser.parse_args()
    if args.operation == 'prepare':
        prepare(args)
    else:
        verify(args.amendment.resolve())
        base.guard, base.save, base.verify = guard, save, verify
        base.execute(args)


if __name__ == '__main__':
    main()
