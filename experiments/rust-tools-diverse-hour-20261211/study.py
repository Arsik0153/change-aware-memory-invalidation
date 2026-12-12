"""Prospective 10-task diagnostic, at most two isolated subprocess workers."""
import argparse, copy, datetime, json, os, random, shutil, subprocess, sys, time
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
BASE=ROOT/'runs/rust-tools-diverse-hour-20261211'
sys.path.insert(0,str(ROOT/'scripts/rust_tools_benchmark'))
import run, real_cases

def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def descriptors():
    return sum([run.load(HERE/name/'tasks.json') for name in ('author-a','author-b')],[])
def product_check():
    product=run.load(HERE/'product-seal.json')
    for path,digest in {**product['sources'],**product['retention_runtime']['file_pins']}.items():
        assert run.sha(ROOT/path)==digest, path
    return product

def admit():
    product_check()
    image=subprocess.check_output(['docker','image','inspect','cami-diverse-hour:20261211','--format','{{.Id}}'],text=True).strip()
    run.save(HERE/'runtime-images.json',{'image':image,'base_image':'sha256:e84fabb04fc671ebc051ba72b18d67635e099482534390c64f11b1e6873af41d','pytest':'8.3.4','python':'3.12.3'})
    records=[]
    for task in descriptors():
        for label,workspace,expected in [('base',task['export']['fixture'],False),('reference',task['reference'],True)]:
            target=HERE/'admission'/task['id']/label
            target.mkdir(parents=True,exist_ok=False)
            argv=['docker','run','--rm','--pull=never','--network=none','--user=65534:65534','--cap-drop=ALL','--security-opt=no-new-privileges','--read-only','--memory=512m','--cpus=1','--pids-limit=128','--tmpfs','/tmp:rw,nosuid,nodev,size=128m','--workdir','/','--env','PYTHONDONTWRITEBYTECODE=1','--mount',f'type=bind,src={workspace},dst=/workspace,readonly','--mount',f'type=bind,src={task["grader"]},dst=/grader.py,readonly','--entrypoint','python',image,'-I','/grader.py',task['id'],'--workspace','/workspace']
            process=run.call(argv,timeout=120)
            run.save(target/'process.json',process)
            outcome=json.loads(process['stdout'])
            run.save(target/'outcome.json',outcome)
            counts=outcome['regression']['counts']
            assert outcome['quality']==expected,(task['id'],label,outcome)
            assert counts['passed']==counts['executed']==counts['collected']>0,(task['id'],label,counts)
            assert not any(counts[k] for k in ('failed','skipped','xfailed','xpassed','error')),(task['id'],label,counts)
            records.append({'id':task['id'],'label':label,'outcome':outcome})
            print(task['id'],label,outcome['quality'],counts,flush=True)
    run.save(HERE/'admission.json',records)

