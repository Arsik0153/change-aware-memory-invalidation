import json
import sqlite3

from scripts.selective_context.audit_journals import audit


def test_audit_uses_final_observation_and_counts_tool_content_once(tmp_path):
    journal = tmp_path / 'one'
    journal.mkdir()
    (journal / 'context.txt').write_text('definition src/a.py:1-2 sha256=' + 'a'*64 + '\ndef f():\n    pass\n')
    db = sqlite3.connect(journal / 'events.sqlite')
    db.execute('create table events(seq integer primary key,time_ns integer,kind text,data text)')
    def emit(message):
        db.execute('insert into events(time_ns,kind,data) values(?,?,?)', (1, 'response', json.dumps({'line': json.dumps(message)})))
    emit({'type': 'assistant_observation', 'id': 'a', 'message': {'content': [{'type': 'tool', 'name': 'read', 'state': {'input': ''}}]}})
    text = 'Read file src/a.py, lines 1-2\n1: def f():\n2:     pass'
    part = {'type': 'tool', 'name': 'read', 'state': {'input': {'path': 'src/a.py'}, 'content': [{'type': 'text', 'text': text}]}}
    emit({'type': 'assistant_observation', 'id': 'a', 'message': {'content': [part]}})
    emit({'type': 'assistant_observation', 'id': 'b', 'message': {'content': [part]}})
    db.commit()
    db.close()
    row = audit(tmp_path)['rows'][0]
    assert row['read_requests'] == 2
    assert row['repeated_identical_reads'] == 1
    assert row['tool_output_chars'] == 2 * len(text)
    assert row['native_reads_fully_covered_by_initial_packet'] == 2
