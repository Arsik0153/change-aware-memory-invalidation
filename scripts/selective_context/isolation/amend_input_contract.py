"""Recover omitted guard fields from already frozen Git objects; preserve a zero-model failure."""

import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tarfile
import time

ROOT = Path(__file__).resolve().parents[3]
REPORT = ROOT / "reports/selective-context-20261115/isolated/final"
RUN = ROOT / "runs/selective-isolated"
SPEC = importlib.util.spec_from_file_location(
    "amended_controller", Path(__file__).with_name("study.py")
)
study = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(study)


def inventory(folder):
    assert not any(p.is_symlink() for p in folder.rglob("*"))
    return {str(p.relative_to(folder)): study.sha(p) for p in folder.rglob("*") if p.is_file()}


def committed_inventory(repository, revision):
    raw = subprocess.check_output(
        ["git", "-C", str(ROOT / "data/corpora" / repository), "archive", revision]
    )
    result = {}
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        for info in archive:
            if info.isfile():
                result[info.name] = hashlib.sha256(archive.extractfile(info).read()).hexdigest()
            else:
                assert info.isdir(), "nonregular frozen source"
    return result


def main():
    original = study.load(REPORT / "protocol.json")
    assert study.sha(REPORT / "protocol.json") == study.load(REPORT / "seal.json")["sha256"]
    tasks = []
    proof = []
    for task in original["tasks"]:
        fixture = Path(task["folder"])
        metadata = study.load(fixture / "task.json")
        for name in ["id", "repository", "base", "gold", "tests", "sources"]:
            assert metadata[name] == task[name], "frozen task semantics changed: " + name
        assert study.normalize_task(metadata["task"]) == task["task"]
        base = committed_inventory(task["repository"], task["base"])
        gold = committed_inventory(task["repository"], task["gold"])
        assert inventory(fixture / "base") == base
        assert inventory(fixture / "gold") == gold
        repaired = copy.deepcopy(task)
        if "input_hashes" in task:
            assert task["input_hashes"] == base
        repaired.setdefault("input_hashes", base)
        metadata_sha = study.sha(fixture / "task.json")
        if "metadata_sha256" in task:
            assert task["metadata_sha256"] == metadata_sha
        repaired.setdefault("metadata_sha256", metadata_sha)
        canonical = metadata.get("canonical_hashes") or {
            p: h
            for p, h in gold.items()
            if p.startswith("tests/")
            or p in ["pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini", "conftest.py"]
        }
        assert canonical and all(gold[p] == h for p, h in canonical.items())
        repaired.setdefault("canonical_hashes", canonical)
        assert all(gold[p] == h for p, h in repaired["canonical_hashes"].items())
        tasks.append(repaired)
        proof.append(
            {
                "id": task["id"],
                "base_git_commit": task["base"],
                "gold_git_commit": task["gold"],
                "base_git_archive_matches": True,
                "gold_git_archive_matches": True,
                "metadata_semantics_match_original_protocol": True,
                "added_guard_fields": sorted(set(repaired) - set(task)),
                "input_inventory_sha256": hashlib.sha256(
                    json.dumps(base, sort_keys=True).encode()
                ).hexdigest(),
            }
        )
    study.validate_tasks(tasks)
    failure = RUN / "final/attempts/06-1-incremental"
    assert {p.name for p in failure.iterdir()} == {"start.json", "result.json", "timing.json"}
    result = study.load(failure / "result.json")
    assert result["error"] == "KeyError: 'input_hashes'" and result["tokens"] is None
    archived = RUN / "final/pre-admission-failures/06-1-incremental"
    assert not archived.exists()
    before_hashes = {p.name: study.sha(p) for p in failure.iterdir()}
    proof_path = REPORT / "sealed-input-reconstruction.json"
    study.save(
        proof_path,
        {
            "tasks": proof,
            "model_calls_for_reconstruction": 0,
            "basis": "Original protocol Git commit IDs and task semantics; every base/gold byte verified against git archive. No task, test, prompt, model or algorithm changes.",
        },
    )
    maintenance = [
        Path(__file__),
        Path(__file__).with_name("finish_studies.py"),
        Path(__file__).with_name("analyze.py"),
        Path(__file__).with_name("progress_status.py"),
        ROOT / "scripts/selective_context/prepare_final.py",
        ROOT / "tests/test_isolated_study_manifest.py",
    ]
    amendment = {
        "schema": "cami-controller-input-amendment/1",
        "time_ns": time.time_ns(),
        "original_protocol_sha256": study.sha(REPORT / "protocol.json"),
        "original_source_files": original["source_files"],
        "controller_source_files": study.code_files(),
        "maintenance_sources": {str(p.relative_to(ROOT)): study.sha(p) for p in maintenance},
        "tasks": tasks,
        "input_proof": {"path": str(proof_path.relative_to(ROOT)), "sha256": study.sha(proof_path)},
        "pre_admission_failures": [
            {
                "id": "06-1-incremental",
                "archive": str(archived.relative_to(RUN)),
                "files_sha256": before_hashes,
                "model_calls": 0,
                "model_tokens": 0,
                "container_created": False,
            }
        ],
        "retry_rule": "Only this failed pre-admission is restarted: no model call, container, workspace or command existed. All 50 completed model runs retained. No failed or successful model execution is repeated.",
        "cost_rule": "Original failure retained. Primary repaired slot includes elapsed wall span from first failed start through the resumed run, including investigation downtime. It remains a quality/operational failure in the original strict gate; observed canonical model quality is shown separately.",
        "selection_rule": "Original 30 tasks, five repetitions, arm order, candidate, source algorithm, wheel/image, model, tools, tests, token accounting and 50% thresholds preserved.",
    }
    amendment_path = REPORT / "controller-amendment.json"
    study.save(amendment_path, amendment)
    study.save(
        REPORT / "controller-amendment-seal.json",
        {"sha256": study.sha(amendment_path), "time_ns": time.time_ns()},
    )
    study.apply_controller_amendment(original, REPORT, amendment_path)
    for name in [*original["source_files"], *amendment["maintenance_sources"]]:
        path = ROOT / name
        target = REPORT / "amended-controller" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(path.read_bytes())
    archived.parent.mkdir(parents=True, exist_ok=True)
    failure.rename(archived)
    assert {p.name: study.sha(p) for p in archived.iterdir()} == before_hashes
    print(
        json.dumps(
            {
                "tasks_verified": len(tasks),
                "zero_model_pre_admission_failure_archived": True,
                "original_protocol_unchanged": True,
                "amendment_sha256": study.sha(amendment_path),
            }
        )
    )


if __name__ == "__main__":
    main()