def freeze():
    product=product_check()
    BASE.mkdir(exist_ok=False)
    sealed=BASE/'sealed';sealed.mkdir()
    data=descriptors();assert len(data)==10 and len(set(t['repository'] for t in data))==5
    image=run.load(HERE/'runtime-images.json')['image']
    # Configuration inputs only: never load historical performance results.
    configs=copy.deepcopy(run.load(ROOT/'reports/rust-tools-retention-completion-20261210-v2/protocol.json')['configurations'])
    for config in configs.values():
        config['compaction']={'auto':True}
        config['agents']['research']['system']='Complete the user task using the available tools efficiently. Batch independent searches, reads or shell work when useful. Use only /workspace. Do not inspect runtime, credentials, other directories, network services or subagents. Keep final answers concise. Use python -m pytest; pytest is installed. Preserve existing behavior.'
    admissions=run.load(HERE/'admission.json')
    code_paths=[p for p in HERE.rglob('*.py') if not any(x in p.parts for x in ('fixture','fixtures','reference','references','clones','repos','.git')) and 'clone' not in p.parts]
    # Pin all authored grader/adapter files explicitly; fixture content separately inventoried.
    code_paths=[HERE/'study.py',HERE/'analyze.py',HERE/'common_grade.py',HERE/'Dockerfile',*{Path(t['grader']) for t in data},HERE/'admission.json',HERE/'author-a/tasks.json',HERE/'author-b/tasks.json',HERE/'author-a/prepare.py',HERE/'author-b/prepare.py',HERE/'author-a/preparation-failures.json',HERE/'author-b/preparation-failures.json',HERE/'preparation-failures.json']
    pins={str(p):run.sha(p) for p in code_paths}
    tasks=[];bindings=[]
    for t in data:
        e=t['export'];r=next(x['outcome'] for x in admissions if x['id']==t['id'] and x['label']=='reference')
        prompt=t['prompt']+'\n\nUse the installed python -m pytest for tests. This is a fresh independent task. Add focused regression tests; preserve existing behavior. External grading uses canonical upstream tests with your production package; candidate edits to tests do not alter external grading.'
        task=dict(id=t['id'],kind='repository',stratum='new-post-product-freeze',repository=t['repository'],base_commit=e['base_commit'],base_tree=e['base_tree'],fixture=e['fixture'],fixture_inventory=e['inventory'],symlinks=e['symlinks'],source_prefix=t['source_prefix'],subject_module=t['subject_module'],runtime_image=image,turns=[{'prompt':prompt}],require_source_unchanged=False,grader=t['grader'],asset_hashes=pins,expected_acceptance_checks=r['acceptance_checks_executed'],expected_regression_counts=r['regression']['counts'],expected_regression_nodeids=r['regression']['nodeids'],canonical_pytest_args=t['pytest_args'])
        tasks.append(task)
        folder=sealed/task['id'];folder.mkdir()
        plan=dict(schema='cami-real-episode/1',id=task['id'],timeout_seconds=300,observed_token_budget=600000,turns=[{'id':'turn-1','task_id':task['id'],'prompt':prompt}])
        run.save(folder/'episode.json',plan)
        protocol=dict(schema='cami-diverse-hour-task/1',created_at=now(),git_commit=product['head'],model=run.load(HERE/'intent.json')['model'],image=image,opencode_binary=product['opencode_binary'],opencode_sha256=product['opencode_sha256'],rust_binary=product['rust_binary'],rust_sha256=product['rust_sha256'],source_pins=run.source_pins(),candidate_profile='replacement',rust_profile='working-set',configurations=configs,timeout_seconds=300,observed_token_budget=600000,tasks=[task],retention_runtime=product['retention_runtime'],episode_manifest={'path':str(folder/'episode.json'),'sha256':run.sha(folder/'episode.json')},runtime_images={'path':str(HERE/'runtime-images.json'),'sha256':run.sha(HERE/'runtime-images.json')},evaluation_code_pins=pins)
        run.save(folder/'protocol.json',protocol);run.save(folder/'seal.json',{'sha256':run.sha(folder/'protocol.json')});run.verify(folder/'protocol.json')
        bindings.append({'task_id':task['id'],'path':str(folder/'protocol.json'),'sha256':run.sha(folder/'protocol.json')})
    seed=20261211;ids=[t['id'] for t in tasks];random.Random(seed).shuffle(ids)
    attempts=[]
    for i,taskid in enumerate(ids):
        for arm in (('native','rust') if i%2==0 else ('rust','native')):
            attempts.append({'id':f'{i+1:02d}-{taskid}-{arm}','task_id':taskid,'arm':arm,'wave':i+1})
    protocol=dict(schema='cami-diverse-hour/1',created_at=now(),claim='Descriptive paired full-workflow time and normalized token comparison on ten new Python tasks; no confirmatory or stable-superiority claim.',intent=run.load(HERE/'intent.json'),product_seal={'path':str(HERE/'product-seal.json'),'sha256':run.sha(HERE/'product-seal.json')},tasks=tasks,references={t['id']:{'path':t['reference'],'inventory':real_cases.inventory(t['reference'],t['export']['symlinks'])} for t in data},bindings=bindings,attempts=attempts,random_seed=seed,code_pins=pins,configurations=configs,image=image,limits={'paid_attempts':20,'parallel_workers':2,'total_tokens':12000000,'per_attempt_seconds':300,'per_attempt_tokens':600000,'minimum_available_bytes':805306368,'minimum_free_disk_bytes':5368709120},schedule='Task pairs in seeded order. Both arms may overlap; alternate first-started arm by task. At least 3s startup stagger. Serial fallback if resources require. Never rerun or replace.',stop='Quality failure retained and schedule continues. Operational/unknown-usage/resource/integrity failure stops new work and safely stops only owned active workers. Never start within 420s of 12:47 final audit boundary. Deadline 12:52.',metrics={'primary':'Full workflow source copy to durable result plus per-attempt network setup and cleanup; retain every attempt, no successful-only filtering.','secondary':'input+output+reasoning+cache.read+cache.write once per unique assistant message; reconcile session, unknown stays unknown.','aggregation':'Equal task weights, Rust/native per-task ratios, paired median and range, five repository clusters. One observation each arm each task; no inferential population claim.'},limitations=['Python only, five repositories, ten modest tasks, one attempt per arm.','Evaluator independent of product author but within same agent workflow, not third-party independent organization.','Provider contention and 2-CPU shared host; no isolated CPU/Rust causation.','No paid replication, ablation, forced long context or compaction coverage.','Preparation and image build excluded from per-attempt full workflow; reported separately.'])
    run.save(sealed/'protocol.json',protocol);run.save(sealed/'seal.json',{'sha256':run.sha(sealed/'protocol.json')})
    print('FROZEN',run.sha(sealed/'protocol.json'),flush=True)

def check():
    p=run.load(BASE/'sealed/protocol.json');assert run.sha(BASE/'sealed/protocol.json')==run.load(BASE/'sealed/seal.json')['sha256']
    product_check()
    for path,digest in p['code_pins'].items(): assert run.sha(path)==digest,path
    for b in p['bindings']: assert run.sha(b['path'])==b['sha256'];run.verify(Path(b['path']))
    return p

