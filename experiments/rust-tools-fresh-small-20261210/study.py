"""Frozen small post-freeze evaluation, using the existing isolated episode runner."""
import argparse
import copy
import datetime
import json
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = ROOT / 'runs/rust-tools-fresh-small-20261210'
sys.path.insert(0, str(ROOT / 'scripts/rust_tools_benchmark'))
import run
import real_cases


def freeze():
    product = run.load(HERE / 'product-seal.json')
    for path, digest in product['sources'].items():
        assert run.sha(ROOT / path) == digest, 'product changed after task selection'
    BASE.mkdir(exist_ok=False)
    sealed = BASE / 'sealed'
    sealed.mkdir()
    export = run.load(HERE / 'export.json')
    image = run.load(HERE / 'runtime-images.json')['repositories'][0]['image']
    plan = run.load(HERE / 'episode.json')
    run.save(sealed / 'episode.json', plan)
    old = run.load(ROOT / 'reports/rust-tools-retention-completion-20261210-v2/protocol.json')
    configs = copy.deepcopy(old['configurations'])
    for config in configs.values():
        config['compaction'] = {'auto': True}
        config['agents']['research']['system'] = ('Complete the user task using the available tools efficiently. '
            'Batch independent searches, reads or shell work when useful. Use only /workspace. '
            'Do not inspect runtime, credentials, other directories, network services or subagents. '
            'Keep final answers concise. Use the existing project test environment.')
    admissions = run.load(HERE / 'admission/results.json')
    tasks = []
    for stage in (1, 2):
        expected = next(row['result'] for row in admissions if row['label'] == f'reference{stage}-passes-t{stage}')
        paths = [HERE / 'grade.py', HERE / f'task-{stage}.json', HERE / 'admission/results.json']
        tasks.append(dict(id=f'fresh-cachetools-batch-t{stage}', kind='repository', stratum='post-product-freeze-authored',
            repository='cachetools', base_commit=export['base_commit'], base_tree=export['base_tree'],
            fixture=export['fixture'], fixture_inventory=export['inventory'], symlinks=export['symlinks'],
            source_prefix='src/cachetools', subject_module='cachetools', runtime_image=image,
            turns=[{'prompt': plan['turns'][stage-1]['prompt']}], require_source_unchanged=False,
            grader=str(HERE / 'grade.py'), asset_hashes={str(path): run.sha(path) for path in paths},
            expected_acceptance_checks=expected['acceptance_checks_executed'],
            expected_regression_counts=expected['regression']['counts'], expected_regression_nodeids=expected['regression']['nodeids']))
    attempts = []
    for repetition in range(1, 6):
        for arm in (('native', 'rust') if repetition % 2 else ('rust', 'native')):
            attempts.append({'id': f'pair-{repetition}-{arm}', 'repetition': repetition, 'arm': arm})
    protocol = dict(schema='cami-postfreeze-small/1', created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        scope='One new cachetools two-task episode, five fresh repetitions per arm; product fixed before task authoring. Not a third-party blind holdout or general efficacy proof.',
        git_commit=product['head'], model=old['model'], image=image,
        opencode_binary=product['opencode_binary'], opencode_sha256=product['opencode_sha256'],
        rust_binary=product['rust_binary'], rust_sha256=product['rust_sha256'],
        source_pins=run.source_pins(), product_seal={'path':str(HERE / 'product-seal.json'),'sha256':run.sha(HERE / 'product-seal.json')},
        candidate_profile='replacement', rust_profile='working-set', configurations=configs,
        timeout_seconds=plan['timeout_seconds'], observed_token_budget=plan['observed_token_budget'],
        tasks=tasks, attempts=attempts, repetitions=5, retention_runtime=product['retention_runtime'],
        episode_manifest={'path':str(sealed / 'episode.json'),'sha256':run.sha(sealed / 'episode.json')},
        runtime_images={'path':str(HERE / 'runtime-images.json'),'sha256':run.sha(HERE / 'runtime-images.json')},
        evaluation_code_pins={str(HERE / name): run.sha(HERE / name) for name in ('study.py','prepare.py','grade.py')},
        primary={'time':'Full workflow including source setup, model, tools, capture, grading and cleanup, plus per-arm network setup/cleanup.',
                 'tokens':'Sum input+output+reasoning+cache.read+cache.write once per unique assistant ID for full episode.',
                 'summary':'Median and min/max per arm; paired Rust/native ratios, all attempts and quality; no best-of selection.',
                 'decision':'Only complete equal-quality pairs are comparable. Report all failures. For directional evidence require all five paired ratios below 1 for both time and tokens (exact one-sided sign test p=1/32 per metric); otherwise describe numerical results without stable-superiority claim. No multi-repository or 2x generalization.'},
        resource_policy={'minimum_available_bytes':768*1024**2,'minimum_free_disk_bytes':5*1024**3,'poll_seconds':5},
        fairness=['Same model/effort, prompts, base, runtime, CPU/RAM limits and full canonical upstream suite.',
                  'Native automatic compaction enabled; same auto setting in Rust. Other shared benchmark isolation settings unchanged.',
                  'Fresh workspace/session every repetition; current prompt only; future prompts/oracle/reference remain host-only.',
                  'No product tuning, prompt changes, cherry-picking or replacing failed attempts after execution starts.',
                  'Exactly ten planned episodes; stop on infrastructure/usage/resource failure, preserve all costs and unrun entries.',
                  'Remote provider caches and shared-server noise not fully controlled; no isolated retention causal claim.'],
        limitations=['Only one repository and two simple related API features; not broad coding coverage.',
                     'Tasks authored by evaluator after product freeze, not independently commissioned.',
                     'Actual paid request serialization and hidden provider billing/retries are unobserved.',
                     'Small sessions may not trigger auto-compaction or retention; record observed activation, never force it.'])
    run.save(sealed / 'protocol.json', protocol)
    run.save(sealed / 'seal.json', {'sha256':run.sha(sealed / 'protocol.json')})
    run.verify(sealed / 'protocol.json')
    print(json.dumps({'protocol':str(sealed / 'protocol.json'),'sha256':run.sha(sealed / 'protocol.json'),'attempts':len(attempts)}))


