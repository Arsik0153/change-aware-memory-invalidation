import json
import weakref
from pathlib import Path
from types import SimpleNamespace

import pytest

from integrations.opencode import task_memory


def method(state, name, symptom, patch):
    directory = state / "methods"
    directory.mkdir(exist_ok=True)
    path = directory / f"{name}.json"
    path.write_text(json.dumps({"symptom": symptom, "patch": patch, "provenance": name}))
    return path


def test_hints_rank_by_distinct_overlap_then_filename(tmp_path, monkeypatch):
    paths = [
        method(tmp_path, "a", "tax tax tax", None),
        method(tmp_path, "z", "tax strasse", None),
        method(tmp_path, "c", "tax Straße", "c"),
        method(tmp_path, "b", "fix tax STRASSE", "b"),
        method(tmp_path, "d", "unrelated", None),
    ]
    monkeypatch.setattr(Path, "glob", lambda self, pattern: iter(paths))
    hints = task_memory.hints(tmp_path, "Fix STRASSE Tax tax")
    assert [hint["patch"] for hint in hints] == ["b", "c"]
    assert task_memory.hints(tmp_path, "missing") == []


class Index:
    def __index__(self):
        return 2


@pytest.mark.parametrize("limit", [0, 1, 3, 10**30, -1, -5, None, True, Index()])
def test_hints_preserve_slice_limits(tmp_path, limit):
    for name in "dcba":
        method(tmp_path, name, "fix", name)
    hints = task_memory.hints(tmp_path, "fix", limit)
    assert [hint["patch"] for hint in hints] == list("abcd")[:limit]


def test_hints_reject_non_index_limit(tmp_path):
    method(tmp_path, "a", "fix", "patch")
    with pytest.raises(TypeError):
        task_memory.hints(tmp_path, "fix", 1.0)


def test_hints_patch_cutoff_is_in_utf8_bytes(tmp_path):
    patch = "é" * 2000
    method(tmp_path, "a", "fix", patch)
    method(tmp_path, "b", "fix", patch + "!")
    assert task_memory.hints(tmp_path, "fix") == [
        {"symptom": "fix", "patch": patch, "provenance": "a"},
        {
            "symptom": "fix",
            "patch": None,
            "provenance": "b",
            "patch_omitted": "read verified artifact via provenance",
        },
    ]


@pytest.mark.parametrize("limit", [2, 0, 1.0])
def test_hints_still_read_and_parse_last_record(tmp_path, monkeypatch, limit):
    paths = [method(tmp_path, name, "fix", name) for name in "abc"]
    monkeypatch.setattr(Path, "glob", lambda self, pattern: iter(paths))
    paths[-1].write_text("{")
    with pytest.raises(json.JSONDecodeError):
        task_memory.hints(tmp_path, "fix", limit)
    paths[-1].unlink()
    with pytest.raises(FileNotFoundError):
        task_memory.hints(tmp_path, "fix", limit)


def test_hints_release_discarded_records_during_scan(tmp_path, monkeypatch):
    class Record(dict):
        pass

    live = weakref.WeakValueDictionary()
    counts = []

    def tracked_loads(text):
        record = Record(json.loads(text))
        live[record["provenance"]] = record
        counts.append(len(live))
        return record

    for i in range(32):
        method(tmp_path, str(i), "fix", "patch")
    monkeypatch.setattr(task_memory, "json", SimpleNamespace(loads=tracked_loads))
    assert len(task_memory.hints(tmp_path, "fix")) == 2
    assert len(counts) == 32
    assert max(counts) <= 6  # Two winners plus temporary references while advancing the scan.
