"""Immediate reset detection and concurrent first-cause proof; no models/containers."""
import argparse
import copy
import json
from pathlib import Path
import tempfile
import threading

import prove_recovery
import recovery_v2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    results = {}
    for size in range(2, 6):
        for field in ('monotonic_ns', 'swap_in_bytes', 'swap_out_bytes'):
            readings = prove_recovery.rows(swap_in=10, swap_out=10)[:size]
            readings[-1][field] = -1
            assert recovery_v2.guard(readings)
            results[f'immediate_reset_{field}_{size}samples'] = True
    assert not recovery_v2.guard(prove_recovery.rows(swap_in=100))
    assert recovery_v2.guard(prove_recovery.rows(swap_out=20, memory=700))
    assert recovery_v2.guard(prove_recovery.rows(swap_out=20, psi=5))
    results['guard_policy_preserved'] = True
    with tempfile.TemporaryDirectory(prefix='dec12-concurrent-cause-') as temporary:
        folder = Path(temporary)
        path = folder / 'STOPPED.json'
        barrier = threading.Barrier(12)
        errors = []
        def publish(index):
            try:
                barrier.wait(timeout=5)
                recovery_v2.save(path, {'reason': f'cause{index}'})
            except Exception as error:
                errors.append(type(error).__name__)
        threads = [threading.Thread(target=publish, args=(index,)) for index in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        assert not errors and all(not thread.is_alive() for thread in threads)
        records = [json.loads(p.read_text()) for p in folder.glob('STOPPED*.json')]
        assert len(records) == 12 and len({row['reason'] for row in records}) == 12
        first = path.read_bytes()
        recovery_v2.save(path, {'reason': 'later_wrapper_exception'})
        assert path.read_bytes() == first and not list(folder.glob('*.tmp'))
    results['concurrent_first_stop_published_once_followups_retained'] = True
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({'passed': True, 'checks': results, 'real_model_calls': 0,
        'overlay_sha256': recovery_v2.base.live.sha(Path(recovery_v2.__file__))}, indent=2) + '\n')
    print(args.out)


if __name__ == '__main__':
    main()
