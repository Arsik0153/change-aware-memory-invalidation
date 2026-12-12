"""Post-run only: independent source bytes/AST oracle never steers replay."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import sys
import time
import replay


def merge(intervals):
    result = []
    for start, end in sorted(intervals):
        if result and start <= result[-1][1]:
            result[-1][1] = max(result[-1][1], end)
        else:
            result.append([start, end])
    return result


def span(raw, start, end):
    lines = raw.splitlines(keepends=True)
    return sum(map(len, lines[:start - 1])), sum(map(len, lines[:end]))


def sources(texts):
    rows, chunks, no_match = [], '', False
    for text in texts:
        try:
            value = json.loads(text)
        except ValueError:
            value = None
        if isinstance(value, dict) and 'native_chunk' in value:
            chunks += value['native_chunk']
            if value.get('complete') is True:
                try:
                    value = json.loads(chunks)
                except ValueError:
                    value = None
                chunks = ''
        if isinstance(value, dict) and 'items' in value:
            no_match |= value.get('complete') is True and value['items'] == []
            rows.extend({**row, 'format': 'native-json'} for row in value['items'])
            continue
        rows.extend({**row, 'format': 'mcp'} for row in replay.mcp_blocks(text) if row['source'] or row['complete'] != 'false')
        query = replay.footer(text).get('get', {}).get('queries', {})
        no_match |= query.get('scan_complete') is True and query.get('matched_lines') == [0]
        headers = list(re.finditer(r'(?m)^Read file (.+?), lines (\d+)-(\d+)[^\n]*\n', text))
        for index, header in enumerate(headers):
            body = text[header.end():headers[index + 1].start() if index + 1 < len(headers) else len(text)]
            numbered = [(int(m.group(1)), m.group(2)) for m in re.finditer(r'(?m)^(\d+): ?(.*)$', body)]
            if numbered:
                rows.append({'format': 'native-lines', 'path': header.group(1), 'start': numbered[0][0], 'end': numbered[-1][0], 'numbered': numbered})
    return rows, no_match


def assess(texts, case, workspace, originals=()):
    def original_path(relative):
        return next((Path(c['fixture']) / relative[len(c['workspace_prefix']) + 1:] for c in originals if relative.startswith(c['workspace_prefix'] + '/')), workspace / relative)
    claimed, no_match = sources(texts)
    coverage, errors, ast_ranges = {}, [], {}
    for row in claimed:
        relative = str(row.get('path', '')).removeprefix('/workspace/')
        path = (workspace / relative).resolve()
        if not path.is_relative_to(workspace.resolve()) or not path.is_file():
            errors.append('unknown/outside source path')
            continue
        raw = original_path(relative).read_bytes()
        lines = raw.decode('utf-8').splitlines()
        try:
            start, end = int(row['start']), int(row['end'])
            if not 1 <= start <= end <= len(lines):
                raise ValueError('invalid line range')
            left, right = span(raw, start, end)
            if row['format'] == 'native-lines':
                for number, line in row['numbered']:
                    if not 1 <= number <= len(lines) or line != lines[number - 1]:
                        raise ValueError('native line presentation differs from source')
                    coverage.setdefault(relative, []).append(span(raw, number, number))
                continue
            elif row['format'] == 'native-json':
                if row['source'].encode() != raw[left:right]:
                    raise ValueError('native source differs from original bytes')
            else:
                left, right = row['byte_start'], row['byte_end']
                if row.get('file_sha256') != hashlib.sha256(raw).hexdigest():
                    raise ValueError('MCP file SHA differs from immutable original bytes')
                if row['source'].encode() != raw[left:right]:
                    raise ValueError('MCP source differs from claimed original bytes')
                if raw[:left].count(b'\n') + 1 != start or raw[:max(left, right - 1)].count(b'\n') + 1 != end:
                    raise ValueError('MCP byte and line ranges disagree')
                if row['complete'] == 'file' and (left != 0 or right != len(raw)):
                    raise ValueError('false complete-file claim')
            if row.get('kind') == 'definition' or row.get('complete') == 'definition':
                if relative not in ast_ranges:
                    tree = ast.parse(raw.decode('utf-8'))
                    ast_ranges[relative] = {(min([n.lineno] + [d.lineno for d in n.decorator_list]), n.end_lineno) for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
                if (start, end) not in ast_ranges[relative]:
                    raise ValueError('false complete-definition span')
            coverage.setdefault(relative, []).append((left, right))
        except (ValueError, KeyError, SyntaxError, UnicodeError) as error:
            errors.append(str(error))
    coverage = {path: merge(intervals) for path, intervals in coverage.items()}
    needed, missing = {}, []
    for expected in case['expected']:
        raw = original_path(expected['path']).read_bytes()
        left, right = span(raw, expected['start'], expected['end'])
        if raw[left:right].decode('utf-8') != expected['source']:
            raise ValueError('frozen expected source differs from immutable original fixture')
        while right > left and raw[right - 1:right] in (b'\n', b'\r'):
            right -= 1
        needed.setdefault(expected['path'], []).append((left, right))
        if not any(a <= left and b >= right for a, b in coverage.get(expected['path'], [])):
            missing.append({'path': expected['path'], 'start': expected['start'], 'end': expected['end']})
    delivered = sum(b - a for intervals in coverage.values() for a, b in intervals)
    required = sum(b - a for intervals in needed.values() for a, b in merge(intervals))
    correct = not errors and not missing and (bool(case['expected']) or no_match)
    return {'correct': correct, 'source_retrieval_success': bool(case['expected']) and correct, 'explicit_no_match': no_match,
            'missing_required_spans': missing, 'metadata_errors': errors, 'claimed_source_blocks': len(claimed),
            'verified_source_bytes': delivered, 'required_source_bytes': required, 'extra_source_bytes': max(0, delivered - required)}


def analyze(args):
    began = time.monotonic()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import controlled
    import tiktoken
    spec = json.loads((args.run / 'specification.json').read_text())
    if replay.sha(args.plan) != spec['plan_sha256']:
        raise ValueError('oracle plan binding changed')
    plan = json.loads(args.plan.read_text())
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import real_cases
    for corpus in plan['corpus']:
        if real_cases.inventory(args.run / 'workspace' / corpus['workspace_prefix'], corpus['symlinks']) != corpus['inventory']:
            raise ValueError('copied corpus drift; oracle refuses current workspace as authority')
    expected = {case['id']: case for case in plan['cases']}
    evidence = args.run / 'evidence'
    rows = json.loads((evidence / 'rows.json').read_text())
    wire_by_arm = {arm: [] for arm in ('native', 'v2', 'v3')}
    for row in rows:
        folder = evidence / (row['route'] + '-' + row['case'])
        outputs = json.loads((folder / 'outputs.json').read_text())[1:]
        row['first_response'] = assess(outputs[:1], expected[row['case']], args.run / 'workspace', plan['corpus'])
        row['final_response'] = assess(outputs, expected[row['case']], args.run / 'workspace', plan['corpus'])
        bodies = json.loads((folder / 'wire.json').read_text())
        raw = json.loads((folder / 'raw-wire.json').read_text())
        row['counts'] = controlled.tokenize_requests(bodies, raw)
        wire_by_arm[row['arm']].extend(raw)
        row['generated_call_tokens_proxy_once'] = len(tiktoken.get_encoding('o200k_base').encode(controlled.canonical(json.loads((folder / 'generated-calls.json').read_text())), disallowed_special=()))
        row['fallback_rounds'] = sum(d['stage'] in ('fallback', 'native-page', 'files') for d in row['visible_decisions'][:-1])
        intervals = sorted((p['time']['ran'], p['time']['completed']) for m in json.loads((folder / 'messages.json').read_text()) for p in m.get('content', []) if p.get('type') == 'tool' and all(k in p.get('time', {}) for k in ('ran', 'completed')))
        row['tool_union_seconds'] = sum(b - a for a, b in merge(intervals)) / 1000
        row['tool_sum_seconds'] = sum(b - a for a, b in intervals) / 1000
        row['synthetic_round_seconds'] = [(b['received_ns'] - a['received_ns']) / 1e9 for a, b in zip(row['timeline'], row['timeline'][1:])]
    captures = {}
    for arm, raw in wire_by_arm.items():
        records = [json.loads(line) for line in (evidence / (arm + '-counts.jsonl')).read_text().splitlines()]
        captures[arm] = {'hook_invocations': len(records), 'received_requests': len(raw),
            'digest_sequence_matches': [record['raw_body_sha256'] for record in records] == [hashlib.sha256(body.encode()).hexdigest() for body in raw]}
    result = {'schema': 'cami-v3-source-screen-results/1', 'rows': rows, 'capture_proof': captures, 'real_model_calls': 0,
        'real_credentials_read': False, 'provider_billed_tokens': None, 'actual_tool_attributable_provider_tokens': None,
        'efficacy_claim_allowed': False, 'oracle_seconds': time.monotonic() - began,
        'oracle_scope': 'post-run source bytes/ranges/AST claims only; never used in replay decisions'}
    replay.save(args.run / 'analysis.json', result)
    print(json.dumps({'analysis': str(args.run / 'analysis.json'), 'rows': len(rows), 'correct': sum(row['final_response']['correct'] for row in rows), 'model_calls': 0}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--run', type=Path, required=True)
    analyze(parser.parse_args())
