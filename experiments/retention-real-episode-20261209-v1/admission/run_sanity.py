"""Focused author admission through the production stage dispatcher; no model."""
import hashlib
import json
from pathlib import Path
import shutil
import sys

REPO = Path(__file__).resolve().parents[3]
ASSETS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts/rust_tools_benchmark"))
import episode  # noqa: E402
import real_cases  # noqa: E402
import run  # noqa: E402
from evidence_safety import scrub_state_evidence  # noqa: E402


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    out = REPO / "runs/retention-real-author-20261209-v1/sanity"
    out.mkdir(parents=True, exist_ok=False)
    preparation = REPO / "runs/rust-tools-real-20261209-preparation"
    tasks = {t["id"]: t for t in real_cases.load_tasks(
        ASSETS / "manifest.json", preparation, preparation / "runtime-images.json", require_admitted=False)}
    scenarios = [
        ("base-fails-t1", "base", 1, False),
        ("reference1-passes-t1", "t1", 1, True),
        ("reference1-fails-t2", "t1", 2, False),
        ("reference2-passes-t2", "t2", 2, True),
        ("reference2-fails-t3", "t2", 3, False),
        ("reference3-passes-t3", "t3", 3, True),
    ]
    summaries = []
    for label, prefix, number, expected in scenarios:
        task_id = f"retdev-requests-line-relay-t{number}"
        task = tasks[task_id]
        folder = out / label
        stage = folder / "1"
        stage.mkdir(parents=True)
        source = stage / "source"
        shutil.copytree(out.parent / "references" / prefix, source, symlinks=True)
        before = real_cases.inventory(source, task["symlinks"])
        episode.write_new(stage / "capture.json", {
            "status": "captured", "inventory": before,
            "scope": "Author-owned immutable reference snapshot; no model container/writer created. Not an IPC/pause proof.",
        })
        evidence = stage / "private-state/evidence"
        evidence.mkdir(parents=True)
        episode.write_new(evidence / "receipt.json", {
            "schema": "author-admission-no-model/1", "answer": "", "observed_token_delta": 0,
            "cumulative_usage": {"known_observed_tokens": 0, "observed_tokens": 0},
        })
        plan = {"turns": [{"task_id": task_id}]}
        outcomes = episode.finalize(folder, plan, tasks, task["symlinks"], set(), scrub_state_evidence,
                                  lambda row, snapshot, answer, directory:
                                  run.grade({}, row, snapshot, [answer], directory))
        result = outcomes[0]
        raw = json.loads((stage / "grade-result.json").read_text())
        process = json.loads((stage / "grade-process.json").read_text())
        assert real_cases.inventory(source, task["symlinks"]) == before
        summary = {
            "scenario": label, "task_id": task_id, "reference_prefix": prefix,
            "expected_quality": expected, "quality": result["quality"],
            "acceptance_checks_executed": raw["acceptance_checks_executed"],
            "acceptance_error": raw.get("acceptance_error"),
            "regression_counts": raw["regression"]["counts"],
            "regression_nodeids": raw["regression"]["nodeids"],
            "source_provenance": raw.get("source_provenance"),
            "grader_sha256": sha(ASSETS / "graders/grade.py"),
            "public_spec_sha256": task["public_spec_sha256"],
            "runtime_image": task["runtime_image"],
            "real_model_calls": 0, "network": "none",
            "dispatcher": "episode.finalize -> run.grade -> real_cases.grade; canonical tests/config plus full candidate production package",
            "writer_boundary": "No model container/writer exists; completed author snapshot sealed before grader. Existing generic runner IPC proof is separate.",
            "process_returncode": process["returncode"], "process_seconds": process["wall_seconds"],
            "evidence": {str(p.relative_to(REPO)): sha(p) for p in
                         (stage / "grade-process.json", stage / "grade-result.json", stage / "capture.json", folder / "outcomes.json")},
        }
        target = ASSETS / "admission" / f"{label}.json"
        target.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
        summaries.append(summary)
        print(json.dumps({key: summary[key] for key in ("scenario", "quality", "acceptance_checks_executed", "acceptance_error", "regression_counts")} ), flush=True)
        if result["quality"] is not expected:
            raise RuntimeError(f"unexpected admission outcome: {label}")
    (ASSETS / "admission/summary.json").write_text(json.dumps(summaries, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