def preflight():
    p=check();folder=BASE/'preflight';folder.mkdir(exist_ok=False)
    # Every source import layout and both real tool inventories, no provider or auth.
    for b in p['bindings']:
        protocol=run.verify(Path(b['path']));task=protocol['tasks'][0]
        for arm in ('native','rust'):
            result=run.execute(protocol,task,{'id':'offline-'+task['id'],'arm':arm},folder/(task['id']+'-'+arm),'none',run_model=False)
            assert result['operational'] and result['no_model_verified'] and result['container_cleanup_proven'] and result['state_removed'],result
            print('PREFLIGHT',task['id'],arm,flush=True)
    run.save(folder/'passed.json',{'passed':True,'real_model_calls':0,'protocol_sha256':run.sha(BASE/'sealed/protocol.json')})

def stop_owned(folder):
    path=folder/'attempt/launch.json'
    if not path.exists():return {'status':'not launched'}
    argv=run.load(path)['argv'];name=argv[argv.index('--name')+1]
    info=run.call(['docker','inspect',name,'--format','{{json .Config.Labels}}'])
    if info['returncode']:return {'status':'absent'}
    assert json.loads(info['stdout']).get('cami.rust.dev.owned')=='true'
    return run.call(['docker','stop','--time','5',name],timeout=15)

def execute():
    p=check();assert run.load(BASE/'preflight/passed.json')['protocol_sha256']==run.sha(BASE/'sealed/protocol.json')
    assert not (BASE/'execution-start.json').exists(), 'no reruns'
    run.save(BASE/'execution-start.json',{'created_at':now(),'protocol_sha256':run.sha(BASE/'sealed/protocol.json')})
    waiting=list(p['attempts']);active=[];rows=[];stopped=None;last_start=0
    audit_boundary=datetime.datetime(2026,12,11,12,47,tzinfo=datetime.timezone.utc).timestamp()
    with (BASE/'resources.jsonl').open('x') as monitor:
        while waiting or active:
            resources=run.resource_snapshot();monitor.write(json.dumps({'time_ns':time.time_ns(),'resources':resources,'active':[a['attempt']['id'] for a in active]})+'\n');monitor.flush()
            breach=resources['MemAvailable']<805306368 or resources['free_disk_bytes']<5368709120
            if breach:
                stopped=stopped or 'resource guard';waiting=[]
                for a in active: stop_owned(a['folder'])
            for a in list(active):
                if a['process'].poll() is None:continue
                a['log'].close();active.remove(a)
                result_path=a['folder']/'attempt/result.json';result=run.load(result_path) if result_path.exists() else {}
                row={**a['attempt'],'controller_returncode':a['process'].returncode,'started_ns':a['started_ns'],'finished_ns':time.time_ns(),'control_seconds':time.monotonic()-a['start'],'operational':result.get('operational',False),'quality':result.get('quality',False),'usage_complete':result.get('usage_complete',False),'observed_tokens':result.get('observed_tokens'),'resource_breach':breach}
                rows.append(row);print(json.dumps(row),flush=True)
                if a['process'].returncode or not all(result.get(k) for k in ('operational','usage_complete','container_cleanup_proven','state_removed')):
                    stopped=stopped or 'operational or usage or cleanup failure';waiting=[]
                if sum(r['observed_tokens'] or 0 for r in rows)+len(active)*600000>12000000:
                    stopped=stopped or 'total token guard';waiting=[]
            run.save(BASE/'progress.json',{'completed':rows,'active':[a['attempt'] for a in active],'unrun':[a for a in p['attempts'] if a['id'] not in {r['id'] for r in rows} and a['id'] not in {r['attempt']['id'] for r in active}],'stopped':stopped})
            if stopped:
                for a in active: stop_owned(a['folder'])
            if waiting and not stopped and len(active)<2 and time.monotonic()-last_start>=3 and (not active or waiting[0]['wave']==active[0]['attempt']['wave']):
                if time.time()+420>audit_boundary: stopped='deadline reserve';waiting=[]
                elif not active or resources['MemAvailable']>=1100*1024**2:
                    check();attempt=waiting.pop(0);binding=next(b for b in p['bindings'] if b['task_id']==attempt['task_id'])
                    folder=BASE/attempt['id'];log=(BASE/(attempt['id']+'.log')).open('x')
                    cmd=[sys.executable,str(ROOT/'scripts/rust_tools_benchmark/run.py'),'episode','--protocol',binding['path'],'--manifest',str(Path(binding['path']).with_name('episode.json')),'--out',str(folder),'--arm',attempt['arm'],'--run-model']
                    start=time.monotonic();started_ns=time.time_ns();process=subprocess.Popen(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
                    active.append(dict(attempt=attempt,folder=folder,log=log,process=process,start=start,started_ns=started_ns));last_start=start
                    print('START',attempt['id'],flush=True)
            if waiting or active:time.sleep(2)
    if stopped:run.save(BASE/'STOPPED.json',{'reason':stopped,'created_at':now()})
    print('TERMINAL',len(rows),flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['admit','freeze','preflight','run']);args=parser.parse_args()
    {'admit':admit,'freeze':freeze,'preflight':preflight,'run':execute}[args.mode]()
