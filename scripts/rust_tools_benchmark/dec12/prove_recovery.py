"""Deterministic resource guard and first-cause regression proof; no containers/models."""
import argparse
import copy
import json
from pathlib import Path
import tempfile

import recovery


def rows(*, swap_in=0, swap_out=0, memory=1400, psi=0):
    return [{'telemetry_complete': True, 'MemAvailable': memory * 1024**2, 'free_disk_bytes': 10 * 1024**3,
             'evidence_bytes': 100, 'monotonic_ns': index * 1_000_000_000,
             'swap_in_bytes': index * swap_in * 1024**2, 'swap_out_bytes': index * swap_out * 1024**2,
             'memory_psi_full_avg10_percent': psi} for index in range(6)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    cases = {'swap_in_warmup_healthy': (rows(swap_in=100), False),
             'swap_out_without_pressure': (rows(swap_out=20), False),
             'swap_out_low_available': (rows(swap_out=20, memory=700), True),
             'swap_out_PSI_pressure': (rows(swap_out=20, psi=5), True),
             'hard_512MiB_floor': (rows(memory=511), True),
             'missing_telemetry': ([{'telemetry_complete': False}], True)}
    results = {}
    for name, (readings, expected) in cases.items():
        actual = recovery.guard(copy.deepcopy(readings))
        assert actual is expected, name
        results[name] = True
    with tempfile.TemporaryDirectory(prefix='dec12-first-cause-') as temporary:
        path = Path(temporary) / 'STOPPED.json'
        recovery.save(path, {'reason': 'first resource cause'})
        recovery.save(path, {'reason': 'secondary wrapper exception'})
        assert json.loads(path.read_text())['reason'] == 'first resource cause'
        assert len(list(Path(temporary).glob('STOPPED-followup-*.json'))) == 1
    results['first_cause_preserved_followup_separate'] = True
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({'passed': True, 'checks': results, 'real_model_calls': 0,
                                 'overlay_sha256': recovery.live.sha(Path(recovery.__file__))}, indent=2) + '\n')
    print(args.out)


if __name__ == '__main__':
    main()
