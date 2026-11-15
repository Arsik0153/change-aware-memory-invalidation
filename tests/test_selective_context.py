import json
import subprocess
import sys

import pytest

from integrations.opencode import selective_context as context, task_session


@pytest.fixture
def work(tmp_path, monkeypatch):
    root = tmp_path / 'repo'
    (root / 'src').mkdir(parents=True)
    (root / 'tests').mkdir()
    (root / 'src/arithmetic.py').write_text('def add(a, b):\n    return a - b\n\ndef unrelated(value):\n    return value\n')
    (root / 'tests/test_arithmetic.py').write_text('def test_add():\n    assert add(2, 3) == 5\n')
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'index'))
    return root


def get(work, tmp_path, query='Fix add', **options):
    return context.retrieve(work, query, tmp_path / 'state', epoch='conversation-1', **options)


def test_direct_token_budget_and_source_provenance(work, tmp_path):
    packet, audit = get(work, tmp_path, 'Fix src/arithmetic.py add', budget=200)
    assert 'CAMI direct' in packet and 'a - b' in packet
    assert context.count(packet) <= 200
    assert audit['blocks'] and all(len(b['sha256']) == 64 for b in audit['blocks'])
    assert len({(b['path'], i) for b in audit['blocks'] for i in range(b['first'], b['last']+1)}) == sum(b['last']-b['first']+1 for b in audit['blocks'])


def test_delivery_ack_compaction_and_changed_source(work, tmp_path):
    first, a = get(work, tmp_path)
    second, _ = get(work, tmp_path)
    assert first == second  # Retrieval or a lost response is not delivery.
    context.acknowledge(tmp_path / 'state', work, 'conversation-1', a['packet_id'])
    retained, _ = get(work, tmp_path)
    assert '[unchanged;' in retained and 'a - b' not in retained
    path = work / 'src/arithmetic.py'
    path.write_text(path.read_text().replace('a - b', 'a * b'))
    changed, _ = get(work, tmp_path)
    assert 'a * b' in changed
    compacted, _ = context.retrieve(work, 'Fix add', tmp_path / 'state', epoch='after-compaction')
    assert 'a * b' in compacted
    with pytest.raises(ValueError, match='unknown packet'):
        context.acknowledge(tmp_path / 'state', work, 'after-compaction', a['packet_id'])


def test_map_miss_and_tests_have_reserved_space(work, tmp_path):
    for i in range(5):
        (work / f'src/candidate{i}.py').write_text('def ambiguous(value):\n    return value\n')
    packet, _ = get(work, tmp_path, 'ambiguous')
    assert 'CAMI map' in packet and 'return value' not in packet
    miss, _ = get(work, tmp_path, 'zzzznosuchsymbol')
    assert 'CAMI miss' in miss and 'return' not in miss
    packet, _ = get(work, tmp_path, 'Fix add arithmetic', budget=250)
    assert 'tests/test_arithmetic.py' in packet and 'assert add(2, 3) == 5' in packet


def test_worktree_isolation_and_check_invalidation(work, tmp_path):
    _, audit = get(work, tmp_path)
    context.record_check(tmp_path / 'state', work, 'conversation-1', ['pytest'], 0, audit['versions'])
    _, checked = get(work, tmp_path)
    assert len(checked['checks']) == 1
    (work / 'src/arithmetic.py').write_text('def add(a,b):\n    return 0\n')
    _, changed = get(work, tmp_path)
    assert changed['checks'] == []
    other = tmp_path / 'other'
    other.mkdir()
    subprocess.run(['git', 'init', '-q', str(other)], check=True)
    with pytest.raises(ValueError, match='another workspace'):
        context.retrieve(other, 'add', tmp_path / 'state', epoch='conversation-1')


