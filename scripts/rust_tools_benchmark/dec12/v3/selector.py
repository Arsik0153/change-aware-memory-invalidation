"""Freeze neutral source-only development cases, before viewing V3 output."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE.parents[1]))
import real_cases


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def freeze(args):
    began = time.monotonic()
    rule_path = HERE / 'selector-rule.json'
    rule = json.loads(rule_path.read_text())
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    unique = {}
    for relative in rule['corpus_manifests']:
        manifest = json.loads((ROOT / relative).read_text())
        for task in manifest['tasks']:
            if task.get('kind') == 'repository':
                unique.setdefault((task['repository'], task['base_commit']), task)
    corpus, definitions, nonpython = [], [], []
    for index, (identity, task) in enumerate(sorted(unique.items())):
        source = Path(task['fixture'])
        actual = real_cases.inventory(source, task['symlinks'])
        if actual != task['fixture_inventory']:
            raise ValueError('admitted corpus bytes changed')
        prefix = f'corpus/r{index:02d}'
        row = {'id': f'r{index:02d}', 'repository': identity[0], 'base_commit': identity[1],
               'fixture': str(source), 'workspace_prefix': prefix, 'source_prefix': task['source_prefix'],
               'inventory': actual, 'symlinks': task['symlinks']}
        corpus.append(row)
        scope = source / task['source_prefix']
        python_files = []
        for path in sorted(scope.rglob('*.py')):
            if path.is_symlink() or not path.is_file():
                continue
            try:
                text = path.read_bytes().decode('utf-8')
                tree = ast.parse(text)
            except (UnicodeError, SyntaxError):
                continue
            lines = text.splitlines(keepends=True)
            relative = str(path.relative_to(source))
            headers = {}
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    start = min([node.lineno] + [item.lineno for item in node.decorator_list])
                    literal = lines[node.lineno - 1].strip()
                    item = {'repository': identity[0], 'commit': identity[1], 'relative': relative,
                            'path': prefix + '/' + relative, 'scope': prefix + '/' + task['source_prefix'],
                            'name': node.name, 'header_line': node.lineno, 'start': start, 'end': node.end_lineno,
                            'literal': literal, 'source': ''.join(lines[start - 1:node.end_lineno]),
                            'node_kind': type(node).__name__}
                    definitions.append(item)
                    headers[node.lineno] = item
            python_files.append({'path': prefix + '/' + relative, 'lines': lines, 'headers': headers})
        row['_python_files'] = python_files
        for relative, metadata in sorted(actual.items()):
            path = source / relative
            if path.suffix not in {'.js', '.ts', '.rs', '.c', '.go', '.sh'} or path.is_symlink() or not path.is_file():
                continue
            try:
                lines = path.read_bytes().decode('utf-8').splitlines(keepends=True)
            except UnicodeError:
                continue
            for number, line in enumerate(lines, 1):
                literal = line.strip()
                if 8 <= len(literal) <= 80 and not literal.startswith(('#', '//', '/*', '*', '<!--')):
                    nonpython.append({'path': prefix + '/' + relative, 'scope': prefix + '/' + relative,
                                      'literal': literal, 'line': number, 'lines': lines})
                    break
    definitions.sort(key=lambda row: (row['repository'], row['commit'], row['relative'], row['header_line']))
    def hits(scope, literal):
        found = []
        for repository in corpus:
            for file in repository['_python_files']:
                if not file['path'].startswith(scope + '/'):
                    continue
                for number, line in enumerate(file['lines'], 1):
                    if literal in line:
                        found.append((file, number, file['headers'].get(number)))
        return found
    def expected(found):
        rows = []
        for file, number, node in found:
            start, end = (node['start'], node['end']) if node else (max(1, number - 2), min(len(file['lines']), number + 2))
            rows.append({'path': file['path'], 'start': start, 'end': end, 'kind': 'definition' if node else 'window',
                         'source': ''.join(file['lines'][start - 1:end])})
        return rows
    chosen = {}
    for node in definitions:
        found = hits(node['scope'], node['literal'])
        if len(found) != 1:
            continue
        count, size = node['end'] - node['start'] + 1, len(node['source'].encode())
        buckets = []
        if count <= 3 and size <= 4096:
            buckets.append('tiny')
        if 4 <= count <= 30 and size <= 4096:
            buckets.append('ordinary')
        if 31 <= count <= 200 and size <= 16384:
            buckets.append('large')
        if 16384 < size <= 131072:
            buckets.append('oversize')
        for bucket in buckets:
            chosen.setdefault(bucket, {'id': bucket, 'query': node['literal'], 'scope': node['scope'], 'expected': expected(found)})
    for node in definitions:
        if node['node_kind'] not in ('FunctionDef', 'AsyncFunctionDef'):
            continue
        query = 'def ' + node['name'] + '('
        found = hits(node['scope'], query)
        if 2 <= len(found) <= 4 and all(item[2] is not None for item in found):
            chosen.setdefault('ambiguous', {'id': 'ambiguous', 'query': query, 'scope': node['scope'], 'expected': expected(found)})
    for repository in corpus:
        scope = repository['workspace_prefix'] + '/' + repository['source_prefix']
        for file in repository['_python_files']:
            for number, line in enumerate(file['lines'], 1):
                match = re.search(r'def\s+[A-Za-z_]\w*\s*\(', line)
                if match and number not in file['headers']:
                    found = hits(scope, match.group())
                    if found and all(item[2] is None for item in found):
                        chosen.setdefault('false-positive', {'id': 'false-positive', 'query': match.group(), 'scope': scope, 'expected': expected(found)})
    missing = '__cami_offline_missing_declaration_6b7b2c__'
    if any(hits(repository['workspace_prefix'] + '/' + repository['source_prefix'], missing) for repository in corpus):
        raise ValueError('fixed no-match control unexpectedly exists')
    chosen['no-match'] = {'id': 'no-match', 'query': missing, 'scope': corpus[0]['workspace_prefix'] + '/' + corpus[0]['source_prefix'], 'expected': []}
    if nonpython:
        item = nonpython[0]
        start, end = max(1, item['line'] - 2), min(len(item['lines']), item['line'] + 2)
        chosen['non-python'] = {'id': 'non-python', 'query': item['literal'], 'scope': item['scope'],
                                'expected': [{'path': item['path'], 'start': start, 'end': end, 'kind': 'window', 'source': ''.join(item['lines'][start - 1:end])}]}
    order = list(rule['buckets'])
    plan = {'schema': 'cami-v3-source-screen-plan/1', 'rule_sha256': sha(rule_path), 'selector_sha256': sha(Path(__file__)),
            'manifest_pins': {relative: sha(ROOT / relative) for relative in rule['corpus_manifests']},
            'corpus': [{key: value for key, value in row.items() if not key.startswith('_')} for row in corpus],
            'cases': [chosen[key] for key in order if key in chosen], 'unavailable': [key for key in order if key not in chosen],
            'v3_output_observed': False, 'model_calls': 0, 'selection_seconds': time.monotonic() - began}
    save(args.out / 'plan.json', plan)
    save(args.out / 'seal.json', {'sha256': sha(args.out / 'plan.json')})
    shutil.copyfile(rule_path, args.out / 'selector-rule.json')
    shutil.copyfile(Path(__file__), args.out / 'selector.py')
    print(json.dumps({'plan': str(args.out / 'plan.json'), 'sha256': sha(args.out / 'plan.json'),
                      'buckets': [case['id'] for case in plan['cases']], 'unavailable': plan['unavailable'], 'model_calls': 0}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    freeze(parser.parse_args())
