"""Audit the fixed independent volume, retaining failures and task-level uncertainty."""
import hashlib
import json
from pathlib import Path
import random
import sqlite3
import statistics

ROOT=Path(__file__).resolve().parents[2]
RUN=ROOT/'runs/selective-final'
REPORT=ROOT/'reports/selective-context-20261115/final'


def load(path):
    return json.loads(path.read_text())


def main():
    raw=(REPORT/'protocol.json').read_bytes()
    assert hashlib.sha256(raw).hexdigest()==load(REPORT/'protocol-seal.json')['sha256']
    protocol=json.loads(raw)
    tasks={t['id']:t for t in protocol['tasks']}
    rows=[]
    for item in protocol['attempts']:
        target=RUN/'attempts'/item['id']
        row={**item,'status':'not_started','seconds':None,'tokens':None,'token_work':None,'quality':None,'operational':False,'usage_complete':False}
        if (target/'timing.json').exists():
            row.update(status='attempted',seconds=load(target/'timing.json')['seconds'],returncode=load(target/'result.json')['returncode'])
        journals=list(target.glob('journals/*/events.sqlite'))
        if len(journals)==1:
            db=sqlite3.connect(f'file:{journals[0]}?mode=ro',uri=True)
            try:
                events=[(k,json.loads(d)) for k,d in db.execute('select kind,data from events order by seq')]
            finally:
                db.close()
            prepared=next((d for k,d in events if k=='prepared'),None)
            if prepared is None:
                rows.append(row)
                continue
            assert prepared['task']==tasks[item['task_id']]['task']
            assert not prepared['request_coverage']
            config=json.loads(prepared['context'])
            assert config['model']==protocol['model']
            assert hashlib.sha256((Path(tasks[item['task_id']]['folder'])/'task.json').read_bytes()).hexdigest()==tasks[item['task_id']]['metadata_sha256']
            api=load(journals[0].parent/'api-session.json') if (journals[0].parent/'api-session.json').exists() else None
            if api:
                assert api['model']=={'providerID':'openai','id':'gpt-6.1-sol','variant':'high'}
                assert api['workspace']==prepared['workspace']
            terminal=next((d for k,d in reversed(events) if k=='terminal'),None)
            if terminal:
                telemetry=terminal['telemetry']
                usage=telemetry['total']
                row.update(status='terminal',quality=terminal['quality'],execution=terminal['execution'],
                           usage=usage,usage_complete=telemetry['complete'],
                           known_subtotal=telemetry['known_subtotal'],requests=telemetry['requests'],
                           operational=terminal['execution']=='success' and row.get('returncode')==0 and api is not None,
                           tokens=sum(usage.values()) if telemetry['complete'] and usage else None,
                           token_work=sum(usage[k] for k in ['input','output','reasoning','cache_write']) if telemetry['complete'] and usage else None)
                assert not terminal['cache_recorded'] and not terminal.get('replayed',False)
            row['journal']=str(journals[0].parent)
        rows.append(row)
    by_task=[]
    for task_id,task in tasks.items():
        value={'id':task_id,'repository':task['repository'],'arms':{}}
        for arm in ['plain','selective']:
            group=[r for r in rows if r['task_id']==task_id and r['arm']==arm]
            value['arms'][arm]={'quality_pass':sum(r['quality']=='pass' for r in group),'operational':sum(r['operational'] for r in group)}
            for metric in ['seconds','tokens','token_work']:
                numbers=[r[metric] for r in group]
                value['arms'][arm][metric]=statistics.mean(numbers) if all(x is not None for x in numbers) else None
        value['ratios']={m:value['arms']['selective'][m]/value['arms']['plain'][m]
                         if all(value['arms'][a][m] is not None and value['arms'][a][m]>0 for a in ['plain','selective']) else None for m in ['seconds','tokens','token_work']}
        by_task.append(value)
    aggregate={}
    randomizer=random.Random(20261115)
    for metric in ['seconds','tokens','token_work']:
        ratios=[t['ratios'][metric] for t in by_task]
        if all(x is not None for x in ratios):
            boots=sorted(statistics.median(randomizer.choices(ratios,k=len(ratios))) for _ in range(10000))
            aggregate[metric]={'median_task_ratio':statistics.median(ratios),'task_cluster_bootstrap_95':[boots[249],boots[9749]]}
        else:
            aggregate[metric]=None
    quality={repo:{arm:sum(r['quality']=='pass' for r in rows if tasks[r['task_id']]['repository']==repo and r['arm']==arm) for arm in ['plain','selective']} for repo in sorted({t['repository'] for t in tasks.values()})}
    all_done=all(r['status']=='terminal' for r in rows)
    all_attempted=all(r['seconds'] is not None for r in rows)
    no_regression=all(q['selective']>=q['plain'] for q in quality.values())
    complete=all(r['usage_complete'] and r['operational'] for r in rows)
    target=all_done and complete and no_regression and all(aggregate[m] and aggregate[m]['median_task_ratio']<=.5 and aggregate[m]['task_cluster_bootstrap_95'][1]<=.5 for m in ['seconds','tokens'])
    totals={a:{m:sum(r[m] for r in rows if r['arm']==a) if all(r[m] is not None for r in rows if r['arm']==a) else None for m in ['seconds','tokens','token_work']} for a in ['plain','selective']}
    result={'status':'completed' if all_attempted else 'running','totals':totals,'scheduled':len(rows),'terminal':sum(r['status']=='terminal' for r in rows),'rows':rows,'tasks':by_task,'aggregate':aggregate,'quality_by_repository':quality,'all_operational_and_usage_complete':complete,'no_quality_regression':no_regression,'target_50_achieved':bool(target) if all_attempted else None,'limits':protocol['limitations']}
    (REPORT/'results.json').write_text(json.dumps(result,indent=2))
    print(json.dumps({k:v for k,v in result.items() if k not in {'rows','tasks','limits'}},indent=2))


if __name__=='__main__':
    main()
