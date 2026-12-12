"""Private aggregate report. Never print task, answer, argument, or diagnostic text."""
from collections import Counter
import json
import statistics


def read(path, default=None):
    if path.is_file():
        return json.loads(path.read_text())
    return default


def union(parts):
    spans = []
    for part in parts:
        timing = part.get("time", {})
        start, end = timing.get("ran"), timing.get("completed")
        if type(start) is not int or type(end) is not int or not 0 <= start <= end:
            return None
        spans.append((start, end))
    total = frontier = 0
    for start, end in sorted(spans):
        total += max(0, end - max(start, frontier))
        frontier = max(frontier, end)
    return total / 1000


def known(values):
    values = list(values)
    return sum(values) if None not in values else None


def summarize(folder, expected):
    result = read(folder / "result.json", {})
    path = folder / "evidence/provider-request-counts.jsonl"
    hooks = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    valid = bool(hooks) and all(
        h.get("hook_sequence") == i and h.get("model_and_effort_match") is True
        and h.get("tool_inventory_matches_expected") is True and not h.get("capture_failed")
        and h.get("tool_schema_sha256") == h.get("tool_inventory_expected_sha256") == expected["schema_sha256"]
        and h.get("tool_names") == expected["tool_names"] and h.get("content_exported") is False
        for i, h in enumerate(hooks, 1))
    messages = read(folder / "evidence/messages.json")
    tools = [part for m in messages or [] if m.get("type") == "assistant"
             for part in m["content"] if part["type"] == "tool"]
    intervals = union(tools) if messages is not None and len(tools) == len(result.get("tools") or []) else None
    names = Counter(part["name"] for part in tools)
    grade = (folder / "grade-result.json").is_file() and "acceptance_checks_executed" in result
    row = {k: result.get(k) for k in ("observed_tokens", "known_observed_tokens", "session_tokens",
           "assistant_requests", "provider_tiers", "phases", "failed_commands", "failed_tool_calls",
           "acceptance_checks_executed", "regression_counts", "regression_nodes_match",
           "operational", "usage_complete", "container_cleanup_proven", "state_removed")}
    row.update(quality=result.get("quality") if grade else None, wire_valid=valid, hook_invocations=len(hooks),
               tool_union_seconds=intervals, tool_calls=names,
               by_tool_union_seconds={k: union(p for p in tools if p["name"] == k) for k in names},
               client_seconds=(result.get("phases") or {}).get("agent_interval_seconds"))
    for key in ("repeated_tool_fields_tokens_proxy", "raw_body_tokens_proxy", "first_seen_transmitted_function_calls"):
        row[key] = known(h.get(key) for h in hooks) if hooks else None
    row["complete"] = bool(valid and grade and result.get("operational") and result.get("usage_complete")
        and result.get("container_cleanup_proven") and result.get("state_removed")
        and result.get("assistant_requests") == len(hooks) and intervals is not None
        and row["repeated_tool_fields_tokens_proxy"] is not None and row["observed_tokens"] is not None)
    return row


def report(root, protocol, digest, evidence):
    phases = {}
    for name in ("freeze", "preflight", "launch"):
        folder = root / name
        receipt = read(folder / "phase.json", {})
        phases[name] = {"started": folder.exists(), "seconds": receipt.get("seconds"),
                        "stopped": (folder / "STOPPED.json").exists(), "verified": bool(
                            receipt.get("passed") and receipt.get("protocol_sha256") == digest
                            and receipt.get("evidence") == evidence(folder) and not (folder / "STOPPED.json").exists())}
    costs = (protocol or {}).get("prior_costs") or read(root / "freeze/prior-costs.json", [])
    rows = []
    for attempt in (protocol or {}).get("attempts", []):
        folder = root / "launch" / attempt["id"]
        expected = next(iter(protocol["inventory_expectations"].values()))[attempt["arm"]]
        row = dict(attempt, started=folder.exists())
        try:
            row.update(summarize(folder, expected))
        except (ValueError, KeyError, TypeError, OSError):
            row.update(complete=False, invalid_evidence=True)
        for phase in ("preflight", "launch"):
            row[phase + "_seconds"] = read(root / phase / (attempt["id"] + "-clock.json"), {}).get("seconds")
        rows.append(row)
    complete = len(rows) == 4 and all(p["verified"] for p in phases.values()) and all(r["complete"] for r in rows)
    # Charge all setup once. Never distribute missing or failed attempts as successes.
    measured = known(p["seconds"] for p in phases.values())
    rust_setup = read(root / "freeze/rust-setup.json", {}).get("seconds")
    if complete:
        overhead = measured - rust_setup - sum(r["launch_seconds"] + r["preflight_seconds"] for r in rows)
        for row in rows:
            for field in ("seconds", "observed_tokens"):
                share = known(None if c[field] is None else c[field] / (4 if c["scope"] == "shared" else 2)
                              for c in costs
                              if c["scope"] in ("shared", row["arm"]))
                current = (row["launch_seconds"] + row["preflight_seconds"] + overhead / 4
                           + (rust_setup / 2 if row["arm"] == "rust" else 0)
                           if field == "seconds" else row["observed_tokens"])
                row["charged_" + field] = known([current, share])
    comparisons = {}
    for metric in ("tool_union_seconds", "repeated_tool_fields_tokens_proxy", "observed_tokens",
                   "client_seconds", "launch_seconds", "charged_seconds", "charged_observed_tokens"):
        ratios = []
        for i in (0, 2):
            pair = {r["arm"]: r.get(metric) for r in rows[i:i + 2]}
            ratios.append(pair["rust"] / pair["native"] if complete and pair.get("native")
                          and pair.get("rust") is not None else None)
        comparisons[metric] = {"rust_over_native_in_task_order": ratios,
            "median": statistics.median(ratios) if None not in ratios else None,
            "sums": {arm: known(r.get(metric) for r in rows if r["arm"] == arm) if complete else None
                     for arm in ("rust", "native")}}
    output = {"protocol_sha256": digest, "phases": phases, "prior_costs": costs, "rows": rows,
              "rust_setup_seconds_in_freeze": rust_setup, "complete": complete,
              "all_external_checks_passed": all(r["quality"] for r in rows) if complete else None,
              "comparisons": comparisons, "strict_tool_provider_tokens": None, "provider_billing": None,
              "hidden_retries": None, "efficacy_claim_allowed": False}
    with (root / "report.json").open("x") as stream:
        json.dump(output, stream, indent=2, allow_nan=False)
    print(json.dumps({"complete": complete, "report": str(root / "report.json")}))
