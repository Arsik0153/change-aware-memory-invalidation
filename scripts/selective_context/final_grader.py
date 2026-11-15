"""Grade a preserved source submission with canonical hidden upstream tests."""
import json
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def grade(workspace, fixture, python):
    metadata = json.loads((fixture / 'task.json').read_text())
    for path, expected in metadata.get('canonical_hashes', {}).items():
        if hashlib.sha256((fixture / 'gold' / path).read_bytes()).hexdigest() != expected:
            raise ValueError('canonical check changed: ' + path)
    with tempfile.TemporaryDirectory(prefix='cami-canonical-grade-') as tmp:
        target = Path(tmp) / 'project'
        shutil.copytree(workspace, target, ignore=shutil.ignore_patterns('.git', '__pycache__', '.pytest_cache'))
        if (target / 'tests').exists():
            shutil.rmtree(target / 'tests')
        shutil.copytree(fixture / 'gold/tests', target / 'tests')
        for config in ['pyproject.toml', 'pytest.ini', 'setup.cfg', 'tox.ini', 'conftest.py']:
            path = fixture / 'gold' / config
            if path.is_file():
                shutil.copyfile(path, target / config)
        env = {**os.environ, 'PYTHONPATH': os.pathsep.join([str(target / 'src'), str(target)]),
               'PYTHONDONTWRITEBYTECODE': '1', 'PYTEST_ADDOPTS': '',
               'PYTEST_DISABLE_PLUGIN_AUTOLOAD': '1', 'PYTEST_PLUGINS': 'pytest_mock',
               'TMPDIR': str(Path(tmp) / 'scratch')}
        (Path(tmp) / 'scratch').mkdir()
        try:
            return subprocess.run([str(python), '-B', '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                               *metadata['tests']], cwd=target, env=env, timeout=45).returncode
        except subprocess.TimeoutExpired:
            return 124


if __name__ == '__main__':
    raise SystemExit(grade(Path.cwd(), Path(sys.argv[1]), Path(sys.argv[2])))
