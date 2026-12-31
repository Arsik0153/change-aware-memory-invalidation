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


def test_scoring_splits_each_module_with_definitions_once(work, tmp_path, monkeypatch):
    fields = ''.join(f'def field_{i}():\n    return {i}\n' for i in range(4))
    (work / 'src/fields.py').write_text(fields)
    (work / 'src/constants.py').write_text('DEFAULT = 42\n')
    split = context.physical_lines
    calls = []

    def track(source):
        calls.append(source)
        return split(source)

    monkeypatch.setattr(context, 'physical_lines', track)
    result = context.select_source(work, 'field', tmp_path / 'state')
    # A map renders no excerpts, isolating the splits used for scoring.
    assert result['mode'] == 'map'
    assert sorted(calls) == sorted([fields, (work / 'src/arithmetic.py').read_text()])


def test_scoring_includes_trailing_comments_on_physical_lines(work, tmp_path):
    first = 'def field_one():\r\n    return "one\u2028two\fthree"\r'
    second = 'def field_two():\n    return 2  # urgent'
    (work / 'src/arithmetic.py').write_bytes((first + second).encode())
    result = context.select_source(work, 'field urgent', tmp_path / 'state')
    assert result['audit']['ranking'] == [
        ('src/arithmetic.py:field_two', 10),
        ('src/arithmetic.py:field_one', 9),
    ]
    assert [s['text'] for s in result['sources']] == [second, first]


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


@pytest.mark.parametrize('mode', ['selective', 'native'])
def test_selective_pipeline_never_trains_solutions(work, tmp_path, mode):
    agent = [sys.executable, '-c', "from pathlib import Path; Path('src/arithmetic.py').write_text('def add(a,b):\\n    return a+b\\n')"]
    grade = [sys.executable, '-B', '-c', "exec(open('src/arithmetic.py').read()); assert add(2,3)==5"]
    result = task_session.run(tmp_path / 'journal', work, 'Fix add', '{}', agent, grade,
                              v2_state=tmp_path / 'memory', context_mode=mode, request_coverage=True)
    assert result['quality'] == 'pass' and not result['cache_recorded'] and not result.get('method_recorded', False)
    assert not list((tmp_path / 'memory').glob('methods/*'))
    if mode == 'selective':
        audit = json.loads((tmp_path / 'journal/context.txt.audit.json').read_text())
        assert audit['mode'] == 'direct'
    else:
        assert not (tmp_path / 'journal/context.txt').exists()


def test_request_local_selection_always_returns_full_source(work, tmp_path):
    from integrations.opencode.context_builder import handle
    _, receipt = get(work, tmp_path)
    context.acknowledge(tmp_path / 'state', work, 'conversation-1', receipt['packet_id'])
    value = handle({'workspace': str(work), 'state': str(tmp_path / 'state'), 'task': 'Fix add'})
    assert value['schema'] == 'cami-full-selection/1'
    assert 'a - b' in value['packet'] and '[unchanged;' not in value['packet']
    assert all(s['text'] in s['rendered'] and s['rendered'] in value['packet'] for s in value['sources'])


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


def test_unicode_separator_inside_literal_does_not_hide_definition_suffix(work, tmp_path):
    source='def add(a,b):\n    marker = "one\u2028two"\n    return a - b\n'
    (work/'src/arithmetic.py').write_text(source)
    packet,audit=get(work,tmp_path,'Fix add')
    assert 'return a - b' in packet
    block=next(b for b in audit['blocks'] if b['path']=='src/arithmetic.py')
    assert block['first']==1 and block['last']==3


def test_common_article_does_not_turn_source_query_into_noisy_map(work, tmp_path):
    (work/'src/arithmetic.py').write_text('def get_help_option_names():\n    return ["--help"]\n')
    for i in range(8):
        (work/f'src/noise{i}.py').write_text('def a():\n    return "context"\n')
    packet, audit = get(work, tmp_path, 'help option names with a fresh context')
    assert audit['mode'] == 'direct' and 'return ["--help"]' in packet


