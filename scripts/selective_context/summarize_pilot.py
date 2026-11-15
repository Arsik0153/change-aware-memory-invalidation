"""Audit the frozen development pilot without dropping failed or incomplete attempts."""
import hashlib
import json
from pathlib import Path
import sqlite3
import statistics

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / 'reports/selective-context-20261115'
RUN = ROOT / 'runs/selective-context-pilot'


def main():
    raw = (REPORT / 'pilot-protocol.json').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == json.loads((REPORT / 'pilot-seal.json').read_text())['sha256']
    protocol = json.loads(raw)
    rows = []
    for rep in range(1, 6):
        for arm in ['plain', 'selective']:
            target = RUN / f'{rep}-{arm}'
            row = {'rep': rep, 'arm': arm, 'status': 'missing', 'tokens': None, 'seconds': None}
            if (target / 'timing.json').exists():
                row.update(status='attempted', seconds=json.loads((target / 'timing.json').read_text())['seconds'])
            journals = list(target.glob('journals/*/events.sqlite'))
            if len(journals) == 1:
                db = sqlite3.connect(f'file:{journals[0]}?mode=ro', uri=True)
                try:
                    events = [(k, json.loads(d)) for k, d in db.execute('select kind,data from events order by seq')]
                finally:
                    db.close()
                config = next(d for k, d in events if k == 'prepared')
                assert config['task'] == protocol['task'] and not config['request_coverage']
                assert (journals[0].parent / 'before/src/percent.py').read_text() == protocol['source']
                assert json.loads((journals[0].parent / 'api-session.json').read_text())['model'] == {'providerID': 'openai', 'id': 'gpt-6.1-sol', 'variant': 'high'}
                terminal = next((d for k, d in reversed(events) if k == 'terminal'), None)
                if terminal:
                    usage = terminal['telemetry']['total']
                    complete = terminal['telemetry']['complete']
                    row.update(status='terminal', quality=terminal['quality'], execution=terminal['execution'],
                               usage=usage, usage_complete=complete,
                               tokens=sum(usage.values()) if complete and usage else None,
                               token_work=sum(usage[k] for k in ['input', 'output', 'reasoning', 'cache_write']) if complete and usage else None,
                               requests=terminal['telemetry']['requests'], replayed=terminal.get('replayed', False))
                    assert not terminal['cache_recorded']
            rows.append(row)
    summary = {}
    for arm in ['plain', 'selective']:
        group = [r for r in rows if r['arm'] == arm]
        summary[arm] = {'attempts': len(group), 'quality_pass': sum(r.get('quality') == 'pass' for r in group)}
        for key in ['seconds', 'tokens', 'token_work']:
            vals = [r[key] for r in group if r.get(key) is not None]
            summary[arm][key] = {'sum': sum(vals), 'median': statistics.median(vals), 'range': [min(vals), max(vals)]} if len(vals) == 5 else None
    ratios = {key: summary['selective'][key]['sum'] / summary['plain'][key]['sum']
              if all(summary[a][key] for a in summary) else None for key in ['seconds', 'tokens', 'token_work']}
    gate = all(r['status'] == 'terminal' and r.get('quality') == 'pass' and r.get('execution') == 'success' and r.get('usage_complete') for r in rows)
    result = {'rows': rows, 'summary': summary, 'ratios': ratios,
              'target_50_observed': gate and all(ratios[k] is not None and ratios[k] <= .5 for k in ['seconds', 'tokens']),
              'gate': gate, 'interpretation': 'One development task, five alternating fresh pairs; no independent-task inference or heldout claim.'}
    (REPORT / 'pilot-results.json').write_text(json.dumps(result, indent=2))
    # Standalone chart for review, no external dependencies or server.
    bars = []
    for i, key in enumerate(['seconds', 'tokens']):
        ratio = ratios[key]
        if ratio is not None:
            bars.append(f'<h2>{key}: plain = 1</h2><div class="bar" style="width:200px">plain 1.000</div><div class="bar other" style="width:{200*ratio:.1f}px">selective {ratio:.3f}</div><p>Target: ≤0.500. One development task.</p>')
    (REPORT / 'pilot-chart.html').write_text('<!doctype html><meta charset="utf-8"><title>CAMI source-context development pilot</title><style>body{font:18px system-ui;padding:32px;max-width:900px;background:#f5f7fb;color:#152032}.bar{padding:12px;background:#345b91;color:white;margin:10px 0;white-space:nowrap}.other{background:#7661b3}</style><h1>Five paired runs, one task</h1>' + ''.join(bars))
    print(json.dumps({'summary': summary, 'ratios': ratios, 'target_50_observed': result['target_50_observed']}, indent=2))


if __name__ == '__main__':
    main()
