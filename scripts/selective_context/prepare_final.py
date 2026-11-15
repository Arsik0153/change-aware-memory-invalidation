"""Admit 30 independent source-bound historical tasks before any final model request."""
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / 'runs/selective-final'
REPORT = ROOT / 'reports/selective-context-20261115/final'
PYTHON = RUN / 'testenv/bin/python'
# Every historical task already used in development is excluded by commit prefix.
EXCLUDE = {'bf1e8be', '61f8101', '3f91d21', '4cf7c6c', '3ff3ff21', '3fd309a5',
           '60389df6', 'e45b4289', '2b06f90', 'a716c52', 'c385b58', '3e67fc7'}


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True).stdout


def extract(repo, revision, target):
    target.mkdir(parents=True, exist_ok=False)
    with tarfile.open(fileobj=io.BytesIO(git(repo, 'archive', revision))) as archive:
        archive.extractall(target, filter='data')


def complete_input_record(row):
    folder = Path(row['folder'])
    metadata_path = folder/'task.json'
    metadata = json.loads(metadata_path.read_text())
    canonical = {str(p.relative_to(folder/'gold')):hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in (folder/'gold/tests').rglob('*') if p.is_file()}
    for name in ['pyproject.toml','pytest.ini','setup.cfg','tox.ini','conftest.py']:
        path = folder/'gold'/name
        if path.is_file():
            canonical[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    if 'canonical_hashes' not in metadata:
        metadata['canonical_hashes'] = canonical
        metadata_path.write_text(json.dumps(metadata, indent=2))
    return {**row, 'canonical_hashes':metadata['canonical_hashes'],
            'metadata_sha256':hashlib.sha256(metadata_path.read_bytes()).hexdigest(),
            'input_hashes':{str(p.relative_to(folder/'base')):hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in (folder/'base').rglob('*') if p.is_file()}}


def main():
    REPORT.mkdir(parents=True, exist_ok=True)
    history = REPORT / 'admission-attempts.json'
    attempts = json.loads(history.read_text()) if history.exists() else []
    tasks = [complete_input_record(r) for r in attempts if r['admission'] == {'gold':0, 'base':1} and r.get('usable', True)]
    done = {r['gold'] for r in attempts}
    grader = ROOT / 'scripts/selective_context/final_grader.py'
    # Selection order is source history, with no model outcomes available.
    for name in ['click', 'requests', 'packaging-development-v1']:
        repo = ROOT / 'data/corpora' / name
        target_count = {'click':14, 'requests':2, 'packaging-development-v1':14}[name]
        admitted = sum(r['repository'] == name for r in tasks)
        commits = git(repo, 'log', '--no-merges', '-500', '--format=%H', '--', 'src', 'packaging', 'tests').decode().splitlines()
        for commit in commits:
            if admitted == target_count:
                break
            if commit in done or any(commit.startswith(c) for c in EXCLUDE):
                continue
            message = git(repo, 'show', '-s', '--format=%B', commit).decode().strip()
            title = message.splitlines()[0]
            if not re.search(r'fix|support|allow|handle|prevent|correct|accept|reject|preserv|avoid|error', title, re.I):
                continue
            if re.search(r'docs?|typo|typing|mypy|ruff|style|backtick|comment|copyright', title, re.I):
                continue
            changed = git(repo, 'diff-tree', '--no-commit-id', '--name-only', '-r', commit).decode().splitlines()
            tests = [p for p in changed if p.startswith('tests/test_') and p.endswith('.py')]
            sources = [p for p in changed if p.endswith('.py') and (p.startswith('src/') or p.startswith('packaging/') or p.startswith('requests/'))]
            if any(Path(p).name in {'test_termui.py', 'test_requests.py', 'test_lowlevel.py', 'test_server.py'} for p in tests):
                continue
            if not tests or not sources:
                continue
            folder = RUN / 'admission' / f'{name}-{commit[:10]}'
            original_folder = folder
            attempt_index = 1
            while folder.exists():
                folder = original_folder.with_name(original_folder.name + f'-resumed{attempt_index}')
                attempt_index += 1
            folder.mkdir(parents=True, exist_ok=False)
            extract(repo, commit + '^', folder / 'base')
            extract(repo, commit, folder / 'gold')
            prompt = ('Resolve this upstream issue in ' + name + ': ' + message.split('\n\nCo-authored-by:')[0][:3000]
                      + '\nTest interpreter: ' + str(PYTHON) + '. Run with PYTHONPATH=src:. PYTEST_DISABLE_PLUGIN_AUTOLOAD=1; dependencies are already installed.'
                      + '\nPreserve public APIs and existing behavior outside this issue. Use the source and tests in this checkout. Do not retrieve upstream patches or future repository history.')
            metadata = {'id':name+'-'+commit[:10], 'repository':name, 'base':git(repo, 'rev-parse', commit+'^').decode().strip(),
                        'gold':commit, 'task':prompt, 'tests':tests, 'sources':sources}
            (folder / 'task.json').write_text(json.dumps(metadata, indent=2))
            results = {}
            for arm in ['gold', 'base']:
                with (folder / f'{arm}-admission.log').open('wb') as log:
                    try:
                        result = subprocess.run([sys.executable, str(grader), str(folder), str(PYTHON)],
                                                cwd=folder/arm, stdout=log, stderr=log, timeout=210)
                        results[arm] = result.returncode
                    except subprocess.TimeoutExpired:
                        results[arm] = 124
            row = {**metadata, 'admission':results, 'folder':str(folder)}
            if results == {'gold':0, 'base':1}:
                row = complete_input_record(row)
            attempts.append(row)
            (REPORT / 'admission-attempts.json').write_text(json.dumps(attempts, indent=2))
            if results == {'gold':0, 'base':1}:
                admitted += 1
                tasks.append(row)
                print(name, admitted, title, flush=True)
        if admitted != target_count:
            print('INSUFFICIENT',name,admitted,flush=True)
    (REPORT / 'task-manifest.json').write_text(json.dumps({'tasks':tasks,'complete':len(tasks)==30},indent=2))
    print('Total admitted',len(tasks),flush=True)


if __name__ == '__main__':
    main()
