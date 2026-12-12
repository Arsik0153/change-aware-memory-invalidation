"""Explicit amendment: only originally unrun attempts, with unchanged task protocols."""
import datetime
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
OLD=ROOT/'runs/rust-tools-diverse-hour-20261211'
BASE=ROOT/'runs/rust-tools-diverse-hour-20261211-continuation'
RECHECK=ROOT/'reports/rust-tools-diverse-hour-20261211/parent-readmission/receipt.json'
spec=importlib.util.spec_from_file_location('original_study',ROOT/'experiments/rust-tools-diverse-hour-20261211/study.py')
study=importlib.util.module_from_spec(spec);spec.loader.exec_module(study)
run=study.run

def freeze():
    p=study.check()
    recheck=run.load(RECHECK)
    assert recheck['mismatches']==[{'task':'boltons-slug-limit','frozen':18,'actual':20}]
    completed=[];unrun=[]
    for a in p['attempts']:
        folder=OLD/a['id']
        if folder.exists():
            result=run.load(folder/'attempt/result.json')
            assert all(result.get(k) for k in ('operational','usage_complete','container_cleanup_proven','state_removed'))
            completed.append({**a,'result_path':str(folder/'attempt/result.json'),'result_sha256':run.sha(folder/'attempt/result.json'),'observed_tokens':result['observed_tokens']})
        else:unrun.append(a)
    assert len(completed)==12 and len(unrun)==8
    assert run.load(OLD/'STOPPED.json')
    assert all(a['task_id']!='boltons-slug-limit' for a in unrun)
    BASE.mkdir(exist_ok=False)
    amendment={'schema':'cami-transparent-continuation/1','created_at':study.now(),
      'original_protocol':{'path':str(OLD/'sealed/protocol.json'),'sha256':run.sha(OLD/'sealed/protocol.json')},
      'reason':'Only stale admission count (18 vs20) for already completed boltons-slug-limit. Original evaluator bytes, checks, prompts, product and all runtime conditions remain unchanged. Preserve original false wrapper labels; report semantic pass separately. This is post-start amendment, not pristine preregistered confirmation.',
      'independent_readmission':{'path':str(RECHECK),'sha256':run.sha(RECHECK)},
      'original_completed':completed,'attempts':unrun,'no_paid_reruns':True,
      'task_bindings':[b for b in p['bindings'] if b['task_id'] in {a['task_id'] for a in unrun}],
      'code_pin':{'path':str(Path(__file__).resolve()),'sha256':run.sha(Path(__file__))},
      'conditions':'Original task protocols unchanged; balanced paired waves continue in original order, maximum2 workers with3s stagger,768MiB/5GiB guards,300s/600k per attempt, no starts after12:40UTC, total12M normalized tokens including original12 attempts. Original quality failures retained. No replacement or selective repeats.',
      'analysis':'All original20 attempts, every cost. Report original wrapper quality AND adjusted semantic quality with explicit one-task correction supported by frozen grader output and independent base/reference readmission. No stable superiority claim.'}
    run.save(BASE/'amendment.json',amendment);run.save(BASE/'seal.json',{'sha256':run.sha(BASE/'amendment.json')})
    print('AMENDMENT',run.sha(BASE/'amendment.json'),flush=True)

def check():
    study.check()
    p=run.load(BASE/'amendment.json')
    assert run.sha(BASE/'amendment.json')==run.load(BASE/'seal.json')['sha256']
    for field in ('original_protocol','independent_readmission','code_pin'):
        assert run.sha(p[field]['path'])==p[field]['sha256']
    for c in p['original_completed']:assert run.sha(c['result_path'])==c['result_sha256']
    for b in p['task_bindings']:assert run.sha(b['path'])==b['sha256'];run.verify(Path(b['path']))
    return p

def execute():
    p=check();assert not (BASE/'execution-start.json').exists()
    run.save(BASE/'execution-start.json',{'created_at':study.now(),'amendment_sha256':run.sha(BASE/'amendment.json')})
    waiting=list(p['attempts']);active=[];rows=[];stopped=None;last_start=0
    prior_tokens=sum(c['observed_tokens'] for c in p['original_completed'])
    last_admission=datetime.datetime(2026,12,11,12,40,tzinfo=datetime.timezone.utc).timestamp()
    with (BASE/'resources.jsonl').open('x') as monitor:
        while waiting or active:
            resources=run.resource_snapshot()
            monitor.write(json.dumps({'time_ns':time.time_ns(),'resources':resources,'active':[a['attempt']['id'] for a in active]})+'\n');monitor.flush()
            breach=resources['MemAvailable']<805306368 or resources['free_disk_bytes']<5368709120
            if breach:stopped=stopped or 'resource guard';waiting=[]
            for a in list(active):
                if a['process'].poll() is None:continue
                a['log'].close();active.remove(a)
                path=a['folder']/'attempt/result.json';result=run.load(path) if path.exists() else {}
                row={**a['attempt'],'controller_returncode':a['process'].returncode,'started_ns':a['started_ns'],'finished_ns':time.time_ns(),'control_seconds':time.monotonic()-a['start'],'operational':result.get('operational',False),'quality':result.get('quality',False),'usage_complete':result.get('usage_complete',False),'observed_tokens':result.get('observed_tokens'),'resource_breach':breach}
                rows.append(row);print(json.dumps(row),flush=True)
                if a['process'].returncode or not all(result.get(k) for k in ('operational','usage_complete','container_cleanup_proven','state_removed')):stopped=stopped or 'operational/usage/cleanup failure';waiting=[]
            if stopped:
                for a in active:study.stop_owned(a['folder'])
            elif waiting and len(active)<2 and time.monotonic()-last_start>=3 and (not active or waiting[0]['wave']==active[0]['attempt']['wave']):
                if time.time()>last_admission:stopped='deadline reserve';waiting=[]
                elif prior_tokens+sum(r['observed_tokens'] or 0 for r in rows)+(len(active)+1)*600000>12000000:stopped='total token bound';waiting=[]
                elif not active or resources['MemAvailable']>=1100*1024**2:
                    check();attempt=waiting.pop(0);assert not (OLD/attempt['id']).exists()
                    b=next(b for b in p['task_bindings'] if b['task_id']==attempt['task_id'])
                    folder=BASE/attempt['id'];assert not folder.exists();log=(BASE/(attempt['id']+'.log')).open('x')
                    cmd=[sys.executable,str(ROOT/'scripts/rust_tools_benchmark/run.py'),'episode','--protocol',b['path'],'--manifest',str(Path(b['path']).with_name('episode.json')),'--out',str(folder),'--arm',attempt['arm'],'--run-model']
                    start=time.monotonic();started_ns=time.time_ns();process=subprocess.Popen(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
                    active.append(dict(attempt=attempt,folder=folder,log=log,process=process,start=start,started_ns=started_ns));last_start=start
                    print('START',attempt['id'],flush=True)
            run.save(BASE/'progress.json',{'completed':rows,'active':[a['attempt'] for a in active],'unrun':[a for a in p['attempts'] if a['id'] not in {r['id'] for r in rows} and a['id'] not in {r['attempt']['id'] for r in active}],'stopped':stopped})
            if waiting or active:time.sleep(2)
    if stopped:run.save(BASE/'STOPPED.json',{'reason':stopped,'created_at':study.now()})
    print('CONTINUATION TERMINAL',len(rows),flush=True)

if __name__=='__main__':
    {'freeze':freeze,'run':execute,'check':check}[sys.argv[1]]()
