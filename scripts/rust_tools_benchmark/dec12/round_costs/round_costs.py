"""Offline, private round diagnostics for a closed V6.1-compatible snapshot."""

import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat

ARMS = ("rust", "native", "native", "rust")
TOOLS = ("read", "grep", "glob", "cami_code_code_get", "shell", "execute", "patch", "skill")
USAGE = ("input", "output", "reasoning", "cache_read", "cache_write")
PROXIES = ("raw_body_tokens_proxy", "repeated_tool_fields_tokens_proxy", "first_seen_transmitted_function_calls")
CATEGORIES = ("instructions", "tool_definitions", "function_calls", "function_outputs", "remaining_input")
COUNTS = "evidence/provider-request-counts.jsonl"


def require(ok):
    if not ok:
        raise ValueError


def same(a, b):
    require(json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))


def count(value):
    require(type(value) is int and value >= 0)
    return value


def seconds(value):
    if value is not None:
        require(type(value) in (int, float) and math.isfinite(value) and value >= 0)
    return value


def decode(raw):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs))
        return obj

    def finite(raw):
        value = float(raw)
        require(math.isfinite(value))
        return value

    return json.loads(raw, object_pairs_hook=unique, parse_float=finite, parse_constant=finite)


def digest(value):
    require(re.fullmatch("[a-f0-9]{64}", value))
    return value


def safe(name):
    require(name not in (".", "..") and re.fullmatch(r"[a-zA-Z0-9_.-]+", name))
    return name