def check_product(protocol):
    for path, expected in protocol['evaluation_code_pins'].items():
        assert run.sha(path) == expected, 'evaluation code changed after freeze'
    product = run.load(Path(protocol['product_seal']['path']))
    assert run.sha(Path(protocol['product_seal']['path'])) == protocol['product_seal']['sha256']
    for path, expected in product['sources'].items():
        assert run.sha(ROOT / path) == expected, 'product changed after freeze'


def preflight():
    protocol = run.verify(BASE / 'sealed/protocol.json')
    check_product(protocol)
    folder = BASE / 'preflight'
    folder.mkdir(exist_ok=False)
    # No provider request or credentials: only real server/catalog/import checks.
    for arm in ('native','rust'):
        result = run.execute(protocol, protocol['tasks'][0], {'id':f'preflight-{arm}','arm':arm},
                             folder / arm, 'none', run_model=False)
        assert result['operational'] and result['no_model_verified'] and result['container_cleanup_proven'] and result['state_removed'], result
        print(arm,'preflight passed',flush=True)
    run.save(folder / 'passed.json', {'passed':True,'real_model_calls':0,'protocol_sha256':run.sha(BASE / 'sealed/protocol.json')})


def stop_owned(folder):
    launch = folder / 'attempt/launch.json'
    if not launch.exists():
        return {'status':'no worker yet'}
    argv = run.load(launch)['argv']
    name = argv[argv.index('--name')+1]
    info = run.call(['docker','inspect',name,'--format','{{json .Config.Labels}}'])
    if info['returncode']:
        return {'status':'worker already absent'}
    assert json.loads(info['stdout']).get('cami.rust.dev.owned') == 'true'
    return run.call(['docker','stop','--time','10',name],timeout=20)


def execute():
    protocol_path = BASE / 'sealed/protocol.json'
    protocol = run.verify(protocol_path)
    check_product(protocol)
    assert run.load(BASE / 'preflight/passed.json')['protocol_sha256'] == run.sha(protocol_path)
    assert not (BASE / 'execution-start.json').exists(), 'no reruns or silent resume'
    run.save(BASE / 'execution-start.json', {'time_ns':time.time_ns(),'protocol_sha256':run.sha(protocol_path)})
    rows=[]
    for attempt in protocol['attempts']:
        check_product(protocol)
        available = run.resource_snapshot()
        policy = protocol['resource_policy']
        if available['MemAvailable'] < policy['minimum_available_bytes'] or available['free_disk_bytes'] < policy['minimum_free_disk_bytes']:
            run.save(BASE / 'STOPPED.json', {'reason':'resource admission','before':attempt['id'],'resources':available})
            break
        folder = BASE / attempt['id']
        assert not folder.exists()
        command = [sys.executable,str(ROOT/'scripts/rust_tools_benchmark/run.py'),'episode','--protocol',str(protocol_path),
                   '--manifest',str(BASE/'sealed/episode.json'),'--out',str(folder),'--arm',attempt['arm'],'--run-model']
        started = time.monotonic()
        breached=False
        with (BASE/f'{attempt["id"]}.log').open('x') as log, (BASE/f'{attempt["id"]}-resources.jsonl').open('x') as monitor:
            process = subprocess.Popen(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            while True:
                resources = run.resource_snapshot()
                sample={'time_ns':time.time_ns(),'resources':resources,'returncode':process.poll()}
                if resources['MemAvailable'] < policy['minimum_available_bytes'] or resources['free_disk_bytes'] < policy['minimum_free_disk_bytes']:
                    breached=True
                    sample['guard_stop']=stop_owned(folder)
                monitor.write(json.dumps(sample)+'\n');monitor.flush()
                if process.poll() is not None:
                    break
                time.sleep(policy['poll_seconds'])
        result_path=folder/'attempt/result.json'
        result=run.load(result_path) if result_path.exists() else {}
        row={**attempt,'controller_returncode':process.returncode,'control_seconds':time.monotonic()-started,
             'operational':result.get('operational',False),'quality':result.get('quality',False),
             'usage_complete':result.get('usage_complete',False),'observed_tokens':result.get('observed_tokens'),
             'resource_breach':breached}
        rows.append(row)
        run.save(BASE/'progress.json',{'completed':rows,'unrun':[a for a in protocol['attempts'] if a['id'] not in {r['id'] for r in rows}]})
        print(json.dumps(row),flush=True)
        if breached or process.returncode or not result.get('operational') or not result.get('usage_complete') or not result.get('container_cleanup_proven') or not result.get('state_removed'):
            run.save(BASE/'STOPPED.json',{'reason':'infrastructure/usage/resource failure','after':attempt['id']})
            break
    print('STUDY TERMINAL',flush=True)


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['freeze','preflight','run'])
    args=parser.parse_args()
    {'freeze':freeze,'preflight':preflight,'run':execute}[args.mode]()
