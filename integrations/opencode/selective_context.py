"""Source-only, token-bounded retrieval and explicitly acknowledged working context."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import replace
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

import tiktoken

ENCODING = tiktoken.get_encoding('o200k_base')
STOP = set('a an the to of in on for and or is be with fix implement return raise must from this that'.split())
CONFIG = {'pyproject.toml', 'setup.cfg', 'tox.ini', 'package.json', 'tsconfig.json'}


def words(text):
    text = re.sub(r'([a-z])([A-Z])', r'\1 \2', text)
    return set(re.findall(r'[^\W_]+', text.casefold())) - STOP


def physical_lines(source):
    from cami.index import _source_lines
    return [line for line in _source_lines(source) if line]


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def count(text):
    return len(ENCODING.encode(text, disallowed_special=()))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.pending-')
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        Path(name).unlink(missing_ok=True)


@contextmanager
def session(state, workspace, epoch):
    state = Path(state).resolve()
    workspace = Path(workspace).resolve()
    if state.is_relative_to(workspace) or workspace.is_relative_to(state):
        raise ValueError('context state must be outside workspace')
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (state / 'context.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = state / 'sessions' / (digest(epoch) + '.json')
        data = json.loads(path.read_text()) if path.exists() else {}
        if data and data['workspace'] != str(workspace):
            raise ValueError('context belongs to another workspace')
        if data.get('epoch') != epoch:
            data = {'schema': 1, 'workspace': str(workspace), 'epoch': epoch,
                    'seen': {}, 'pending': {}, 'checks': []}
        yield data
        write(path, data)


def acknowledge(state, workspace, epoch, packet_id):
    with session(state, workspace, epoch) as data:
        receipt = data['pending'].pop(packet_id, None)
        if receipt is None:
            raise ValueError('unknown packet in current context epoch')
        data['seen'].update(receipt)


def record_check(state, workspace, epoch, argv, returncode, versions):
    """Call after a real check; validity is tied to the observed source versions."""
    with session(state, workspace, epoch) as data:
        data['checks'].append({'argv': argv, 'returncode': returncode, 'versions': versions})
        data['checks'] = data['checks'][-20:]


def incremental_builder(state):
    from pydantic import TypeAdapter
    from cami.index import Module, build_index, _module_name, INDEX_VERSION
    from cami.product.store import index_fingerprint
    from cami.symbol_search import _local_import_edges, _edge_key
    import sys

    adapter = TypeAdapter(Module)
    cache_root = Path(state) / 'modules' / index_fingerprint()
    cache_root.mkdir(parents=True, exist_ok=True)

    def build(snapshot, config):
        cache = {}
        records = []
        misses = set()
        for blob in snapshot.blobs:
            name = _module_name(blob.path, config.source_roots)
            if not blob.path.endswith('.py') or name is None or blob.limitation:
                continue
            key = (blob.object_id, sys.version, INDEX_VERSION, blob.path, name)
            target = cache_root / (digest(json.dumps(key)) + '.json')
            try:
                raw = json.loads(target.read_text())
                if digest(raw['module']) != raw['sha256']:
                    raise ValueError('module checksum')
                module = adapter.validate_json(raw['module'])
                if module.path != blob.path or module.module_name != name:
                    raise ValueError('module identity')
                cache[key] = module
            except (OSError, ValueError, KeyError, TypeError):
                misses.add(key)
            records.append((key, target))
        index = build_index(snapshot, config, cache)
        for key, target in records:
            if key in misses:
                raw = adapter.dump_json(cache[key]).decode()
                write(target, {'module': raw, 'sha256': digest(raw)})
        return replace(index, edges=tuple(sorted(set(index.edges) | _local_import_edges(index),
                                                key=_edge_key)))
    return build


def _select(workspace, task, state, *, budget, incremental, epoch, seen, checks):
    from cami.product.store import refresh, state_base
    from cami.product.worktree import capture, repository_root
    from cami.symbol_search import _search_index

    if budget < 100:
        raise ValueError('context budget must be at least 100 tokens')
    workspace = Path(workspace).resolve()
    if repository_root(workspace) != workspace:
        raise ValueError("workspace must be the Git repository root")
    indexed = refresh(workspace, None, (), incremental_builder(state) if incremental else _search_index)
    blobs = {b.path: b for b in indexed.capture.blobs if b.content is not None}
    versions = {p: hashlib.sha256(b.content).hexdigest() for p, b in blobs.items()}
    query = words(task)
    candidates = []
    quoted = [words(value) for value in re.findall(r'`([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)`', task)
              if words(value)]
    primary_modules = []
    explicit = {p for p in blobs if p in task or Path(p).name in task}
    for module in indexed.generation.index.modules:
        path = Path(module.path)
        test_code = (any(part in {'test', 'tests', 'testing'} for part in path.parts[:-1])
                     or path.name.startswith('test_') or path.name.endswith('_test.py')
                     or path.name == 'conftest.py')
        if test_code and module.path not in explicit:
            continue  # Relevant tests receive their reserved budget after source.
        primary_modules.append(module)
        for definition in module.definitions:
            selector = f'{module.path}:{definition.node.qualname}'
            identity = words(selector)
            body = ''.join(physical_lines(module.source)[definition.start_line-1:definition.end_line])
            score = 8 * len(query & identity) + min(3, len(query & words(body)))
            if any(terms <= identity for terms in quoted):
                score += 24
            leaf = definition.node.qualname.rsplit('.', 1)[-1]
            # Even a quoted qualified name must contain the literal leaf.
            if leaf in task:
                named = (f'`{leaf}`' in task or f'`{definition.node.qualname}`' in task
                         or re.search(r'\b(?:function|method|class|symbol)\s+' + re.escape(leaf)
                                      + r'(?!\w)', task))
                if named or (len(leaf) > 2 and words(leaf)
                             and re.search(r'(?<![\w])' + re.escape(leaf) + r'(?![\w])', task)):
                    score += 20
            if module.path in explicit:
                score += 20
            if score >= 8:
                candidates.append((score, selector, module, definition))
    candidates.sort(key=lambda x: (-x[0], x[1]))
    strong = [c for c in candidates if c[0] >= max(8, candidates[0][0] * .75)] if candidates else []
    mode = 'direct' if explicit or len(strong) == 1 else 'local' if len(strong) <= 3 and strong else 'map'
    if not candidates and not explicit:
        mode = 'miss'
    header = (f'CAMI {mode}; source snapshot {indexed.capture.snapshot_id[:12]}. '
              'Excerpts may be incomplete; native reads remain available.\n')
    blocks, emitted, intervals, selected_nodes = [], {}, {}, set()
    sources = []
    audit = {'schema': 'cami-selective-context/1', 'snapshot': indexed.capture.snapshot_id,
             'cache_reused': indexed.observation.cache_reused, 'epoch': epoch,
             'mode': mode, 'budget_tokens': budget, 'tokenizer': ENCODING.name,
             'ranking': [(c[1], c[0]) for c in candidates[:20]], 'blocks': []}

    def add(path, lo, hi, role, limit=None):
        if path not in blobs:
            return
        lines = physical_lines(blobs[path].content.decode('utf-8', errors='replace'))
        lo, hi = max(1, lo), min(len(lines), hi)
        remaining = [i for i in range(lo, hi+1) if i not in intervals.get(path, set())]
        if not remaining:
            return
        # Contiguous intervals only; never join code over an undisclosed gap.
        groups = []
        for line in remaining:
            if not groups or groups[-1][-1] + 1 != line:
                groups.append([])
            groups[-1].append(line)
        for group in groups:
            first, last = group[0], group[-1]
            text = ''.join(lines[first-1:last])
            key = f'{path}:{first}-{last}'
            version = digest(text)
            known = seen.get(key) == version
            prefix = f'{role} {key}\n'
            block = prefix + ('[unchanged; retained in this context epoch]\n' if known else text + '\n')
            cap = budget if limit is None else limit
            if count(header + ''.join(blocks) + block) > cap:
                if first < last:
                    center = max(group, key=lambda i: len(query & words(lines[i-1])))
                    start, end = max(first, center-4), min(last, center+8)
                    if (start, end) != (first, last):
                        add(path, start, end, 'partial ' + role, limit)
                continue
            blocks.append(block)
            intervals.setdefault(path, set()).update(group)
            emitted[key] = version
            audit['blocks'].append({'path': path, 'first': first, 'last': last,
                                    'sha256': versions[path], 'fragment_sha256': version,
                                    'retained': known, 'role': role})
            if not known:
                sources.append({'path': path, 'first': first, 'last': last, 'text': text,
                                'rendered': block, 'sha256': versions[path]})

    if mode == 'map':
        for _, selector, _, definition in candidates[:8]:
            line = f'{selector}:{definition.start_line}-{definition.end_line}\n'
            if count(header + ''.join(blocks) + line) <= budget:
                blocks.append(line)
    else:
        for path in sorted(explicit):
            full_text = blobs[path].content.decode('utf-8', errors='replace')
            line_count = len(physical_lines(full_text))
            full_block = f'file {path}:1-{line_count}\n{full_text}\n'
            fits = count(header + ''.join(blocks) + full_block) <= int(budget*.70)
            if fits or not any(c[2].path == path for c in candidates):
                add(path, 1, 1000000, 'file', int(budget*.70))
        for _, _, module, definition in strong[:3]:
            add(module.path, definition.start_line, definition.end_line, 'source', int(budget*.70))
            selected_nodes.add(definition.node)
        # Reserve space for relevant tests/config before graph neighbors.
        names = set().union(*(words(n.qualname or '') for n in selected_nodes))
        test_limit = min(int(budget*.90), count(header + ''.join(blocks)) + int(budget*.20))
        for path in sorted(blobs):
            if 'test' not in path and Path(path).name not in CONFIG:
                continue
            lines = physical_lines(blobs[path].content.decode('utf-8', errors='replace'))
            hits = [(len(query & words(line)) + 2 * len(names & words(line)), i)
                    for i, line in enumerate(lines)]
            if hits and max(hits)[0] >= 2:
                _, i = max(hits)
                add(path, i-3, i+10, 'test/config', test_limit)
        neighbors = {e.target for e in indexed.generation.index.edges if e.source in selected_nodes}
        neighbors.update(e.source for e in indexed.generation.index.edges if e.target in selected_nodes)
        for module in primary_modules:
            for definition in module.definitions:
                if definition.node in neighbors - selected_nodes:
                    add(module.path, definition.start_line, definition.end_line, 'dependency')
        # The static graph intentionally leaves dynamic method calls unresolved.
        # A nearby sibling is positional context, never a claimed dependency.
        for _, _, module, definition in strong[:3]:
            owner = definition.node.qualname.rpartition('.')[0]
            nearby = []
            for other in module.definitions:
                if other.node in selected_nodes or other.node.qualname.rpartition('.')[0] != owner:
                    continue
                gap = max(other.start_line - definition.end_line, definition.start_line - other.end_line)
                if 0 < gap <= 20:
                    nearby.append((gap, other.start_line < definition.start_line, other.start_line, other))
            if nearby:
                other = min(nearby)[-1]
                add(module.path, other.start_line, other.end_line, 'adjacent source')
    packet = header + ''.join(blocks)
    if not blocks:
        packet += ('No confident source match. Search with native tools.\n' if mode == 'miss'
                   else 'No excerpt fits the budget. Read source with native tools.\n')
    current = capture(workspace, None, (), state_base())
    if current.snapshot_id != indexed.capture.snapshot_id or current.base_commit != indexed.capture.base_commit:
        raise ValueError('context inputs changed')
    packet_id = digest(packet)
    audit.update(packet_id=packet_id, tokens=count(packet), versions=versions,
                 checks=[c for c in checks if versions == c['versions']])
    return packet, audit, sources, emitted


def select_source(workspace, task, state, *, budget=1800, incremental=True):
    """Full source for request-local composition; no delivery ledger or acknowledgement."""
    workspace, state = Path(workspace).resolve(), Path(state).resolve()
    if state.is_relative_to(workspace) or workspace.is_relative_to(state):
        raise ValueError('context state must be outside workspace')
    packet, audit, sources, _ = _select(workspace, task, state, budget=budget,
                                      incremental=incremental, epoch=None, seen={}, checks=[])
    return {'schema': 'cami-full-selection/1', 'packet': packet, 'snapshot': audit['snapshot'],
            'sources': sources, 'mode': audit['mode'], 'audit': audit}


def retrieve(workspace, task, state, *, budget=1800, epoch=None, incremental=True):
    if epoch is None:
        import uuid
        epoch = uuid.uuid4().hex
    with session(state, workspace, epoch) as memory:
        packet, audit, _, emitted = _select(workspace, task, state, budget=budget,
                                           incremental=incremental, epoch=epoch,
                                           seen=memory['seen'], checks=memory['checks'])
        # Dispatch is not delivery; a lost response must be safe to request again.
        memory['pending'][audit['packet_id']] = emitted
        memory['pending'] = dict(list(memory['pending'].items())[-32:])
        return packet, audit


def prepare(workspace, task, state, output, **options):
    import subprocess
    import sys
    env = {**os.environ, 'XDG_STATE_HOME': str(Path(state) / 'selective-index'),
           'PYTHONDONTWRITEBYTECODE': '1'}
    result = subprocess.run([sys.executable, str(Path(__file__).resolve()), 'get',
                             '--workspace', str(workspace), '--state', str(state),
                             '--output', str(output), '--options', json.dumps(options)],
                            input=task, text=True, capture_output=True, env=env, timeout=180)
    if result.returncode:
        raise ValueError('selective context failed: ' + result.stderr[-2000:])
    return Path(output).read_text()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['get', 'ack', 'reset'])
    parser.add_argument('--workspace', required=True, type=Path)
    parser.add_argument('--state', required=True, type=Path)
    parser.add_argument('--epoch')
    parser.add_argument('--packet-id')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--options', default='{}')
    args = parser.parse_args()
    if args.action == 'ack':
        if not args.epoch or not args.packet_id:
            parser.error('ack requires --epoch and --packet-id')
        acknowledge(args.state, args.workspace, args.epoch, args.packet_id)
    elif args.action == 'reset':
        if not args.epoch:
            parser.error('reset requires a new --epoch')
        with session(args.state, args.workspace, args.epoch) as data:
            data.update(seen={}, pending={}, checks=[])
    else:
        import sys
        os.environ['XDG_STATE_HOME'] = str(args.state / 'selective-index')
        options = json.loads(args.options)
        if args.epoch:
            options['epoch'] = args.epoch
        packet, audit = retrieve(args.workspace, sys.stdin.read(), args.state, **options)
        if args.output:
            args.output.write_text(packet)
            write(args.output.with_suffix(args.output.suffix + '.audit.json'), audit)
        print(packet, end='')


if __name__ == '__main__':
    main()
