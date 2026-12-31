from pathlib import Path

import pytest

from cami import engine, inputs
from cami.artifacts import file_hash, read_json, read_jsonl, write_bytes, write_json, write_jsonl
from cami.demo import create_fixture
from cami.errors import IncompleteError, InputError


@pytest.fixture
def shared(tmp_path):
    config = create_fixture(tmp_path / "fixture").parent / "keep_all.json"
    receipts = config.parent / "parent_receipts.jsonl"
    return config, receipts, read_jsonl(receipts)


def test_shared_and_distinct_evidence(shared, monkeypatch, tmp_path):
    config, receipts, rows = shared
    sources = [config.parent / name for name in ("a", "b", "empty")]
    for path, data in zip(sources, (b"\x00\xff", b"\x00\xff", b""), strict=True):
        path.write_bytes(data)
    for row, i in zip(rows, (0, 1, 0, 2, 1), strict=True):
        row.update(evidence_path=sources[i].name, evidence_sha256=file_hash(sources[i]),
                   annotation_minutes=None)
    write_jsonl(receipts, rows)

    checks, reads, writes = [], [], []
    read_bytes = Path.read_bytes

    def checked_hash(path):
        checks.append(path)
        return file_hash(path)

    def read(path):
        if path in sources:
            reads.append(path)
        return read_bytes(path)

    def preflight(path):
        result = inputs.check_inputs(path)
        monkeypatch.setattr(Path, "read_bytes", read)
        return result

    def write(path, data):
        if path.parent.name == "parent":
            writes.append(path.name)
        write_bytes(path, data)

    monkeypatch.setattr(inputs, "file_hash", checked_hash)
    monkeypatch.setattr(engine, "check_inputs", preflight)
    monkeypatch.setattr(engine, "write_bytes", write)
    output = tmp_path / "run"
    manifest = engine.run_experiment(config, output)
    assert checks == reads == sources
    assert writes == [rows[0]["evidence_sha256"], rows[3]["evidence_sha256"]]
    assert (output / receipts.name).read_bytes() == receipts.read_bytes()
    for row in rows:
        sha = row["evidence_sha256"]
        assert manifest["input_hashes"]["parent_evidence/" + row["claim_id"]] == sha
        assert manifest["artifact_hashes"]["evidence/parent/" + sha] == sha
        assert file_hash(output / "evidence" / "parent" / sha) == sha


@pytest.mark.parametrize("change, message", [
    ({"evidence_sha256": "0" * 64}, "parent evidence hash mismatch"),
    ({"evidence_path": "different"}, "parent evidence hash mismatch"),
    ({"origin_commit": "0" * 40}, "parent receipt revision mismatch"),
    ({"confirmation_type": "synthetic_manual"}, "require independent confirmation"),
])
def test_later_receipt_still_checked(shared, change, message):
    config, receipts, rows = shared
    write_json(config, read_json(config) | {"dataset_kind": "real"})
    (config.parent / "different").write_bytes(b"wrong evidence")
    for row in rows:
        row["confirmation_type"] = "human_review"
    rows[-1].update(change)
    write_jsonl(receipts, rows)
    with pytest.raises(InputError, match=message):
        inputs.check_inputs(config)


@pytest.mark.parametrize("second_path", [False, True])
def test_copy_rechecks_each_source_after_preflight(shared, tmp_path, monkeypatch, second_path):
    config, receipts, rows = shared
    source = config.parent / rows[0]["evidence_path"]
    if second_path:
        other = config.parent / "other"
        other.write_bytes(source.read_bytes())
        rows[-1]["evidence_path"] = other.name
        write_jsonl(receipts, rows)
        source = other

    def preflight(path):
        result = inputs.check_inputs(path)
        source.write_bytes(b"changed")
        return result

    monkeypatch.setattr(engine, "check_inputs", preflight)
    output = tmp_path / "run"
    with pytest.raises(IncompleteError, match="parent evidence hash mismatch"):
        engine.run_experiment(config, output)
    assert read_json(output / "manifest.json")["status"] == "failed"
    target = output / "evidence" / "parent" / rows[0]["evidence_sha256"]
    if second_path:
        assert file_hash(target) == target.name
    else:
        assert not target.exists()


@pytest.mark.parametrize("tamper", ["source", "copy", "escape"])
def test_changed_file_after_first_write_fails_closed(shared, tmp_path, monkeypatch, tamper):
    config, _, rows = shared
    source = config.parent / rows[0]["evidence_path"]

    def write(path, data):
        write_bytes(path, data)
        if path.parent.name != "parent":
            return
        if tamper == "escape":
            source.unlink()
            source.symlink_to(path)
        else:
            write_bytes(source if tamper == "source" else path, b"x" * len(data))

    monkeypatch.setattr(engine, "write_bytes", write)
    output = tmp_path / "run"
    with pytest.raises(IncompleteError, match="path escapes" if tamper == "escape" else "hash mismatch"):
        engine.run_experiment(config, output)
    assert read_json(output / "manifest.json")["status"] == "failed"
    assert not (output / "claims.jsonl").exists()


def test_fresh_check_on_next_run(shared, tmp_path):
    config, _, rows = shared
    engine.run_experiment(config, tmp_path / "first")
    (config.parent / rows[0]["evidence_path"]).write_bytes(b"changed")
    with pytest.raises(InputError, match="parent evidence hash mismatch"):
        engine.run_experiment(config, tmp_path / "second")
    assert not (tmp_path / "second").exists()
