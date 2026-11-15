"""Frozen 30-task, five-pair independent study; never replaces an attempt."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / 'runs/selective-final'
REPORT = ROOT / 'reports/selective-context-20261115/final'
MODEL_PYTHON = ROOT / 'runs/selective-installed/bin/python'
TEST_PYTHON = RUN / 'testenv/bin/python'


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x') as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def freeze():
    manifest = json.loads((REPORT / 'task-manifest-admitted.json').read_text())
    assert manifest['complete'] and len(manifest['tasks']) == 30
    order = []
    for task_i, task in enumerate(manifest['tasks']):
        for rep in range(5):
            arms = ['plain','selective'] if (task_i+rep)%2 == 0 else ['selective','plain']
            for arm in arms:
                order.append({'id':f'{task_i+1:02d}-{rep+1}-{arm}', 'task_id':task['id'], 'rep':rep+1,'arm':arm})
    wheel = ROOT / 'reports/selective-context-20261115/wheels/final/cami-0.1.0-py3-none-any.whl'
    protocol = {'schema':'cami-selective-independent-study/1','tasks':manifest['tasks'],'attempts':order,
                'model':'openai/gpt-6.1-sol#high','wheel_sha256':sha(wheel),
                'manifest_sha256':sha(REPORT / 'task-manifest-admitted.json'),
                'grader_sha256':sha(ROOT / 'scripts/selective_context/final_grader.py'),
                'driver_sha256':sha(Path(__file__)),
                'testenv_sha256':sha(ROOT / 'reports/selective-context-20261115/final-testenv.txt'),
                'primary_scenario':'Cold fresh tasks with source-only context; no replay or method hints. Thirty historical changes in three repositories, five fresh pairs each.',
                'time_boundary':'Before copying original input and Git initialization through task capture, memory construction, model/tools, canonical grading and fsync of result; timing receipt itself excluded. Corpus task selection/admission and report analysis are experimental setup, reported separately.',
                'primary_tokens':'Sum of disjoint observed input, output, reasoning, cache_read and cache_write components. Unknown stays unknown. Hidden provider retries not certified.',
                'secondary_tokens':'input+output+reasoning+cache_write',
                'primary_estimator':'Median across 30 task ratios of mean selective/plain full cost; repetitions remain clustered within task. Also report sums and per-repository ratios.',
                'target':'Both primary time and total-token ratios <= 0.5, all scheduled attempts retained with complete observed usage, no total or per-repository quality regression; task-cluster bootstrap upper bound <=0.5. No task replacement or denominator changes.',
                'isolation':'Fresh workspace and session per attempt; separate empty selective memory. Native tools available in both arms. Canonical gold checks outside agent/index inputs. Gold source never copied into model workspace.',
                'retries':'No experiment retries or replacements; failures, timeouts and missing usage retained.',
                'limitations':['Public historical issue descriptions derived from commit messages, not actual private user traffic. Prior model-training exposure cannot be excluded.','Cold independent task study does not validate automatic native-read/compaction hooks or chronological session benefits.','Admission overhead is experimental setup, outside user-path runtime. The frozen primary scenario includes all per-attempt source and memory preparation.']}
    save(REPORT / 'protocol.json', protocol)
    save(REPORT / 'protocol-seal.json', {'sha256':sha(REPORT / 'protocol.json'), 'time_ns':time.time_ns()})


def run():
    assert sha(REPORT / 'protocol.json') == json.loads((REPORT / 'protocol-seal.json').read_text())['sha256']
    protocol = json.loads((REPORT / 'protocol.json').read_text())
    assert sha(Path(__file__)) == protocol['driver_sha256']
    assert sha(ROOT / 'scripts/selective_context/final_grader.py') == protocol['grader_sha256']
    tasks = {t['id']:t for t in protocol['tasks']}
    external = {'model':protocol['model'],'protocol_sha256':sha(REPORT/'protocol.json'),
                'wheel_sha256':protocol['wheel_sha256'],'grader_sha256':protocol['grader_sha256'],
                'testenv_sha256':protocol['testenv_sha256'],'usage':'observed adapter; hidden retries not certified'}
    for item in protocol['attempts']:
        target = RUN / 'attempts' / item['id']
        if (target / 'timing.json').exists():
            continue  # Resume only completed immutable attempts; never replace one.
        if target.exists():
            raise ValueError('Incomplete existing attempt requires explicit audit; never silently rerun: '+str(target))
        target.mkdir(parents=True)
        start = time.monotonic()
        task = tasks[item['task_id']]
        fixture = Path(task['folder'])
        assert sha(fixture / 'task.json') == task['metadata_sha256']
        assert {str(p.relative_to(fixture/'base')):sha(p) for p in (fixture/'base').rglob('*') if p.is_file()} == task['input_hashes']
        work = target / 'work'
        shutil.copytree(fixture/'base',work)
        subprocess.run(['git','init','-q',str(work)],check=True)
        save(target/'task-binding.json', {'task':task['id'],'input_hashes':task['input_hashes']})
        (target/'task.txt').write_text(task['task'])
        (target/'external.json').write_text(json.dumps(external,sort_keys=True))
        grade=[str(TEST_PYTHON),'-B',str(ROOT/'scripts/selective_context/final_grader.py'),str(fixture),str(TEST_PYTHON)]
        command=[str(MODEL_PYTHON),'-m','cami.opencode.run_task','--workspace',str(work),
                 '--task-file',str(target/'task.txt'),'--context-file',str(target/'external.json'),
                 '--journal-root',str(target/'journals'),'--grade-json',json.dumps(grade),
                 '--origin','experiment','--model',protocol['model'],
                 '--opencode-binary','/root/.opencode/bin/opencode']
        if item['arm']=='selective':
            command += ['--mode','selective','--memory-root',str(target/'memory')]
        save(target/'start.json',{'attempt':item,'command':command,'loadavg':os.getloadavg(),'time_ns':time.time_ns()})
        with (target/'stdout.log').open('x') as out,(target/'stderr.log').open('x') as err:
            try:
                result=subprocess.run(command,stdout=out,stderr=err,timeout=1100)
                code=result.returncode
            except subprocess.TimeoutExpired:
                code=124
        save(target/'result.json',{'returncode':code,'finished_ns':time.time_ns()})
        save(target/'timing.json',{'seconds':time.monotonic()-start})
        print(item['id'],item['task_id'],'returncode',code,flush=True)


if __name__=='__main__':
    {'freeze':freeze,'run':run}[sys.argv[1]]()
