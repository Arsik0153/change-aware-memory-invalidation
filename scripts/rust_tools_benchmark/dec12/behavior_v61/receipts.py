"""Recheck the individual attempts even when phase and evidence hashes match."""

import os
from pathlib import PurePosixPath
import re

from integrity import decode, load, number, require, same
from owned import succeeded
from summary import summarize

ZERO = dict(input=0, output=0, reasoning=0, cache=dict(read=0, write=0))


def validate(folder, attempt, task, metrics, model, paid, sessions, contexts):
    result = load(folder / "result.json")
    evidence = folder / "evidence"
    manifest = load(evidence / "manifest.json")
    binding = load(evidence / "binding.json")
    session = load(evidence / "session.json")
    sid = binding["id"]
    require(
        isinstance(sid, str)
        and sid
        and sid not in sessions
        and sid == session["id"]
        and binding["location"]["directory"] == "/workspace"
        and binding["model"] == model
        and same(load(folder / "start.json")["attempt"], attempt)
        and all(same(result[k], v) for k, v in attempt.items())
        and all(result[k] is True for k in ("container_cleanup_proven", "state_removed", "operational"))
        and not os.path.lexists(folder / "private-state")
        and same(result["worker_returncode"], 0)
        and succeeded(load(folder / "worker-process.json"))
        and succeeded(load(folder / "container-remove.json"))
        and manifest["status"] == "passed"
        and load(folder / "publication.json")["status"] == "passed"
        and same(
            load(folder / "startup.json"),
            dict(task_id=task["id"], scratch_absent=True, inventory=task["fixture_inventory"]),
        )
        and same(load(evidence / "scratch-start.json"), {"absent": True}),
        "missing identity, startup, worker or cleanup proof",
    )
    sessions.add(sid)
    plugin = load(evidence / "plugin-readiness.json")
    reads = {"opencode.tool." + tool for tool in ("read", "grep", "glob")}
    common = {"opencode.tool." + tool for tool in ("shell", "patch", "skill")} | {"cami.task_proxy_environment"}
    rust = attempt["arm"] == "rust"
    states = plugin["observed_states"]
    mcp = load(evidence / "mcp.json")
    probe = load(evidence / "runtime-provenance.json")
    imported = decode(probe["stdout"])
    origin = PurePosixPath(imported["file"])
    require(
        succeeded(probe)
        and probe["outside_project_cwd"] is True
        and imported["module"] == task["subject_module"]
        and origin.is_relative_to(PurePosixPath("/workspace") / task["source_prefix"])
        and ".." not in origin.parts
        and set(plugin["required"]) == common | (set() if rust else reads)
        and set(plugin["excluded"]) == (reads if rust else set())
        and all(states[k] == "active" for k in plugin["required"])
        and not set(plugin["excluded"]).intersection(states)
        and (
            len(mcp) == 1 and mcp[0]["name"] == "cami_code" and mcp[0]["status"]["status"] == "connected"
            if rust
            else mcp == []
        ),
        "startup parity failed",
    )
    messages = load(evidence / "messages.json")
    require(
        all(
            same(result[k], manifest[k])
            for k in (
                "assistant_requests",
                "tools",
                "usage_complete",
                "observed_tokens",
                "known_observed_tokens",
                "session_tokens",
            )
        ),
        "worker/result drift",
    )
    if not paid:
        require(
            result["no_model_verified"] is True
            and same(result["assistant_requests"], 0)
            and same(result["known_observed_tokens"], 0)
            and result["usage_complete"] is False
            and result["observed_tokens"] is None
            and result["tools"] == manifest["turns"] == manifest["answers"] == messages == []
            and same(session["tokens"], ZERO)
            and same(result["session_tokens"], ZERO)
            and metrics["hook_invocations"] == 0
            and not list(evidence.glob("admission-*.json"))
            and not list(evidence.glob("prompt-*.json"))
            and not list(folder.glob("grade-*"))
            and not (folder / "credential-transfer.json").exists(),
            "unexpected preflight activity",
        )
        return
    require(
        metrics["complete"] is True
        and load(folder / "intake.json")["accepted"] is True
        and len(manifest["turns"]) == len(manifest["answers"]) == 1
        and manifest["turns"][0]["outcome"] == "succeeded"
        and load(evidence / "admission-0.json")["session_id"] == sid
        and load(evidence / "prompt-0.json") == {"text": task["turns"][0]["prompt"]},
        "incomplete paid session",
    )
    with (evidence / "provider-request-counts.jsonl").open() as stream:
        context = decode(next(stream, ""))["common_context"]
    require(
        type(context["block_count"]) is int
        and context["block_count"] >= 0
        and all(
            re.fullmatch("[0-9a-f]{64}", context[key]["sha256"])
            and type(context[key]["bytes"]) is int
            and context[key]["bytes"] > 0
            for key in ("instructions", "blocks", "skill")
        )
        and same(contexts.setdefault(task["id"], context), context),
        "first-send context mismatch",
    )


def four(directory, protocol, paid):
    attempts = protocol["attempts"]
    tasks = {t["id"]: t for t in protocol["tasks"]}
    require(
        len(attempts) == 4
        and {p.parent.name for p in directory.glob("*/result.json")} == {a["id"] for a in attempts},
        "need four individual results",
    )
    sessions, contexts = set(), {}
    for attempt in attempts:
        folder = directory / attempt["id"]
        task = tasks[attempt["task_id"]]
        expected = protocol["inventory_expectations"][task["runtime_image"]][attempt["arm"]]
        metrics = summarize(folder, expected, task, attempt)
        require(
            same(load(folder / "metrics.json"), metrics)
            and number(load(directory / (attempt["id"] + "-clock.json"))["seconds"]),
            "attempt metrics changed",
        )
        validate(folder, attempt, task, metrics, protocol["model"], paid, sessions, contexts)