def test_incremental_parse_matches_fresh_graph(work, tmp_path, monkeypatch):
    import cami.index
    from cami.index import IndexConfig
    from cami.product.worktree import capture
    from cami.symbol_search import _search_index
    original = cami.index.parse_module
    calls = []
    def parse(blob, name):
        calls.append(blob.path)
        return original(blob, name)
    monkeypatch.setattr(cami.index, 'parse_module', parse)
    snapshot = capture(work, None, (), tmp_path / 'index').as_snapshot()
    build = context.incremental_builder(tmp_path / 'state')
    first = build(snapshot, IndexConfig(('.',)))
    calls.clear()
    (work / 'src/arithmetic.py').write_text('def add(a, b):\n    return a + b\n')
    snapshot = capture(work, None, (), tmp_path / 'index').as_snapshot()
    updated = build(snapshot, IndexConfig(('.',)))
    assert calls == ['src/arithmetic.py']
    assert updated == _search_index(snapshot, IndexConfig(('.',)))
    assert first != updated
    for file in (tmp_path / 'state/modules').rglob('*.json'):
        file.write_text('{}')
    assert build(snapshot, IndexConfig(('.',))) == updated


def test_selective_pipeline_never_trains_solutions(work, tmp_path):
    agent = [sys.executable, '-c', "from pathlib import Path; Path('src/arithmetic.py').write_text('def add(a,b):\\n    return a+b\\n')"]
    grade = [sys.executable, '-B', '-c', "exec(open('src/arithmetic.py').read()); assert add(2,3)==5"]
    result = task_session.run(tmp_path / 'journal', work, 'Fix add', '{}', agent, grade,
                              v2_state=tmp_path / 'memory', context_mode='selective', request_coverage=True)
    assert result['quality'] == 'pass' and not result['cache_recorded'] and not result.get('method_recorded', False)
    assert not list((tmp_path / 'memory').glob('methods/*'))
    audit = json.loads((tmp_path / 'journal/context.txt.audit.json').read_text())
    assert audit['mode'] == 'direct'


def test_independent_conversations_keep_their_own_receipts(work, tmp_path):
    packet, a = context.retrieve(work, 'add', tmp_path / 'state', epoch='one')
    context.acknowledge(tmp_path / 'state', work, 'one', a['packet_id'])
    other, _ = context.retrieve(work, 'add', tmp_path / 'state', epoch='two')
    assert packet == other
    retained, _ = context.retrieve(work, 'add', tmp_path / 'state', epoch='one')
    assert 'a - b' not in retained and '[unchanged;' in retained


def test_unicode_large_line_and_small_budget(work, tmp_path):
    (work / 'src/arithmetic.py').write_text('def add(a,b):\n    return "' + '漢字' * 4000 + '"\n')
    packet, audit = get(work, tmp_path, 'add', budget=100)
    assert context.count(packet) <= 100 and audit['tokens'] <= 100


def test_changed_import_target_recomputes_cross_file_graph(work, tmp_path):
    from cami.index import IndexConfig
    from cami.product.worktree import capture
    from cami.symbol_search import _search_index
    (work / 'src/caller.py').write_text('from arithmetic import add\ndef calculate(a,b):\n    return add(a,b)\n')
    build = context.incremental_builder(tmp_path / 'state')
    config = IndexConfig(('src',))
    before = build(capture(work, None, (), tmp_path / 'index').as_snapshot(), config)
    assert any(e.target.qualname == 'add' for e in before.edges)
    (work / 'src/arithmetic.py').write_text('def renamed(a,b):\n    return a+b\n')
    snapshot = capture(work, None, (), tmp_path / 'index').as_snapshot()
    after = build(snapshot, config)
    assert after == _search_index(snapshot, config)
    assert not any(e.target.qualname == 'add' for e in after.edges)


def test_nested_workspace_does_not_silently_look_like_a_source_miss(work, tmp_path):
    with pytest.raises(ValueError, match='Git repository root'):
        context.retrieve(work / 'src', 'add', tmp_path / 'state')
