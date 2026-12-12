"""Read-only independent accounting/integrity audit; no model calls."""
import hashlib
import json
import os
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'runs/rust-tools-retention-completion-20261210-v2'
REPORT = ROOT / 'reports/rust-tools-retention-completion-20261210-v2'


def load(path):
    return json.loads(path.read_text())


def sha(path):
    data = os.readlink(path).encode() if path.is_symlink() else path.read_bytes()
    return hashlib.sha256(data).hexdigest()


protocol = load(REPORT / 'protocol.json')
receipt = load(REPORT / 'receipt.json')
plan = load(REPORT / 'episode.json')
for path, expected in receipt['artifact_pins'].items():
    assert sha(ROOT / path) == expected, path
archive = ROOT / receipt['evidence_archive']['path']
assert sha(archive) == receipt['evidence_archive']['sha256']
with tarfile.open(archive) as stream:
    members = {
        member.name: hashlib.sha256(member.linkname.encode() if member.issym()
                                   else stream.extractfile(member).read()).hexdigest()
        for member in stream if member.isfile() or member.issym()
    }
assert members == receipt['artifact_pins']
for path, expected in protocol['retention_runtime']['file_pins'].items():
    assert sha(Path(path)) == expected, path
for path, expected in protocol['source_pins'].items():
    assert sha(ROOT / path) == expected, path
old = load(ROOT / 'runs/rust-tools-retention-episode-20261210-v1/sealed/protocol.json')
for key in ('configurations', 'retention_runtime', 'tasks'):
    assert protocol[key] == old[key], key
assert plan['turns'] == load(ROOT / 'reports/rust-tools-retention-20261210-v1/episode.json')['turns']
result = {'artifact_pins_verified': len(members), 'runtime_and_source_pins_match': True,
          'v1_v2_configs_runtime_tasks_prompts_identical': True, 'arms': {}}
for arm in ('native', 'rust'):
    folder = BASE / arm / 'attempt'
    messages = load(folder / 'evidence/messages.json')
    assistants = [m for m in messages if m['type'] == 'assistant']
    actual = load(folder / 'result.json')
    assert len({m['id'] for m in messages}) == len(messages)
    parts = {k: sum(m['tokens'][k] for m in assistants) for k in ('input', 'output', 'reasoning')}
    parts['cache'] = {k: sum(m['tokens']['cache'][k] for m in assistants) for k in ('read', 'write')}
    total = sum(parts[k] for k in ('input', 'output', 'reasoning')) + sum(parts['cache'].values())
    assert parts == load(folder / 'evidence/session.json')['tokens'] == actual['session_tokens']
    assert total == actual['observed_tokens']
    assert [m['text'] for m in messages if m['type'] == 'user'] == [t['prompt'] for t in plan['turns']]
    stages = []
    for index in (1, 2, 3):
        stage = folder / 'episode' / str(index)
        prefix = load(stage / 'evidence/messages.json')
        assert prefix == messages[:len(prefix)]
        if index < 3:
            assert 'max_line_length' not in json.dumps(prefix)
        capture = load(stage / 'capture.json')
        assert capture['status'] == 'captured' and capture['pause_confirmed'] and capture['unpause_confirmed']
        for path, metadata in capture['inventory'].items():
            assert sha(stage / 'source' / path) == metadata['sha256'], path
        process = load(stage / 'grade-process.json')
        grade = json.loads(process['stdout'])
        assert process['returncode'] == 0 and grade['quality']
        stages.append(grade['acceptance_checks_executed'])
    result['arms'][arm] = {'observed_tokens': total, 'assistant_count': len(assistants),
                          'stage_assertions': stages, 'snapshot_hashes_match': True}
print(json.dumps(result, indent=2))
