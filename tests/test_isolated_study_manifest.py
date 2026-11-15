"""Reject incomplete experiment inputs before publishing a model-run protocol."""

from copy import deepcopy
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "isolated_study_contract", ROOT / "scripts/selective_context/isolation/study.py"
)
study = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(study)


@pytest.mark.parametrize("missing", ["input_hashes", "metadata_sha256"])
def test_freeze_rejects_missing_input_evidence_before_sealing(tmp_path, monkeypatch, missing):
    tasks = [
        {
            "id": f"task-{i}",
            "repository": "example",
            "folder": "/fixture",
            "task": "Fix behavior",
            "input_hashes": {"source.py": "a" * 64},
            "metadata_sha256": "b" * 64,
        }
        for i in range(30)
    ]
    del tasks[5][missing]

    def load(path):
        return deepcopy(
            {
                "runtime-admission.json": {
                    "image": "pin",
                    "artifacts": {},
                    "passed_controls": [],
                    "boundary": "boundary.json",
                },
                "boundary.json": dict.fromkeys(
                    [
                        "readonly_mount_enforced",
                        "host_canary_inaccessible",
                        "direct_egress_blocked",
                        "nonprovider_egress_blocked",
                        "provider_route_reachable",
                    ],
                    True,
                ),
                "docker-admission-v4.json": [{"base": {"code": 1}, "gold": {"code": 0}}] * 30,
                "native-runtime.json": {"image": "pin", "wheel": "wheel.whl"},
                "decision.json": {"complete": True, "candidate": "incremental"},
                "manifest.json": {"tasks": tasks},
                "cohort-exclusion.json": {"excluded_exposed_tasks": ["old-a", "old-b"]},
                "identity.json": {},
                "network-ownership.json": {},
            }[Path(path).name]
        )

    monkeypatch.setattr(study, "ROOT", tmp_path)
    monkeypatch.setattr(study, "REPORT", tmp_path / "report")
    monkeypatch.setattr(study, "RUN", tmp_path / "run")
    monkeypatch.setattr(study, "load", load)
    monkeypatch.setattr(study, "sha", lambda _: "c" * 64)
    monkeypatch.setattr(study, "code_files", lambda: {})
    arguments = SimpleNamespace(
        image="pin",
        phase="final",
        candidate="incremental",
        manifest=Path("manifest.json"),
        runtime_identity=Path("identity.json"),
    )
    with pytest.raises(ValueError, match=missing):
        study.freeze(arguments)
    assert not (tmp_path / "report/final/protocol.json").exists()


@pytest.mark.parametrize("change", [None, "task", "input_hashes", "extra"])
def test_controller_amendment_only_fills_missing_guards(tmp_path, monkeypatch, change):
    own = "scripts/selective_context/isolation/study.py"
    old_files = {own: "old-controller", "worker.py": "same-worker"}
    new_files = {own: "new-controller", "worker.py": "same-worker"}
    task = {"id": "t", "task": "Original task", "input_hashes": {"source.py": "a" * 64}}
    repaired = {**deepcopy(task), "metadata_sha256": "b" * 64}
    if change == "task":
        repaired["task"] = "Different task"
    elif change == "input_hashes":
        repaired["input_hashes"]["source.py"] = "c" * 64
    elif change == "extra":
        repaired["model"] = "different"
    original = {"source_files": old_files, "tasks": [task]}
    amendment = {
        "original_protocol_sha256": "original-protocol",
        "original_source_files": old_files,
        "controller_source_files": new_files,
        "maintenance_sources": {},
        "tasks": [repaired],
        "input_proof": {"path": "proof.json", "sha256": "proof"},
    }
    monkeypatch.setattr(study, "ROOT", tmp_path)
    monkeypatch.setattr(study, "code_files", lambda: new_files)
    monkeypatch.setattr(
        study,
        "sha",
        lambda p: {
            "amendment.json": "amendment",
            "protocol.json": "original-protocol",
            "proof.json": "proof",
        }[Path(p).name],
    )
    monkeypatch.setattr(
        study,
        "load",
        lambda p: {"sha256": "amendment"}
        if Path(p).name == "controller-amendment-seal.json"
        else amendment,
    )
    if change:
        with pytest.raises(AssertionError):
            study.apply_controller_amendment(original, tmp_path, Path("amendment.json"))
    else:
        result = study.apply_controller_amendment(original, tmp_path, Path("amendment.json"))
        assert result["tasks"][0]["metadata_sha256"] == "b" * 64
        assert original["tasks"][0] == task


def test_prepared_record_contains_guards_before_publication(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "task_input_preparation", ROOT / "scripts/selective_context/prepare_final.py"
    )
    prepare = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prepare)
    (tmp_path / "base").mkdir()
    (tmp_path / "gold/tests").mkdir(parents=True)
    (tmp_path / "base/source.py").write_text("value = 1\n")
    (tmp_path / "gold/tests/test_source.py").write_text("def test_source():\n    assert True\n")
    (tmp_path / "task.json").write_text("{}")
    result = prepare.complete_input_record({"folder": str(tmp_path)})
    assert result["input_hashes"]["source.py"] == study.sha(tmp_path / "base/source.py")
    assert result["metadata_sha256"] == study.sha(tmp_path / "task.json")
    assert result["canonical_hashes"]["tests/test_source.py"] == study.sha(
        tmp_path / "gold/tests/test_source.py"
    )
