"""Retrieval mechanism checks; these are not agent speed or total-token measurements."""
import cProfile
import io
import json
import os
from pathlib import Path
import pstats
import subprocess
import sys
import tarfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from integrations.opencode import selective_context as context, task_context  # noqa: E402


def main():
    run = ROOT / 'runs/selective-local-ablation'
    run.mkdir(parents=True, exist_ok=False)
    work = run / 'work'
    work.mkdir()
    archive = subprocess.run(['git', '-C', str(ROOT / 'data/corpora/click'), 'archive', 'HEAD'], check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as stream:
        stream.extractall(work, filter='data')
    subprocess.run(['git', 'init', '-q', str(work)], check=True)
    task = 'Fix src/click/core.py Option.get_help_record default_map defaults for boolean flags'
    os.environ['XDG_STATE_HOME'] = str(run / 'index')
    rows = []
    # One separate profile, excluded from measured rows.
    profiler = cProfile.Profile()
    profiler.runcall(context.retrieve, work, task, run / 'profile-state', epoch='profile')
    output = io.StringIO()
    pstats.Stats(profiler, stream=output).sort_stats('cumulative').print_stats(25)
    (ROOT / 'reports/selective-context-20261115/local-profile.txt').write_text(output.getvalue())
    for rep in range(5):
        for arm in (['v2', 'selective'] if rep % 2 == 0 else ['selective', 'v2']):
            start = time.monotonic()
            if arm == 'v2':
                packet = task_context.build(work, task)
                audit = None
            else:
                packet, audit = context.retrieve(work, task, run / 'state', epoch=f'rep-{rep}')
            rows.append({'rep': rep, 'arm': arm, 'seconds': time.monotonic()-start,
                         'packet_tokens': context.count(packet), 'packet_bytes': len(packet.encode()),
                         'mode': audit['mode'] if audit else None})
        packet, audit = context.retrieve(work, task, run / 'state', epoch=f'rep-{rep}')
        context.acknowledge(run / 'state', work, f'rep-{rep}', audit['packet_id'])
        retained, _ = context.retrieve(work, task, run / 'state', epoch=f'rep-{rep}')
        rows.append({'rep': rep, 'arm': 'acknowledged', 'packet_tokens': context.count(retained),
                     'packet_bytes': len(retained.encode()), 'retained_markers': retained.count('[unchanged;')})
    target = ROOT / 'reports/selective-context-20261115/local-ablation.json'
    target.write_text(json.dumps({'rows': rows, 'claim': 'payload sizes and acknowledged fragment behavior only',
                                  'limits': ['Different source selection; no equivalence or end-to-end speed claim.',
                                             'One existing development repository, five alternating retrievals; not independent tasks.',
                                             'Profile excluded; shared host with live pilot.']}, indent=2))


if __name__ == '__main__':
    main()
