"""Repository export and boundaries for the real-code development adapter."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import shutil
import stat
import subprocess
import tempfile

MAX_SOURCE_BYTES = 64 * 1024**2


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def relative_name(name):
    path = PurePosixPath(name)
    if not name or path.is_absolute() or any(p in ('.', '..', '.git') for p in path.parts) or '\\' in name or '\x00' in name:
        raise ValueError('unsafe repository path')
    return path


def link_destination(path, target):
    relative_name(path)
    if not target or target.startswith('/') or '\\' in target or '\x00' in target:
        raise ValueError('symlink target must be relative')
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
    if resolved in ('.', '..') or resolved.startswith('../'):
        raise ValueError('symlink escapes repository')
    relative_name(resolved)
    return resolved


def inventory(root, expected_links=None):
    """No link following; permit only explicitly pinned, confined source links."""
    root = Path(root).resolve()
    result, links, total = {}, {}, 0
    for folder, directories, filenames in os.walk(root, followlinks=False):
        if Path(folder) == root:
            directories[:] = [name for name in directories if name != '.git']
        for name in directories + filenames:
            path = Path(folder) / name
            relative = path.relative_to(root).as_posix()
            relative_name(relative)
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                target = os.readlink(path)
                link_destination(relative, target)
                links[relative] = target
                if expected_links is not None and expected_links.get(relative) != target:
                    raise ValueError('unapproved or changed candidate symlink: ' + relative)
                destination = path.resolve(strict=True)
                if not destination.is_relative_to(root):
                    raise ValueError('symlink chain escapes repository: ' + relative)
                result[relative] = {'mode': '120000', 'target': target, 'sha256': sha_bytes(os.fsencode(target))}
            elif stat.S_ISREG(info.st_mode):
                if info.st_nlink != 1:
                    raise ValueError('hardlinked source file: ' + relative)
                total += info.st_size
                if total > MAX_SOURCE_BYTES:
                    raise ValueError('source export exceeds bounded size')
                result[relative] = {'mode': '100755' if info.st_mode & 0o111 else '100644', 'sha256': sha_bytes(path.read_bytes()), 'bytes': info.st_size}
            elif not stat.S_ISDIR(info.st_mode):
                raise ValueError('special source file: ' + relative)
    if expected_links is not None and links != expected_links:
        raise ValueError('declared source symlink missing or changed')
    return result


def git(repository, *arguments, data=None):
    environment = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    return subprocess.check_output(['git', '--no-pager', '-C', str(repository), *arguments], input=data, env=environment)


def export_repository(repository, commit, destination):
    """Export all tracked blobs, including tests; avoid archive export-ignore rules."""
    repository, destination = Path(repository).resolve(), Path(destination).resolve()
    if len(commit) not in (40, 64) or any(c not in '0123456789abcdef' for c in commit):
        raise ValueError('full immutable commit required')
    assert git(repository, 'rev-parse', '--verify', commit + '^{commit}').decode().strip() == commit
    entries = []
    for row in git(repository, 'ls-tree', '-rz', '--full-tree', commit).split(b'\x00'):
        if not row:
            continue
        metadata, raw_name = row.split(b'\t', 1)
        mode, kind, oid = metadata.decode().split()
        name = raw_name.decode('utf-8')
        relative_name(name)
        if kind != 'blob' or mode not in ('100644', '100755', '120000'):
            raise ValueError('unsupported tree entry, including submodules: ' + name)
        entries.append((name, mode, oid))
    query = ''.join(oid + '\n' for _, _, oid in entries).encode()
    sizes = git(repository, 'cat-file', '--batch-check=%(objectsize)', data=query).splitlines()
    if len(sizes) != len(entries) or sum(int(size) for size in sizes) > MAX_SOURCE_BYTES:
        raise ValueError('repository size exceeds export boundary')
    blobs = git(repository, 'cat-file', '--batch', data=query)
    offset, contents = 0, []
    for _, _, expected_oid in entries:
        end = blobs.index(b'\n', offset)
        oid, kind, raw_size = blobs[offset:end].decode().split()
        size = int(raw_size)
        if oid != expected_oid or kind != 'blob':
            raise ValueError('unexpected Git blob response')
        start = end + 1
        data = blobs[start:start+size]
        if len(data) != size or blobs[start+size:start+size+1] != b'\n':
            raise ValueError('truncated Git blob response')
        contents.append(data)
        offset = start + size + 1
    if offset != len(blobs):
        raise ValueError('unconsumed Git blob response')
    destination.mkdir(parents=True, exist_ok=False)
    links = {}
    for (name, mode, _), data in zip(entries, contents):
        path = destination / name
        if mode == '120000':
            target = data.decode('utf-8')
            link_destination(name, target)
            links[name] = target
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o755 if mode == '100755' else 0o644)
    for name, target in links.items():
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(target)
    observed = inventory(destination, links)
    return {'repository': str(repository), 'base_commit': commit,
            'base_tree': git(repository, 'rev-parse', commit + '^{tree}').decode().strip(),
            'fixture': str(destination), 'inventory': observed, 'symlinks': links,
            'export_policy': 'Every tracked regular blob and declared safe symlink; no Git history, archive filters, submodules or silent test exclusions.'}


def generated_cache(name):
    parts = PurePosixPath(name).parts
    return any(part in ('__pycache__', '.pytest_cache') for part in parts) or name.endswith(('.pyc', '.pyo')) or parts[-1] == '.coverage'


def submission_inventory(task, workspace):
    actual = inventory(workspace, task['symlinks'])
    original = task['fixture_inventory']
    changed = [name for name in original if not generated_cache(name) and actual.get(name) != original[name]]
    added = [name for name in actual if name not in original and not generated_cache(name)]
    prefix = task['source_prefix'].rstrip('/') + '/'
    source_changes = [name for name in changed + added if name.startswith(prefix)]
    test_changes = [name for name in changed + added if name.startswith('tests/')]
    outside_changes = [name for name in changed + added if not name.startswith(prefix) and not name.startswith('tests/')]
    unchanged = not changed and not added
    return {'inventory': actual, 'tracked_input_changes': changed, 'added_noncache_paths': added,
            'production_source_changes': source_changes, 'candidate_test_changes': test_changes,
            'outside_source_changes': outside_changes,
            'navigation_source_unchanged': unchanged,
            'source_policy_pass': unchanged if task['require_source_unchanged'] else True,
            'evaluation_scope': 'Canonical base tests/config; candidate production package only. Candidate-authored tests/config are reported, not used as trusted acceptance.'}


def load_tasks(manifest_path, preparation, runtime_images, *, require_admitted=True):
    manifest_path, preparation = Path(manifest_path).resolve(), Path(preparation).resolve()
    manifest = json.loads(manifest_path.read_text())
    if manifest.get('schema') != 'cami-real-code-development/1':
        raise ValueError('unsupported real task manifest')
    if require_admitted and manifest.get('status') not in ('admitted', 'freeze-ready-development-cases'):
        raise ValueError('real task package requires completed independent admission')
    images = {item['repository']: item['image'] for item in json.loads(Path(runtime_images).read_text())['repositories']}
    tasks = []
    for row in manifest['tasks']:
        repository = row['repository']
        declared = manifest['repositories'][repository]
        if images[repository] != row['runtime_image'] or (declared.get('runtime_image') and images[repository] != declared['runtime_image']):
            raise ValueError('runtime image differs from independently admitted case')
        metadata = json.loads((preparation / (repository + '-export.json')).read_text())
        if (metadata['base_commit'] != row['base_commit'] or metadata['base_tree'] != row['base_tree']
                or metadata['symlinks'] != declared['symlinks']):
            raise ValueError('repository identity mismatch')
        if inventory(metadata['fixture'], metadata['symlinks']) != metadata['inventory']:
            raise ValueError('canonical base export changed')
        specification_path = Path(row['public_spec'])
        if sha_bytes(specification_path.read_bytes()) != row['public_spec_sha256']:
            raise ValueError('public prompt changed before freeze')
        specification = json.loads(specification_path.read_text())
        if specification['id'] != row['id'] or specification['base_commit'] != row['base_commit']:
            raise ValueError('public task identity mismatch')
        grader_path = Path(row['grader'])
        if grader_path.is_symlink() or sha_bytes(grader_path.read_bytes()) != row['grader_sha256']:
            raise ValueError('grader identity mismatch')
        if require_admitted and not row.get('admission'):
            raise ValueError('case admission is missing')
        for field in ('expected_regression_counts', 'expected_regression_nodeids'):
            if require_admitted and row.get(field) is None:
                raise ValueError('protected regression baseline is missing')
        source_prefix = declared['source_prefix']
        relative_name(source_prefix)
        assets = {str(specification_path.resolve()): row['public_spec_sha256'], str(grader_path.resolve()): row['grader_sha256']}
        for field in ('admission', 'source_inventory', 'runtime_reference_admission', 'base_failure_admission'):
            asset = row.get(field)
            if isinstance(asset, dict) and asset.get('path') and asset.get('sha256'):
                path = Path(asset['path'])
                if sha_bytes(path.read_bytes()) != asset['sha256']:
                    raise ValueError('admission asset changed: ' + field)
                assets[str(path.resolve())] = asset['sha256']
        if row.get('reference_patch'):
            patch = Path(row['reference_patch'])
            if sha_bytes(patch.read_bytes()) != row['reference_patch_sha256']:
                raise ValueError('reference admission artifact changed')
            assets[str(patch.resolve())] = row['reference_patch_sha256']
        tasks.append({**row, 'kind': 'repository', 'stratum': 'real-development',
                      'fixture': metadata['fixture'], 'fixture_inventory': metadata['inventory'],
                      'symlinks': metadata['symlinks'], 'source_prefix': source_prefix,
                      'subject_module': PurePosixPath(source_prefix).name,
                      'runtime_image': images[repository], 'turns': [{'prompt': specification['prompt']}],
                      'asset_hashes': assets,
                      'require_source_unchanged': bool(row.get('require_source_unchanged'))})
    return tasks


def grade(task, workspace, answers, folder, call):
    """The model container is already stopped. Never mount reference patches."""
    workspace, folder = Path(workspace), Path(folder)
    policy = submission_inventory(task, workspace)
    (folder / 'submission-inventory.json').write_text(json.dumps(policy, indent=2) + '\n')
    if not policy['source_policy_pass']:
        return {'quality': False, 'source_policy_pass': False, 'reason': 'navigation changed non-cache input/source'}
    for path, expected in task['asset_hashes'].items():
        if sha_bytes(Path(path).read_bytes()) != expected:
            raise ValueError('task evaluator asset changed')
    if inventory(task['fixture'], task['symlinks']) != task['fixture_inventory']:
        raise ValueError('canonical base changed')
    answer_path = folder / 'answers.json'
    answer_path.write_text(json.dumps(answers) + '\n')
    empty_references = folder / 'empty-reference-facts'
    empty_references.mkdir()
    with tempfile.TemporaryDirectory(prefix='canonical-grade-', dir=folder) as temporary:
        stage = Path(temporary) / 'workspace'
        shutil.copytree(task['fixture'], stage, symlinks=True)
        if not task['require_source_unchanged']:
            source = workspace / task['source_prefix']
            if not source.is_dir() or source.is_symlink():
                return {'quality': False, 'source_policy_pass': True, 'reason': 'production package missing'}
            destination = stage / task['source_prefix']
            shutil.rmtree(destination)
            shutil.copytree(source, destination, symlinks=True, ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo'))
        # Parent temp directories must be searchable by the bounded grader UID.
        Path(temporary).chmod(0o755)
        stage.chmod(0o755)
        argv = ['docker', 'run', '--rm', '--pull=never', '--network=none', '--user=65534:65534',
                '--cap-drop=ALL', '--security-opt=no-new-privileges', '--read-only', '--memory=512m',
                '--cpus=1', '--pids-limit=128', '--tmpfs', '/tmp:rw,nosuid,nodev,size=128m', '--workdir', '/',
                '--mount', f'type=bind,src={stage},dst=/workspace,readonly',
                '--mount', f'type=bind,src={Path(task["grader"]).resolve()},dst=/grader/grade.py,readonly',
                '--mount', f'type=bind,src={answer_path.resolve()},dst=/answers.json,readonly',
                '--mount', f'type=bind,src={empty_references.resolve()},dst=/references,readonly',
                '--entrypoint', 'python', task['runtime_image'], '-I', '/grader/grade.py', task['id'],
                '--workspace', '/workspace', '--answers', '/answers.json', '--reference-dir', '/references']
        process = call(argv, timeout=120)
        (folder / 'grade-process.json').write_text(json.dumps(process, indent=2) + '\n')
        try:
            result = json.loads(process['stdout'])
        except (ValueError, KeyError):
            return {'quality': False, 'source_policy_pass': True, 'reason': 'grader result unavailable'}
        (folder / 'grade-result.json').write_text(json.dumps(result, indent=2) + '\n')
    regression = result.get('regression') or {}
    counts = regression.get('counts') or {}
    required = ('collected', 'executed', 'passed', 'failed', 'skipped', 'xfailed', 'xpassed', 'error')
    complete = all(type(counts.get(key)) is int and counts[key] >= 0 for key in required)
    passed = (process['returncode'] == 0 and result.get('quality') is True
              and type(result.get('acceptance_checks_executed')) is int and result['acceptance_checks_executed'] > 0
              and result['acceptance_checks_executed'] == task['expected_acceptance_checks']
              and complete and counts['collected'] > 0 and counts['executed'] == counts['passed'] == counts['collected']
              and not any(counts[key] for key in ('failed', 'skipped', 'xfailed', 'xpassed', 'error')))
    expected_nodes = task['expected_regression_nodeids']
    observed_nodes = regression.get('nodeids')
    if observed_nodes != expected_nodes or counts != task['expected_regression_counts']:
        passed = False
    return {'quality': passed, 'source_policy_pass': True, 'acceptance_checks_executed': result.get('acceptance_checks_executed'),
            'regression_counts': counts if complete else None, 'regression_nodes_match': observed_nodes == expected_nodes,
            'candidate_test_changes': policy['candidate_test_changes'], 'outside_source_changes': policy['outside_source_changes']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository', type=Path, required=True)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--metadata', type=Path, required=True)
    args = parser.parse_args()
    result = export_repository(args.repository, args.commit, args.out)
    args.metadata.write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    print(json.dumps({'fixture': result['fixture'], 'files': len(result['inventory']), 'symlinks': result['symlinks']}))


if __name__ == '__main__':
    main()
