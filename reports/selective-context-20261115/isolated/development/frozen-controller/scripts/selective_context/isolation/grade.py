"""Canonical checks in a separate offline container, with source-only submissions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[3]
IMAGE='sha256:21fd60d05def7695a67e41efc6646febb92879c6217c48fa21e41e01b7583ab8'


def grade(workspace, fixture, output):
    workspace, fixture, output = (Path(p).resolve() for p in (workspace, fixture, output))
    metadata=json.loads((fixture/'task.json').read_text())
    for name, expected in metadata.get('canonical_hashes', {}).items():
        if hashlib.sha256((fixture / 'gold' / name).read_bytes()).hexdigest() != expected:
            raise ValueError('canonical check changed: ' + name)
    output.mkdir(parents=True,exist_ok=False)
    os.chown(output,65534,65534)
    package={'click':'click','requests':'requests','packaging-development-v1':'packaging'}[metadata['repository']]
    with tempfile.TemporaryDirectory(prefix='cami-grade-source-',dir=ROOT/'runs/selective-isolated') as temporary:
        staging=Path(temporary)
        staging.chmod(0o755)
        shutil.copytree(fixture / 'base', staging, dirs_exist_ok=True, symlinks=True,
                        ignore=shutil.ignore_patterns('.git', '__pycache__', '.pytest_cache'))
        destination=staging/'src'
        # Preserve trusted original non-code fixtures (e.g. docs paths used by
        # glob tests), while replacing the subject package completely.
        if destination.exists():
            shutil.rmtree(destination)
        if (staging / package).exists():
            shutil.rmtree(staging / package)
        destination.mkdir()
        source=workspace/'src'/package
        if not source.exists():
            source=workspace/package
        if not source.is_dir() or source.is_symlink():
            result={'returncode':1,'quality_pass':False,'reason':'subject source package missing'}
            (output/'grade.json').write_text(json.dumps(result,indent=2))
            return result
        shutil.copytree(source,destination/package,symlinks=True)
        # A source symlink cannot make the grader import host/controller contents.
        for path in staging.rglob('*'):
            if path.is_symlink():
                raise ValueError('source submission contains a symlink')
        tests=[str(Path('/evaluation')/Path(p).relative_to('tests')) for p in metadata['tests']]
        command=['docker','run','--rm','--pull=never','--user','65534:65534','--network=none',
                 '--cap-drop=ALL','--security-opt=no-new-privileges','--read-only','--memory=900m',
                 '--cpus=1','--pids-limit=128','--tmpfs','/tmp:rw,nosuid,nodev,size=256m',
                 '--mount',f'type=bind,src={staging},dst=/workspace,readonly',
                 '--mount',f'type=bind,src={fixture / "gold/tests"},dst=/evaluation,readonly',
                 '--mount',f'type=bind,src={output},dst=/results',
                 '--mount',f'type=bind,src={ROOT / "scripts/opencode_benchmark/controller/fixed_grader.py"},dst=/grader.py,readonly',
                 '--entrypoint','python',IMAGE,'-I','/grader.py','--subject-module',package,
                 '--report','/results/counts.json','--','-q','-c','/dev/null',
                 '--confcutdir=/evaluation','-p','no:cacheprovider',*tests]
        (output/'command.json').write_text(json.dumps(command,indent=2))
        with (output/'process.log').open('w') as log:
            try:
                process=subprocess.run(command,stdout=log,stderr=log,timeout=75)
                code=process.returncode
            except subprocess.TimeoutExpired:
                code=124
        counts=json.loads((output/'counts.json').read_text()) if (output/'counts.json').exists() else None
        result={'returncode':code,'counts':counts,'quality_pass':code==0 and counts is not None and counts['counts']['executed']>0,
                'scope':'Only submitted package source; trusted runner imported before source; hidden canonical tests offline in separate container.'}
        (output/'grade.json').write_text(json.dumps(result,indent=2))
        return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--fixture',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    raise SystemExit(0 if grade(args.workspace,args.fixture,args.output)['quality_pass'] else 1)