def read_file(path):
    # Refuse symlinks at every level, including the snapshot root.
    directory = os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", directory)
    try:
        for part in path.parts[1:-1]:
            require(part != "..")
            child = os.open(part, directory, dir_fd=fd)
            os.close(fd)
            fd = child
        with os.fdopen(os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as f:
            require(stat.S_ISREG(os.fstat(f.fileno()).st_mode))
            return f.read()
    finally:
        os.close(fd)


def sealed(read, name, pin):
    digest(pin)
    data = read(name)
    require(hashlib.sha256(data).hexdigest() == pin)
    return data.decode("utf-8")


def inventory(report, phase, launch_pin):
    phases = report["phases"]
    prior = {}
    require(report["issues"] == [] and phase["phase"] == "launch")
    require(digest(report["controller_sha256"]) == report["expected_controller_sha256"] == phase["controller_sha256"])
    require(digest(report["protocol_sha256"]) == phase["protocol_sha256"])
    require(type(phase["passed"]) is bool)
    stopped = not phase["passed"]
    for key in ("freeze", "preflight", "launch"):
        p = phases[key]
        require(p["started"] is True and digest(p["sha256"]) == p["expected_sha256"])
        failed = key == "launch" and stopped
        require(p["stopped"] is failed and p["verified"] is (not failed))
        require(p["issues"] == (["outcome"] if failed else []))
        if key != "launch":
            prior[key] = p["sha256"]
    require(phases["launch"]["sha256"] == launch_pin and phase["prior_phase_sha256"] == prior)
    require(seconds(phase["seconds"]) is not None)
    same(phase["seconds"], phases["launch"]["seconds"])
    files = phase["evidence"]
    require(isinstance(files, dict) and ("STOPPED.json" in files) is stopped)
    for path, pin in files.items():
        for component in path.split("/"):
            safe(component)
        digest(pin)
    return files


def tokens(t):
    values = (t["input"], t["output"], t["reasoning"], t["cache"]["read"], t["cache"]["write"])
    return dict(zip(USAGE, map(count, values)))


def assistant_tokens(message):
    try:
        return tokens(message["tokens"]) if message.get("tokens") is not None else None
    except KeyError:
        # A stopped worker can retain a message without a full usage record.
        return None


def interval(item, key):
    timing = item.get("time", {})
    start, end = timing.get(key), timing.get("completed")
    if start is None or end is None:
        return None
    require(count(start) <= count(end))
    return start, end


def union(spans):
    if None in spans:
        return None, None
    total = frontier = 0
    overlap = False
    for start, end in sorted(spans):
        overlap |= start < frontier and end > start
        total += max(0, end - max(start, frontier))
        frontier = max(frontier, end)
    return total / 1000, overlap


def group(rounds):
    calls = [part for _, parts in rounds for part in parts]
    spans = [interval(p, "ran") for p in calls]
    by_kind = {}
    for part, span in zip(calls, spans):
        name = part["name"]
        require(isinstance(name, str) and name)
        by_kind.setdefault(name if name in TOOLS else "other", []).append(span)
    walls = [interval(m, "created") for m, _ in rounds]
    wall, wall_overlap = union(walls)
    duration, overlap = union(spans)
    contained = None
    if wall is not None and duration is not None:
        contained = all(
            start <= a <= b <= end
            for (start, end), (_, parts) in zip(walls, rounds)
            for a, b in (interval(p, "ran") for p in parts)
        )
    usage = [assistant_tokens(m) for m, _ in rounds]
    return dict(
        assistant_count=len(rounds),
        assistant_errors=sum(bool(m.get("error")) for m, _ in rounds),
        normalized_tokens={k: sum(t[k] for t in usage) for k in USAGE} if usage and None not in usage else None,
        tool_calls={k: len(v) for k, v in by_kind.items()},
        by_tool_union_seconds={k: union(v)[0] for k, v in by_kind.items()},
        tool_errors=sum(p.get("state", {}).get("status") == "error" for p in calls),
        shell_or_execute_ambiguous="shell" in by_kind or "execute" in by_kind,
        tool_union_seconds=duration, tools_overlap=overlap,
        assistant_wall_union_seconds=wall, assistants_overlap=wall_overlap,
        tools_inside_assistant_windows=contained,
    )


def timeline(messages, session, result, row):
    require(isinstance(messages, list))
    ids = set()
    rounds = []
    previous = 0
    for m in messages:
        require(isinstance(m["id"], str) and m["id"] and m["id"] not in ids)
        ids.add(m["id"])
        for key in ("sessionID", "session_id"):
            if key in m:
                require(m[key] == session["id"])
        if m["type"] == "assistant":
            created = m.get("time", {}).get("created")
            if created is not None:
                require(count(created) >= previous)
                previous = created
            require(isinstance(m["content"], list))
            rounds.append((m, [p for p in m["content"] if p["type"] == "tool"]))
    calls = [p for _, parts in rounds for p in parts]
    totals = group(rounds)
    normalized = totals["normalized_tokens"]
    session_usage = tokens(session["tokens"])
    if normalized is not None:
        same(normalized, session_usage)
    elif not rounds:
        require(not any(session_usage.values()))
    if result.get("assistant_requests") is not None:
        same(len(rounds), result["assistant_requests"])
        same(session_usage, tokens(result["session_tokens"]))
        same(sum(session_usage.values()), result["known_observed_tokens"])
        same(totals["tool_errors"], result["failed_tool_calls"])
        same(len(calls), len(result["tools"]))
        for p, tool in zip(calls, result["tools"]):
            same(p.get("id"), tool["id"])
            same(p["name"], tool["name"])
            same(p.get("state", {}).get("status"), tool["status"])
            same(union([interval(p, "ran")])[0], tool["elapsed_seconds"])
    if result.get("usage_complete") is True:
        require(result.get("assistant_requests") is not None)
        require(normalized is not None and all(m.get("time", {}).get("completed") and not m.get("error") for m, _ in rounds))
        same(sum(normalized.values()), result["observed_tokens"])
    else:
        require(result.get("observed_tokens") is None)
    names = Counter(p["name"] for p in calls)
    same(dict(names), row["tool_calls"])
    same(totals["tool_union_seconds"] if len(calls) == len(result.get("tools") or []) else None,
         row["tool_union_seconds"])
    by_kind = {k: union([interval(p, "ran") for p in calls if p["name"] == k])[0] for k in names}
    same(by_kind, row["by_tool_union_seconds"])
    return segment_rounds(rounds, totals)


def segment_rounds(rounds, totals):
    patches = Counter(i for i, (_, parts) in enumerate(rounds) for p in parts if p["name"] == "patch")
    first = min(patches, default=None)
    segments, output = {}, []
    for i, (m, parts) in enumerate(rounds):
        if (i == len(rounds) - 1 and not parts and m.get("finish") == "stop"
                and not m.get("error") and m.get("time", {}).get("completed")):
            segment = "final_response"
        elif first is None:
            segment = "no_observed_patch"
        elif i < first:
            segment = "before_first_patch"
        elif i == first:
            segment = "first_patch"
        elif i in patches:
            segment = "later_patch"
        else:
            segment = "after_first_patch"
        segments.setdefault(segment, []).append((m, parts))
        output.append(dict(round=i + 1, segment=segment, **group([(m, parts)])))
    return dict(rounds=output, segments={k: group(v) for k, v in segments.items()}, totals=totals,
                first_observed_patch_round=None if first is None else first + 1,
                later_patch_calls=max(0, sum(patches.values()) - 1))


def hook_estimates(raw, row, n):
    # The hook carries no assistant ID. Even a clean sequence stays in send order.
    hooks = [decode(line) for line in raw.splitlines()] if raw is not None else []
    same(len(hooks), row["hook_invocations"])
    if row.get("wire_valid") is not True:
        return None
    require(hooks)
    sends = []
    for i, h in enumerate(hooks, 1):
        require(count(h["hook_sequence"]) == i and h["schema"] == "cami-wire-counts/1" and h["encoding"] == "o200k_base")
        require(h["content_exported"] is False and h.get("capture_failed", False) is False
                and h["hook_before_delivery"] is True and h["model_and_effort_match"] is True
                and h["tool_inventory_matches_expected"] is True and h["tool_names"] == hooks[0]["tool_names"]
                and digest(h["tool_schema_sha256"]) == h["tool_inventory_expected_sha256"] == hooks[0]["tool_schema_sha256"])
        sends.append({**{k: count(h[k]) for k in PROXIES},
                      **{k: count(h["categories"][k]["tokens_proxy"]) for k in CATEGORIES}})
    for k in PROXIES:
        same(sum(s[k] for s in sends), row[k])
    return sends if n == len(sends) else None


def slot(read, files, attempt, row, sessions, index):
    prefix = attempt["id"] + "/"
    paths = {k[len(prefix):]: v for k, v in files.items() if k.startswith(prefix)}

    def raw(name):
        return sealed(read, "launch/" + prefix + name, paths[name])

    def load(name):
        return decode(raw(name))

    require(type(row["started"]) is bool and type(row["complete"]) is bool)
    require(row.get("invalid_evidence", False) is False)
    quality = row["quality"]
    require(quality is None or type(quality) is bool)
    data = dict(slot=index + 1, arm=ARMS[index], complete=row["complete"], quality=quality,
                state="skipped", observed_tokens=None, known_observed_tokens=None,
                assistant_requests=None, usage_complete=None, failed_commands=None,
                client_seconds=None, tool_union_exceeds_client=None, hook_estimates_by_send=None, analysis=None)
    if not row["started"]:
        require(not paths and not row["complete"] and quality is None)
        require(not any(row.get(k) is not None for k in ("observed_tokens", "known_observed_tokens", "assistant_requests")))
        return data

    if paths:
        same(load("start.json")["attempt"], attempt)
    result = {}
    if "result.json" in paths:
        result = load("result.json")
        same({k: result[k] for k in attempt}, attempt)
    for k in ("assistant_requests", "observed_tokens", "known_observed_tokens"):
        same(row.get(k), result.get(k))
        if row.get(k) is not None:
            data[k] = count(row[k])
    for k in ("session_tokens", "usage_complete", "operational", "failed_commands", "failed_tool_calls"):
        same(row.get(k), result.get(k))
    same(row.get("client_seconds"), (result.get("phases") or {}).get("agent_interval_seconds"))
    require(row.get("usage_complete") is None or type(row["usage_complete"]) is bool)
    data["usage_complete"] = row.get("usage_complete")
    data["client_seconds"] = seconds(row.get("client_seconds"))
    data["failed_commands"] = count(result["failed_commands"]) if result.get("failed_commands") is not None else None
    data["state"] = "incomplete"
    if row["complete"]:
        require(quality is not None and row["grade_valid"] is True and row["wire_valid"] is True
                and result["usage_complete"] is True and result["operational"] is True
                and data["client_seconds"] is not None)
        data["state"] = "passed" if quality else "failed"
    if "evidence/messages.json" in paths:
        session = load("evidence/session.json")
        sid = session["id"]
        require(isinstance(sid, str) and sid and sid not in sessions and load("evidence/binding.json")["id"] == sid)
        sessions.add(sid)
        messages = load("evidence/messages.json")
        if messages or "evidence/admission-0.json" in paths:
            require(load("evidence/admission-0.json")["session_id"] == sid)
        data["analysis"] = timeline(messages, session, result, row)
        elapsed = data["analysis"]["totals"]["tool_union_seconds"]
        if elapsed is not None and data["client_seconds"] is not None:
            data["tool_union_exceeds_client"] = elapsed > data["client_seconds"]
    else:
        require(result.get("assistant_requests") is None and data["observed_tokens"] is None and not row["complete"])
    data["hook_estimates_by_send"] = hook_estimates(raw(COUNTS) if COUNTS in paths else None, row, data.get("assistant_requests"))
    if row["complete"]:
        require(data["hook_estimates_by_send"] and data["analysis"]["totals"]["tool_union_seconds"] is not None)
    return data


def analyze(read, report_pin, launch_pin):
    report = decode(sealed(read, "report.json", report_pin))
    phase = decode(sealed(read, "launch/phase.json", launch_pin))
    files = inventory(report, phase, launch_pin)
    rows = report["rows"]
    require(isinstance(rows, list) and len(rows) == 4)
    keys = [safe(r["task_id"]) for r in rows]
    require(keys[0] == keys[1] < keys[2] == keys[3])
    attempts = []
    for i, arm in enumerate(ARMS):
        attempt = dict(id=f"{i // 2 + 1:02d}-{keys[i]}-{arm}", task_id=keys[i], arm=arm, repetition=1)
        same({k: rows[i][k] for k in attempt}, attempt)
        attempts.append(attempt)
    expected = {a["id"] for a in attempts}
    for path in files:
        folder, _, name = path.partition("/")
        if name in ("result.json", "start.json", "evidence/messages.json", COUNTS):
            require(folder in expected)
    sessions = set()
    slots = [slot(read, files, a, rows[i], sessions, i) for i, a in enumerate(attempts)]
    require(type(report["complete"]) is bool and report["partial"] is (not report["complete"]))
    require(report["complete"] is phase["passed"] and (not phase["passed"] or all(s["complete"] for s in slots)))
    same(report["all_external_checks_passed"], all(s["quality"] for s in slots) if report["complete"] else None)
    return dict(complete=report["complete"], slots=slots)


class PrivateParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid arguments. See --help.\n")


def main():
    parser = PrivateParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--report-sha256", required=True)
    parser.add_argument("--launch-sha256", required=True)
    args = parser.parse_args()
    try:
        require(args.snapshot.is_absolute())
        data = analyze(lambda name: read_file(args.snapshot / name), args.report_sha256, args.launch_sha256)
        print(json.dumps(data, indent=2, allow_nan=False))
    except (ValueError, KeyError, TypeError, AttributeError, OSError, OverflowError, RecursionError):
        raise SystemExit("Cannot analyze closed snapshot. Check pins, inventory and schema.") from None


if __name__ == "__main__":
    main()
