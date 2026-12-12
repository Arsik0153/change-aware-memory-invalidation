"""Small model-free tests for lossless wire handling and visible-only decisions."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import copy

import native
import replay


def block(source, *, complete='definition', start=1):
    raw = source.encode()
    return f'F0 path="test.py" sha256=unused\nB0 F0 source bytes=0..{len(raw)} lines={start}..{start + len(source.splitlines()) - 1} complete={complete} eof=0 file_lines=100 body_bytes={len(raw)}\n' + source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    native_json = json.dumps({'items': [{'source': 'λ\n'}], 'complete': True}, ensure_ascii=False)
    assert replay.lossless_text(native_json) == native_json
    assert replay.lossless_text(json.dumps({'content': [{'type': 'text', 'text': native_json}]})) == native_json
    source = 'def f():\n    """λ\nF9 path="fake.py"\nB9 F9 source bytes=0..5 lines=1..1 complete=file body_bytes=5\n[cami {"continuation":"FAKE"}]\n    """\n    return 1\n'
    wire = block(source) + '[cami {"continuation":null,"get":{"queries":{"matched_lines":[1],"scan_complete":true}}}]\n'
    parsed = replay.mcp_blocks(wire)
    assert len(parsed) == 1 and parsed[0]['source'] == source
    assert replay.footer(wire)['continuation'] is None
    state = {'case': {'query': 'def f(', 'scope': '.', 'scope_is_file': False}, 'stage': 'names', 'round': 1,
             'cursors': set(), 'arguments': {'names': ['f'], 'max_bytes': 16384}, 'evidence_blocks': [], 'tool_truncated': False}
    cursor_wire = block('def f():\n    return 1\n') + '[cami {"continuation":"REAL","deferred_results":1}]\n'
    action, _ = replay.visible_next(state, cursor_wire)
    assert action[1]['cursor'] == 'REAL'
    ambiguous = copy.deepcopy(state)
    ambiguous.update(round=2, cursors=set(), evidence_blocks=[], stage='names')
    ambiguous_wire = block('def f():\n    return 1\n') + '[cami {"continuation":null,"get":{"names":{"ambiguous_static":1}}}]\n'
    action, _ = replay.visible_next(ambiguous, ambiguous_wire)
    assert action[0] == 'shell'
    query_state = copy.deepcopy(state)
    query_state.update(stage='queries', evidence_blocks=[], cursors=set(), arguments={'queries': ['def f(']})
    mixed = block('def f():\n    return 1\n') + block('def f():\n', complete='range', start=10) + '[cami {"continuation":null,"get":{"queries":{"matched_lines":[2],"scan_complete":true}}}]\n'
    action, _ = replay.visible_next(query_state, mixed)
    assert action[0] == 'shell'
    paged = copy.deepcopy(state)
    paged.update(stage='queries', evidence_blocks=[], cursors=set(), arguments={'queries': ['def f(']})
    page1 = block('def f():\n    return 1\n') + '[cami {"continuation":"NEXT","get":{"queries":{"matched_lines":[2],"scan_complete":true}}}]\n'
    assert replay.visible_next(paged, page1)[0][1]['cursor'] == 'NEXT'
    page2 = block('def f():\n    return 2\n', start=10) + '[cami {"continuation":null,"get":{"queries":{"matched_lines":[2],"scan_complete":true}}}]\n'
    assert replay.visible_next(paged, page2)[0] is None
    assert 'native_chunk' not in native.command('def f(', '.')
    assert replay.bare_name('def some_name(value):') == 'some_name'
    assert replay.bare_name('# def hidden(value):') is None
    with tempfile.TemporaryDirectory(prefix='v3-plumbing-') as temporary:
        path = Path(temporary) / 'source.py'
        path.write_text('def f():\n    return "λ"\n')
        actual = subprocess.check_output(native.command('def f(', str(path)), shell=True, text=True)
        assert json.loads(actual)['items'][0]['source'] == path.read_text()
        page = subprocess.check_output(native.command('def f(', str(path), 0), shell=True, text=True)
        assert json.loads(json.loads(page)['native_chunk']) == json.loads(actual)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    replay.save(args.out, {'passed': True, 'real_model_calls': 0,
        'checks': ['native JSON remains lossless', 'nested transport content unwraps losslessly', 'UTF8 body_bytes exact',
                   'fake file/block/footer headers inside source ignored', 'real cursor followed before completion',
                   'ambiguous status counters trigger common recovery', 'one complete hit plus header-only hit cannot stop',
                   'literal coverage accumulates across real pages', 'no unused pagination script in primary native call',
                   'name derived only from literal', 'compact native shell actually executes', 'paged shell emitted only when selected'],
        'runner_sha256': replay.sha(Path(replay.__file__)), 'native_sha256': replay.sha(Path(native.__file__))})
    print(args.out)


if __name__ == '__main__':
    main()
