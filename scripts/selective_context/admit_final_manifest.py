"""Recheck the selected tasks in the final frozen test environment and bind canonical checks."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / 'runs/selective-final'
REPORT = ROOT / 'reports/selective-context-20261115/final'


def main():
    manifest = json.loads((REPORT/'task-manifest.json').read_text())
    rows=[]
    previous_path=REPORT/'final-admission.json'
    previous=json.loads(previous_path.read_text())['tasks'] if previous_path.exists() else []
    memo={t['id']:t for t in previous if t['final_admission']=={'gold':0,'base':1}}
    start=time.monotonic()
    for task in manifest['tasks']:
        folder=Path(task['folder'])
        if task['id'] in memo and hashlib.sha256((folder/'task.json').read_bytes()).hexdigest()==memo[task['id']]['metadata_sha256']:
            rows.append(memo[task['id']])
            continue
        metadata=json.loads((folder/'task.json').read_text())
        metadata['task'] = metadata['task'].split('\nTest interpreter:')[0].split('\nPreserve public APIs')[0] + (
            '\nTest interpreter: '+str(RUN/'testenv/bin/python')+'. Run with PYTHONPATH=src:. '
            'PYTEST_DISABLE_PLUGIN_AUTOLOAD=1; dependencies are already installed. Preserve public APIs '
            'and existing behavior outside this issue. Use this checkout only; do not retrieve upstream '
            'patches, future history, final study fixtures or hidden checks.')
        canonical = [p for p in (folder/'gold/tests').rglob('*') if p.is_file()]
        canonical += [folder/'gold'/name for name in ['pyproject.toml','pytest.ini','setup.cfg','tox.ini','conftest.py'] if (folder/'gold'/name).is_file()]
        metadata['canonical_hashes']={str(p.relative_to(folder/'gold')):hashlib.sha256(p.read_bytes()).hexdigest() for p in canonical}
        (folder/'task.json').write_text(json.dumps(metadata,indent=2))
        results={}
        for arm in ['gold','base']:
            with (folder/f'{arm}-final-admission.log').open('x') as log:
                result=subprocess.run([sys.executable,str(ROOT/'scripts/selective_context/final_grader.py'),str(folder),str(RUN/'testenv/bin/python')],cwd=folder/arm,stdout=log,stderr=log,timeout=60)
                results[arm]=result.returncode
        updated={**task,**metadata,'final_admission':results,'metadata_sha256':hashlib.sha256((folder/'task.json').read_bytes()).hexdigest()}
        rows.append(updated)
        (REPORT/'final-admission.json').write_text(json.dumps({'tasks':rows,'seconds':time.monotonic()-start},indent=2))
        print(task['id'],results,flush=True)
    selected=[t for t in rows if t['final_admission']=={'gold':0,'base':1}]
    (REPORT/'task-manifest-admitted.json').write_text(json.dumps({'tasks':selected,'complete':len(selected)==30},indent=2))


if __name__=='__main__':
    main()
