"""Prepare two post-product-freeze tasks and prove their external grader offline."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'scripts/rust_tools_benchmark'))
import run

COMMON = '''Implement the requested public API in this cachetools checkout. Preserve existing behavior and any earlier changes in this session. Add focused regression tests and method docstrings. Production edits belong in src/cachetools; test edits may be made under tests. External grading uses the candidate production package with the entire canonical upstream test suite, independently of your test edits. Run relevant tests using the installed environment. Keep the final summary concise.

'''
PROMPTS = [COMMON + '''Add Cache.get_many(keys, default=None), inherited by cache subclasses. It eagerly returns a list containing the result of self.get(key, default) for each key from keys in iteration order. Preserve duplicate keys, value/default object identity, and existing get semantics including subclass overrides, missing-hook behavior, expiry and eviction-recency effects. Accept arbitrary iterables, including single-use generators, without iterating them twice. Empty input returns an empty list. A missing key yields the supplied default (None when omitted) and must not insert it. Exceptions from iteration or an individual get propagate immediately; do not process later keys. Document the behavior and add regression tests.''',
COMMON + '''Keep the preceding get_many API and add Cache.pop_many(keys, default=<omitted>), inherited by cache subclasses. It eagerly returns a list from sequentially calling the existing self.pop for each key in iteration order. Preserve duplicates and object identity. With no default argument, call the overridden pop with the key only; the first missing key raises KeyError. With an explicit default (including None), forward it to pop and use its returned value. Earlier removals remain applied when an operation or input iterator raises; later keys must not be processed. Empty input returns an empty list, and one-shot iterables are consumed only once. Preserve all existing pop behavior including subclass overrides, size bookkeeping and expired entries. Document partial progress on exceptions and add focused regression tests.''']

GET_REFERENCE = '''    def get_many(self, keys, default=None):
        """Return get results in order, preserving repeated keys and exceptions."""
        return [self.get(key, default) for key in keys]

'''
POP_REFERENCE = '''    def pop_many(self, keys, default=__marker):
        """Pop in order; an exception leaves preceding removals applied."""
        if default is self.__marker:
            return [self.pop(key) for key in keys]
        return [self.pop(key, default) for key in keys]

'''


def main():
    seal = run.load(HERE / 'product-seal.json')
    for path, digest in seal['sources'].items():
        assert run.sha(ROOT / path) == digest, 'product changed after initial freeze'
    image = subprocess.check_output(['docker', 'image', 'inspect', 'cami-cachetools-fresh:20261210', '--format', '{{.Id}}'], text=True).strip()
    run.save(HERE / 'runtime-images.json', {'repositories': [{'repository': 'cachetools', 'image': image}]})
    export = run.load(HERE / 'export.json')
    references = HERE / 'references'
    references.mkdir(exist_ok=False)
    baseline = (HERE / 'fixture/src/cachetools/__init__.py').read_text()
    for stage in (1, 2):
        workspace = references / str(stage)
        shutil.copytree(HERE / 'fixture', workspace)
        code = baseline.replace('    def get(self, key, default=None):', GET_REFERENCE + '    def get(self, key, default=None):', 1)
        if stage == 2:
            code = code.replace('    def pop(self, key, default=__marker):', POP_REFERENCE + '    def pop(self, key, default=__marker):', 1)
        (workspace / 'src/cachetools/__init__.py').write_text(code)
    turns = []
    for index, prompt in enumerate(PROMPTS, 1):
        task_id = f'fresh-cachetools-batch-t{index}'
        turns.append({'id': f'turn-{index}', 'task_id': task_id, 'prompt': prompt})
        run.save(HERE / f'task-{index}.json', {'id': task_id, 'base_commit': export['base_commit'], 'prompt': prompt})
    plan = {'schema': 'cami-real-episode/1', 'id': 'fresh-cachetools-batch',
            'timeout_seconds': 600, 'observed_token_budget': 1000000, 'turns': turns}
    run.save(HERE / 'episode.json', plan)
    admission = HERE / 'admission'
    admission.mkdir(exist_ok=False)
    records = []
    for label, workspace, stage, expected in [('base-fails-t1', HERE / 'fixture', 1, False),
            ('reference1-passes-t1', references / '1', 1, True),
            ('reference1-fails-t2', references / '1', 2, False),
            ('reference2-passes-t2', references / '2', 2, True)]:
        command = ['docker', 'run', '--rm', '--pull=never', '--network=none', '--user=65534:65534',
                   '--cap-drop=ALL', '--security-opt=no-new-privileges', '--read-only', '--memory=512m', '--cpus=1',
                   '--pids-limit=128', '--tmpfs', '/tmp:rw,nosuid,nodev,size=128m', '--workdir', '/workspace',
                   '--mount', f'type=bind,src={workspace},dst=/workspace,readonly',
                   '--mount', f'type=bind,src={HERE / "grade.py"},dst=/grader.py,readonly',
                   '--entrypoint', 'python', image, '-I', '/grader.py', f'fresh-cachetools-batch-t{stage}', '--workspace', '/workspace']
        result = run.call(command, timeout=100)
        run.save(admission / f'{label}-process.json', result)
        outcome = json.loads(result['stdout'])
        assert outcome['quality'] == expected, label
        assert outcome['regression']['returncode'] == 0, 'baseline upstream suite failure'
        counts = outcome['regression']['counts']
        assert counts['passed'] == counts['collected'] and not any(counts[k] for k in ('failed','skipped','xfailed','xpassed','error'))
        records.append({'label': label, 'stage': stage, 'expected': expected, 'result': outcome})
        print(label, outcome['quality'], 'assertions', outcome['acceptance_checks_executed'], 'upstream', counts, flush=True)
    run.save(admission / 'results.json', records)


if __name__ == '__main__':
    main()