def test_test_definitions_cannot_crowd_out_primary_source(work, tmp_path):
    (work/'src/arithmetic.py').write_text('def get_help_option_names():\n    return ["--help"]\n')
    for i in range(8):
        (work/f'tests/test_option{i}.py').write_text('def test_help_option_names():\n    assert True\n')
    packet, audit = get(work, tmp_path, 'Fix help option names; run visible tests')
    assert audit['mode'] == 'direct' and 'return ["--help"]' in packet
    explicit, selected = get(work, tmp_path, 'Fix tests/test_option0.py')
    assert 'test_help_option_names' in explicit
    assert any(b['path'] == 'tests/test_option0.py' for b in selected['blocks'])


@pytest.mark.parametrize('query', ['Read `a`', 'Read function a'])
def test_explicit_short_symbol_is_still_retrievable(work, tmp_path, query):
    (work/'src/short.py').write_text('def a():\n    return "explicit-short-symbol"\n')
    packet, audit = get(work, tmp_path, query)
    assert audit['mode'] == 'direct' and 'explicit-short-symbol' in packet


def test_quoted_identifier_outweighs_incidental_plain_words(work, tmp_path):
    (work/'src/arithmetic.py').write_text('def get_help_option_names(ctx):\n    return ctx.help_option_names\n')
    for name in ['option', 'help', 'generated', 'eagerness']:
        (work/f'src/{name}.py').write_text(f'def {name}():\n    return None\n')
    packet, audit = get(work, tmp_path, 'Fix eagerness of help option generated by `help_option_names`')
    assert audit['mode'] == 'direct' and 'return ctx.help_option_names' in packet


def test_source_callers_can_explain_the_selected_definition(work, tmp_path):
    (work/'src/arithmetic.py').write_text('def normalize(value):\n    return value\n\ndef handle(value):\n    return normalize(value)\n')
    packet, audit = get(work, tmp_path, 'Fix normalize')
    assert 'def handle(value)' in packet
    assert any(b['role'] == 'dependency' and b['first'] == 4 for b in audit['blocks'])


def test_unused_primary_budget_remains_available_for_source_neighbors(work, tmp_path):
    caller = 'def handle(value):\n    important_source_note = "caller setup"\n'
    caller += ''.join(f'    local_value_{i} = value + {i}\n' for i in range(35))
    caller += '    return normalize(value)\n'
    (work/'src/arithmetic.py').write_text('def normalize(value):\n    return value\n\n' + caller)
    for i in range(16):
        test = f'def test_normalize_{i}():\n    result = normalize("VALUE")\n'
        test += ''.join(f'    another_local_value_{j} = "long test-only filler"\n' for j in range(12))
        (work/f'tests/test_normalize_{i}.py').write_text(test)
    packet, audit = get(work, tmp_path, 'Fix normalize')
    assert 'important_source_note' in packet and 'return normalize(value)' in packet
    assert context.count(packet) <= 1800
    assert any(b['role'] == 'test/config' for b in audit['blocks'])


def test_unresolved_method_calls_get_labeled_positional_context(work, tmp_path):
    source = ('class Options:\n    def get_help_option_names(self):\n'
              '        return self.help_option_names\n\n'
              '    def build_help_option(self):\n'
              '        return make_help_option(self.get_help_option_names())\n')
    (work/'src/arithmetic.py').write_text(source)
    packet, audit = get(work, tmp_path, 'Fix `help_option_names`')
    assert 'make_help_option(self.get_help_option_names())' in packet
    assert any(b['role'] == 'adjacent source' and b['first'] == 5 for b in audit['blocks'])


def test_explicit_small_file_includes_its_imports_constants_and_decorators(work, tmp_path):
    source = 'from functools import lru_cache\nOFFSET = 7\n\n@lru_cache()\ndef add(a,b):\n    return a+b+OFFSET\n'
    (work/'src/arithmetic.py').write_text(source)
    packet, audit = get(work, tmp_path, 'Read src/arithmetic.py')
    assert source in packet
    assert any(b['role'] == 'file' and b['first'] == 1 for b in audit['blocks'])
