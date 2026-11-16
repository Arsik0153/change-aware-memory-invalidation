"""Task-cluster accounting; missing and failed attempts remain in denominators."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import statistics

ROOT = Path(__file__).resolve().parents[3]
RUN = ROOT / 'runs/selective-isolated'
REPORT = ROOT / 'reports/selective-context-20261115/isolated'
METRICS = ('seconds', 'tokens', 'token_work')


def load(path):
    return json.loads(path.read_text())


def summarize(phase):
    report = REPORT / phase
    assert hashlib.sha256((report/'protocol.json').read_bytes()).hexdigest() == load(report/'seal.json')['sha256']
    protocol = load(report/'protocol.json')
    arms = list(dict.fromkeys(a['arm'] for a in protocol['attempts']))
    tasks = {t['id']: t for t in protocol['tasks']}
    rows = []
    amendment_path = report/'controller-amendment.json'
    amendment = load(amendment_path) if amendment_path.exists() else None
    repaired = {f['id']:f for f in amendment['pre_admission_failures']} if amendment else {}
    for attempt in protocol['attempts']:
        target = RUN / phase / 'attempts' / attempt['id']
        row = {**attempt, 'status':'not_started', 'quality':None,'operational':False,
               'usage_complete':False, **dict.fromkeys(METRICS)}
        if (target/'result.json').exists():
            row.update(load(target/'result.json'))
        if (target/'timing.json').exists():
            row['seconds'] = load(target/'timing.json')['seconds']
        elif target.exists():
            row['status'] = 'running'
        if attempt['id'] in repaired:
            failed = RUN/repaired[attempt['id']]['archive']
            row['pre_admission_failure'] = load(failed/'result.json')
            row['observed_model_quality'] = row['quality']
            row['observed_model_operational'] = row['operational']
            row['quality'] = False
            row['operational'] = False
            if row['seconds'] is not None:
                # The failed admission, investigation and retry are one user
                # latency span. No controller-repair downtime is subtracted.
                gap = (load(target/'start.json')['time_ns']-load(failed/'start.json')['time_ns'])/1e9
                assert gap >= 0
                row['controller_repair_gap_seconds'] = gap
                row['seconds'] += gap
        rows.append(row)
    complete = all(r['seconds'] is not None for r in rows)
    interrupted = (report/'interrupted.json').exists()
    by_task = []
    for task_id, task in tasks.items():
        entry = {'id':task_id,'repository':task['repository'],'arms':{}}
        for arm in arms:
            group = [r for r in rows if r['task_id']==task_id and r['arm']==arm]
            entry['arms'][arm] = {'scheduled':len(group),'quality_pass':sum(r['quality'] is True for r in group),
                                 'operational':sum(r['operational'] for r in group)}
            for metric in METRICS:
                values = [r[metric] for r in group]
                entry['arms'][arm][metric] = statistics.mean(values) if all(v is not None for v in values) else None
        entry['ratios'] = {arm:{metric:(entry['arms'][arm][metric]/entry['arms']['plain'][metric]
            if entry['arms'][arm][metric] is not None and entry['arms']['plain'][metric] else None)
            for metric in METRICS} for arm in arms if arm!='plain'}
        by_task.append(entry)
    totals = {}
    quality = {}
    for arm in arms:
        group = [r for r in rows if r['arm']==arm]
        totals[arm] = {'scheduled':len(group),'attempted':sum(r['seconds'] is not None for r in group),
                      'operational':sum(r['operational'] for r in group),
                      'quality_pass':sum(r['quality'] is True for r in group),
                      'canonical_model_quality_pass':sum(r.get('observed_model_quality',r['quality']) is True for r in group),
                      'quality_unknown':sum(r['quality'] is None for r in group),
                      'usage_complete':sum(r['usage_complete'] for r in group),
                      'known_token_subtotal':sum(r.get('known_tokens') or 0 for r in group),
                      'context_hook_ms':sum(r.get('context_hook_ms',0) for r in group),
                      'removed_intervals':sum(r.get('removed_intervals',0) for r in group)}
        for metric in METRICS:
            values = [r[metric] for r in group]
            totals[arm][metric] = sum(values) if all(v is not None for v in values) else None
        quality[arm] = {repo:sum(r['quality'] is True for r in group if tasks[r['task_id']]['repository']==repo)
                        for repo in sorted({t['repository'] for t in tasks.values()})}
    aggregate = {}
    for arm in arms:
        if arm == 'plain':
            continue
        aggregate[arm] = {}
        for metric in METRICS:
            ratios = [t['ratios'][arm][metric] for t in by_task]
            estimate = None
            if all(v is not None for v in ratios):
                generator = random.Random(20261115)
                bootstrap = sorted(statistics.median(generator.choices(ratios,k=len(ratios))) for _ in range(10000))
                estimate = {'median_task_ratio':statistics.median(ratios),
                            'task_cluster_bootstrap_95':[bootstrap[249],bootstrap[9749]],
                            'sum_ratio':totals[arm][metric]/totals['plain'][metric]}
            aggregate[arm][metric] = estimate
    eligible = [a for a in arms if a!='plain' and complete
                and totals[a]['operational']==totals[a]['scheduled']
                and totals['plain']['operational']==totals['plain']['scheduled']
                and totals[a]['usage_complete']==totals[a]['scheduled']
                and totals['plain']['usage_complete']==totals['plain']['scheduled']
                and all(quality[a][repo]>=quality['plain'][repo] for repo in quality['plain'])]
    quality_differences = {}
    for arm in arms:
        if arm == 'plain':
            continue
        differences = [(t['arms'][arm]['quality_pass']-t['arms']['plain']['quality_pass'])/5 for t in by_task]
        observed = all(r['quality'] is not None for r in rows if r['arm'] in ('plain', arm))
        interval = None
        if observed:
            generator = random.Random(20261115)
            samples = sorted(statistics.mean(generator.choices(differences,k=len(differences))) for _ in range(10000))
            interval = [samples[249],samples[9749]]
        quality_differences[arm] = {
            'observed_pass_rate_difference':statistics.mean(differences) if observed else None,
            'task_cluster_bootstrap_95':interval,
            'tasks_with_fewer_passes':[t['id'] for t in by_task if t['arms'][arm]['quality_pass']<t['arms']['plain']['quality_pass']],
            'scope':'Descriptive uncertainty only. Primary gate remains the sealed observed overall/per-repository non-regression rule; no population non-inferiority proof.'}
    target = False
    if phase == 'final' and complete:
        candidate = protocol['candidate']
        target = candidate in eligible and all(aggregate[candidate][m] is not None
                    and aggregate[candidate][m]['median_task_ratio']<=.5
                    and aggregate[candidate][m]['task_cluster_bootstrap_95'][1]<=.5 for m in ('seconds','tokens'))
    result = {'status':'interrupted' if interrupted else 'completed' if complete else 'running','phase':phase,
              'scheduled':len(rows),'attempted':sum(r['seconds'] is not None for r in rows),
              'rows':rows,'tasks':by_task,'totals':totals,'quality_by_repository':quality,
              'aggregate':aggregate,'eligible_candidates':eligible,
              'quality_differences':quality_differences,
              'controller_amendment_sha256':hashlib.sha256(amendment_path.read_bytes()).hexdigest() if amendment else None,
              'pre_admission_failures_retained':len(repaired),
              'target_50_achieved':bool(target) if complete and phase=='final' else None,
              'limits':protocol['limits']}
    (report/'results.json').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
    if phase.startswith('development') and complete and not interrupted and not (report/'decision.json').exists():
        preference = {'incremental':0,'working-set':1,'initial':2}
        candidate = min(eligible,key=lambda a:((totals[a]['seconds']/totals['plain']['seconds']*
                                              totals[a]['tokens']/totals['plain']['tokens'])**.5,preference[a])) if eligible else 'incremental'
        with (report/'decision.json').open('x') as stream:
            json.dump({'complete':True,'candidate':candidate,'eligible':eligible,
                       'rule':protocol['development_selection'],
                       'results_sha256':hashlib.sha256((report/'results.json').read_bytes()).hexdigest()},stream,indent=2)
    print(json.dumps({k:result[k] for k in ('status','scheduled','attempted','totals','eligible_candidates','target_50_achieved')}))
    return result


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase',choices=['development','development-v2','final'],required=True)
    summarize(parser.parse_args().phase)
