"""Sealed authored warm sequence: four arms, five fresh three-turn sessions each."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
RUN = ROOT / "runs/selective-isolated"
REPORT = ROOT / "reports/selective-context-20261115/isolated/warm"
FIXTURE = RUN / "warm-fixture"
IMAGE = "sha256:21fd60d05def7695a67e41efc6646febb92879c6217c48fa21e41e01b7583ab8"
SPEC = importlib.util.spec_from_file_location(
    "cold_study_readonly", Path(__file__).with_name("study.py")
)
cold = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cold)
load, save, sha = cold.load, cold.save, cold.sha


def verify_fixture():
    for name, expected in load(FIXTURE / "manifest.json")["hashes"].items():
        assert sha(FIXTURE / name) == expected, "warm fixture changed"


def grade(source, stage, output):
    output.mkdir(parents=True, exist_ok=False)
    os.chown(output, 65534, 65534)
    with tempfile.TemporaryDirectory(prefix="warm-grade-", dir=RUN) as temporary:
        staging = Path(temporary)
        staging.chmod(0o755)
        (staging / "src").mkdir()
        if not source.is_file() or source.is_symlink():
            result = {"quality": False, "error": "missing source snapshot"}
        else:
            shutil.copyfile(source, staging / "src/querykit.py")
            command = [
                "docker",
                "run",
                "--rm",
                "--pull=never",
                "--network=none",
                "--user",
                "65534:65534",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--read-only",
                "--memory=900m",
                "--cpus=1",
                "--pids-limit=128",
                "--tmpfs",
                "/tmp:rw,nosuid,nodev,size=256m",
                "--mount",
                f"type=bind,src={staging},dst=/workspace,readonly",
                "--mount",
                f"type=bind,src={FIXTURE / str(stage)},dst=/evaluation,readonly",
                "--mount",
                f"type=bind,src={output},dst=/results",
                "--mount",
                f"type=bind,src={ROOT}/scripts/opencode_benchmark/controller/fixed_grader.py,dst=/grader.py,readonly",
                "--entrypoint",
                "python",
                IMAGE,
                "-I",
                "/grader.py",
                "--subject-module",
                "querykit",
                "--report",
                "/results/counts.json",
                "--",
                "-q",
                "-c",
                "/dev/null",
                "--confcutdir=/evaluation",
                "-p",
                "no:cacheprovider",
                "/evaluation/test_contract.py",
            ]
            save(output / "command.json", command)
            with (output / "process.log").open("x") as log:
                try:
                    code = subprocess.run(command, stdout=log, stderr=log, timeout=75).returncode
                except subprocess.TimeoutExpired:
                    code = 124
            counts = load(output / "counts.json") if (output / "counts.json").exists() else None
            result = {
                "quality": code == 0 and counts is not None and counts["counts"]["executed"] > 0,
                "returncode": code,
                "counts": counts,
                "source_sha256": sha(source),
            }
    save(output / "result.json", result)
    return result


def admit():
    verify_fixture()
    results = []
    for stage in range(1, 4):
        previous = grade(
            FIXTURE / str(stage) / "previous.py",
            stage,
            RUN / "warm-admission" / str(stage) / "previous",
        )
        gold = grade(
            FIXTURE / str(stage) / "gold.py", stage, RUN / "warm-admission" / str(stage) / "gold"
        )
        results.append({"stage": stage, "previous": previous, "gold": gold})
    save(REPORT / "admission.json", results)
    assert all(not r["previous"]["quality"] and r["gold"]["quality"] for r in results)


def frozen_files():
    files = [
        Path(__file__),
        Path(__file__).with_name("build_warm_worker.py"),
        RUN / "runtime/warm_worker.py",
        FIXTURE / "manifest.json",
        Path(__file__).with_name("prepare_warm.py"),
        Path(__file__).with_name("prove_warm.py"),
        Path(__file__).with_name("prove_composition.py"),
        Path(__file__).with_name("prove_publication.py"),
        Path(__file__).with_name("run_composition.py"),
    ]
    return {**cold.code_files(), **{str(p.relative_to(ROOT)): sha(p) for p in files}}


def freeze():
    assert all(
        not r["previous"]["quality"] and r["gold"]["quality"]
        for r in load(REPORT / "admission.json")
    )
    assert load(RUN / "composition-warm-v5/result.json")["passed"]
    assert load(RUN / "warm-publication-proof/result.json")["passed"]
    verify_fixture()
    runtime = load(ROOT / "reports/selective-context-20261115/isolated/native-runtime.json")
    arms = ["plain", "initial", "working-set", "incremental"]
    order = []
    for rep in range(5):
        for arm in arms[rep % 4 :] + arms[: rep % 4]:
            order.append({"id": f"{rep + 1}-{arm}", "arm": arm, "rep": rep + 1})
    protocol = {
        "schema": "cami-warm-native-study/1",
        "attempts": order,
        "image": runtime["image"],
        "model": "openai/gpt-6.1-sol#high",
        "source_files": frozen_files(),
        "runtime_identity": load(RUN / "native-admission/preflight-v10/runtime-identity.json"),
        "turns": load(FIXTURE / "manifest.json")["turns"],
        "network": load(RUN / "network-ownership.json")["network"],
        "native_sequence_proof_sha256": sha(RUN / "composition-warm-v5/result.json"),
        "publication_proof_sha256": sha(RUN / "warm-publication-proof/result.json"),
        "boundary": "Full sequence wall time before base copy/Git initialization through startup, all three chronological turns, cleanup, all three offline canonical grades and durable result. No free index preparation or excluded warmup.",
        "tokens": "Final cumulative disjoint native usage once per session including cache read. Per-turn cumulative differences are secondary; provider missingness/hidden retries remain unverified.",
        "checks": "Cumulative independent source-only checks after each turn, hidden from agent; later turns carry the actual previous candidate, never gold repairs.",
        "estimator": "Ratios of mean full sequence costs per arm to plain over five repeats. Show ranges, not an independent-task confidence interval. One authored sequence cannot establish broad 50% efficacy.",
        "settings": "Same frozen image, native tools, model high, 20 agent steps per turn, 1800 proxy-token packet, fresh session/state each sequence, retained same session/index between its turns. 900 seconds and 2M observed token limit per turn, outer 3000-second lifecycle bound.",
        "limits": [
            "Three correlated authored tasks, one module, no cross-repository generalization.",
            "No forced real provider compaction; retention removal behavior tested at the native composition boundary and unit level.",
            "Shared VPS; all failures and partial usage retained without replacement.",
        ],
    }
    save(REPORT / "protocol.json", protocol)
    save(REPORT / "seal.json", {"sha256": sha(REPORT / "protocol.json"), "time_ns": time.time_ns()})
    for name in protocol["source_files"]:
        target = REPORT / "frozen-controller" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)


def run():
    protocol = load(REPORT / "protocol.json")
    assert sha(REPORT / "protocol.json") == load(REPORT / "seal.json")["sha256"]
    assert protocol["source_files"] == frozen_files()
    verify_fixture()
    runtime = REPORT / "runtime-identity.json"
    if not runtime.exists():
        save(runtime, protocol["runtime_identity"])
    for attempt in protocol["attempts"]:
        target = RUN / "warm/attempts" / attempt["id"]
        if (target / "timing.json").exists():
            continue
        if target.exists():
            raise ValueError("Incomplete warm attempt requires audit, never automatic retry")
        started = time.monotonic()
        target.mkdir(parents=True)
        save(
            target / "start.json",
            {"attempt": attempt, "time_ns": time.time_ns(), "loadavg": os.getloadavg()},
        )
        result = {
            **attempt,
            "quality": False,
            "operational": False,
            "tokens": None,
            "known_tokens": None,
            "usage_complete": False,
        }
        try:
            work = target / "work"
            shutil.copytree(FIXTURE / "base", work)
            cold.git_initial(work)
            memory = target / "memory"
            memory.mkdir()
            prompt = target / "task.json"
            save(prompt, {"turns": protocol["turns"]})
            command = [
                str(ROOT / ".venv/bin/python"),
                str(ROOT / "scripts/selective_context/isolation/container_session.py"),
                "--isolated-network",
                protocol["network"],
                "--native-mode",
                attempt["arm"],
                "--native-worker",
                str(RUN / "runtime/warm_worker.py"),
                "--arm",
                "plain",
                "--workspace",
                str(work),
                "--state-dir",
                str(target / "state"),
                "--memory-dir",
                str(memory),
                "--out",
                str(target / "session"),
                "--run-model",
                "--prompt-file",
                str(prompt),
                "--image",
                protocol["image"],
                "--runtime-manifest",
                str(runtime),
                "--cami-source",
                str(RUN / "runtime/source"),
                "--adapter-dir",
                str(RUN / "runtime/adapter"),
                "--timeout-seconds",
                "3000",
                "--reported-token-budget",
                "6000000",
            ]
            save(target / "command.json", command)
            with (target / "host.log").open("x") as log:
                code = subprocess.run(command, stdout=log, stderr=log).returncode
            result["returncode"] = code
            evidence = target / "session/evidence"
            result.update(cold.usage_from(evidence))
            receipts = (
                load(evidence / "warm-sequence.json")
                if (evidence / "warm-sequence.json").exists()
                else {}
            )
            result["turn_receipts"] = receipts.get("turns", [])
            audits = (
                [
                    json.loads(line)
                    for line in (evidence / "context-projection.jsonl").read_text().splitlines()
                ]
                if (evidence / "context-projection.jsonl").exists()
                else []
            )
            messages = (
                load(evidence / "messages.json") if (evidence / "messages.json").exists() else []
            )
            count = sum(m.get("type") == "assistant" for m in messages)
            session_id = (
                load(evidence / "created-session.json")["data"]["id"]
                if (evidence / "created-session.json").exists()
                else None
            )
            result["audit_coverage_complete"] = (
                bool(audits)
                and len(audits) == count
                and [a.get("requestSequence") for a in audits] == list(range(1, count + 1))
                and all(a.get("sessionID") == session_id for a in audits)
            )
            result["context_hook_ms"] = sum(a.get("elapsedMs", 0) for a in audits)
            result["removed_intervals"] = sum(len(a.get("removals", [])) for a in audits)
            result["assistant_requests"] = count
            result["checkpoint_identity_complete"] = all(
                (evidence / "turns" / str(stage) / "querykit.source.txt").is_file()
                and (evidence / "turns" / str(stage) / "receipt.json").is_file()
                and sha(evidence / "turns" / str(stage) / "querykit.source.txt")
                == load(evidence / "turns" / str(stage) / "receipt.json").get("source_sha256")
                for stage in range(1, 4)
            )
            result["operational"] = (
                code == 0
                and result["checkpoint_identity_complete"]
                and receipts.get("all_turns_succeeded", False)
                and result["audit_coverage_complete"]
                and all(
                    a["status"] == ("plain" if attempt["arm"] == "plain" else "projected")
                    for a in audits
                )
            )
            result["grades"] = [
                grade(
                    evidence / "turns" / str(stage) / "querykit.source.txt",
                    stage,
                    target / "grade" / str(stage),
                )
                for stage in range(1, 4)
            ]
            result["quality"] = result["checkpoint_identity_complete"] and all(
                g["quality"] for g in result["grades"]
            )
            removal = target / "session/owned-container-remove.json"
            result["container_cleanup_proven"] = (
                removal.exists() and load(removal)["returncode"] == 0
            )
        except Exception as error:
            result["error"] = type(error).__name__ + ": " + str(error)
            result.update(cold.usage_from(target / "session/evidence"))
        save(target / "result.json", result)
        save(
            target / "timing.json",
            {"seconds": time.monotonic() - started, "loadavg": os.getloadavg()},
        )
        print(
            json.dumps(
                {k: result.get(k) for k in ("id", "operational", "quality", "tokens", "error")}
            ),
            flush=True,
        )
        if not result.get("container_cleanup_proven", False):
            raise RuntimeError("Warm container cleanup not proven")


def analyze():
    protocol = load(REPORT / "protocol.json")
    rows = []
    for attempt in protocol["attempts"]:
        target = RUN / "warm/attempts" / attempt["id"]
        row = {**attempt, "quality": None, "operational": False, "seconds": None, "tokens": None}
        if (target / "result.json").exists():
            row.update(load(target / "result.json"))
        if (target / "timing.json").exists():
            row["seconds"] = load(target / "timing.json")["seconds"]
        rows.append(row)
    summary = {}
    for arm in ["plain", "initial", "working-set", "incremental"]:
        group = [r for r in rows if r["arm"] == arm]
        summary[arm] = {
            "quality_sequences": sum(r["quality"] is True for r in group),
            "quality_turns": sum(g["quality"] for r in group for g in r.get("grades", [])),
            "operational": sum(r["operational"] for r in group),
            "scheduled": len(group),
        }
        for metric in ["seconds", "tokens"]:
            values = [r[metric] for r in group]
            summary[arm][metric] = (
                {
                    "mean": statistics.mean(values),
                    "range": [min(values), max(values)],
                    "total": sum(values),
                }
                if all(v is not None for v in values)
                else None
            )
    for arm in summary:
        summary[arm]["ratios_to_plain"] = {
            m: summary[arm][m]["mean"] / summary["plain"][m]["mean"]
            if summary[arm][m] and summary["plain"][m]
            else None
            for m in ["seconds", "tokens"]
        }
    result = {
        "complete": all(r["seconds"] is not None for r in rows),
        "rows": rows,
        "summary": summary,
        "limits": protocol["limits"],
    }
    (REPORT / "results.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["admit", "freeze", "run", "analyze"])
    globals()[parser.parse_args().operation]()
