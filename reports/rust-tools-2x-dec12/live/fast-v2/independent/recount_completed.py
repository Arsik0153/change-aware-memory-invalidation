"""Independent aggregate recount. Run ONLY after all trial evidence writers stop.

No runner imports, subprocesses, Docker, credentials, raw diagnostic text, or models.
Tool payloads are inspected in memory for classification; never included in output.
"""
import argparse
import collections
import hashlib
import json
import math
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
PROTOCOL = ROOT / "runs/dec12-live-fast-freeze/protocol.json"
PROTOCOL_SHA = "23905874f8c5931afe857d5a77e1c3dced768fce40a7ffcf4ca13eecb51bea83"


def load(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def union(intervals):
    merged = []
    for start, end in sorted(intervals):
        assert end >= start
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return sum(b - a for a, b in merged) / 1000


def usage(message):
    t = message.get("tokens", {})
    values = {key: t.get(key) for key in ("input", "output", "reasoning")}
    values.update(cache_read=t.get("cache", {}).get("read"), cache_write=t.get("cache", {}).get("write"))
    valid = all(type(x) in (int, float) and math.isfinite(x) and x >= 0 for x in values.values())
    return values if valid else None


def known_sum(values):
    values = list(values)
    return sum(values) if all(value is not None for value in values) else None


def text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(text(item) for item in value)
    if isinstance(value, dict):
        return value.get("text", "") if value.get("type") == "text" else ""
    return ""


def category(name, state):
    if name in ("read", "grep", "glob", "code_tools_code_get"):
        return "acquisition"
    if name in ("patch", "edit", "write", "code_tools_code_apply"):
        return "mutation"
    if name != "shell":
        return "other"
    command = state.get("input", {}).get("command", "")
    if re.search(r"\bwrite_(?:text|bytes)\b|\bsed\s+-i\b|\bapply_patch\b|(?<![=>])>(?![=>])", command):
        return "shell_possible_write"
    if re.search(r"\b(?:pytest|tox|unittest)\b", command):
        return "shell_test"
    if re.search(r"(?:^|[;&|]\s*|\s)(?:rg|ls|find|cat|head|tail|sed|grep)\b|\bgit\s+(?:diff|show)\b", command):
        return "shell_inspection"
    return "shell_other"


def source_paths(part, output):
    # One observation per file/call. Repeats include valid continuation/freshness work.
    paths = set()
    arguments = part.get("state", {}).get("input", {})
    if part["name"] == "read" and isinstance(arguments.get("path"), str):
        paths.add(arguments["path"].removeprefix("/workspace/"))
    if part["name"] == "code_tools_code_get":
        for item in arguments.get("files", []):
            if isinstance(item.get("path"), str):
                paths.add(item["path"].removeprefix("/workspace/"))
        # Fast file table precedes evidence units; stop at the first non-table line.
        for line in output.splitlines():
            match = re.fullmatch(r'F\d+ path=("(?:[^"\\]|\\.)*") sha256=[a-f0-9]{64}', line)
            if not match:
                break
            paths.add(json.loads(match.group(1)))
    return paths


def audit_attempt(attempt, task, folder):
    row = {"id": attempt["id"], "arm": attempt["arm"], "task": attempt["task_id"]}
    if not folder.exists():
        return {**row, "status": "not_started", "normalized_tokens": None, "quality": None}
    result = load(folder / "result.json")
    row.update(status="complete" if result.get("operational") else "operational_failure",
               operational=result.get("operational"), original_quality=result.get("quality"),
               phases=result.get("phases"), full_seconds=load(folder / "timing.json")["seconds"],
               result_sha256=sha(folder / "result.json"), usage_complete=result.get("usage_complete"),
               container_cleanup=result.get("container_cleanup_proven"), private_state_removed=result.get("state_removed"))
    assert not (folder / "private-state").exists()
    for field in ("container_cleanup", "private_state_removed"):
        assert row[field] is True
    if (folder / "extended-timing.json").exists():
        row["extended_timing"] = load(folder / "extended-timing.json")
    if (folder / "grade-result.json").exists():
        grade = load(folder / "grade-result.json")
        process = load(folder / "grade-process.json")
        correct = (process["returncode"] == 0 and grade.get("quality") is True and grade.get("acceptance") is True
                   and grade.get("acceptance_checks_executed") == task["expected_acceptance_checks"]
                   and grade["regression"]["counts"] == task["expected_regression_counts"]
                   and grade["regression"]["nodeids"] == task["expected_regression_nodeids"])
        row.update(quality=correct, semantic_checks=grade.get("acceptance_checks_executed"),
                   regression_counts=grade.get("regression", {}).get("counts"), grade_sha256=sha(folder / "grade-result.json"))
        assert correct == result["quality"]
    else:
        row["quality"] = None
    messages_path = folder / "evidence/messages.json"
    if not messages_path.exists():
        return {**row, "normalized_tokens": None, "model_rounds": None, "message_export_available": False}
    messages = load(messages_path)
    assert len({m["id"] for m in messages}) == len(messages), "Duplicate exported message IDs"
    assistant = [m for m in messages if m["type"] == "assistant"]
    assert all(m.get("model") == {"providerID": "openai", "id": "gpt-6.1-sol", "variant": "high"} for m in assistant)
    assert [m["text"] for m in messages if m["type"] == "user"] == [t["prompt"] for t in task["turns"]]
    components = [usage(m) for m in assistant]
    complete_usage = bool(components) and all(t is not None for t in components)
    summed = {key: sum(t[key] for t in components) for key in components[0]} if complete_usage else None
    session = load(folder / "evidence/session.json")
    session_components = usage(session)
    reconciled = complete_usage and summed == session_components
    if result.get("usage_complete"):
        assert reconciled and sum(summed.values()) == result["observed_tokens"]
        assert all(m["time"].get("completed") and not m.get("error") for m in assistant)
    total = sum(summed.values()) if reconciled and result.get("usage_complete") else None
    tools, file_reads = [], collections.Counter()
    for index, message in enumerate(assistant):
        for part in message.get("content", []):
            if part.get("type") != "tool":
                continue
            state, tm, name = part.get("state", {}), part.get("time", {}), part["name"]
            output = text(state.get("content", state.get("output", "")))
            kind = category(name, state)
            intervals = (tm["ran"], tm["completed"]) if all(k in tm for k in ("ran", "completed")) else None
            paths = source_paths(part, output)
            file_reads.update(paths)
            arguments = state.get("input", {})
            item = {"name": name, "category": kind, "round": index,
                    "interval": intervals, "created": tm.get("created"), "status": state.get("status"),
                    "exit": state.get("metadata", {}).get("exit") if name == "shell" else None,
                    "missing_items": len(re.findall(r"status=not_found", output)),
                    "argument_json_bytes": len(json.dumps(arguments, ensure_ascii=False).encode()),
                    "output_text_bytes": len(output.encode()), "observed_files": len(paths)}
            tools.append(item)
    all_intervals = [t["interval"] for t in tools if t["interval"] is not None]
    first_mutation = next((t for t in tools if t["category"] == "mutation"), None)
    first_time = first_mutation["interval"][0] if first_mutation and first_mutation["interval"] else None
    users = [m for m in messages if m["type"] == "user"]
    idles = [m for m in messages if m["type"] == "idle"]
    user_start = users[0]["time"]["created"] if users else None
    user_end = idles[-1]["time"]["created"] if idles else None
    preedit_lower = sum(sum(t.values()) for m, t in zip(assistant, components)
                        if t is not None and first_time is not None and m["time"].get("completed", float("inf")) < first_time)
    preedit_upper = sum(sum(t.values()) for t in components[:first_mutation["round"] + 1] if t is not None) if first_mutation else None
    row.update(message_export_available=True, messages_sha256=sha(messages_path), model_rounds=len(assistant),
               normalized_tokens=total, token_components=summed, usage_session_reconciled=bool(reconciled),
               tools_by_name=dict(collections.Counter(t["name"] for t in tools)),
               tools_by_category=dict(collections.Counter(t["category"] for t in tools)),
               rounds_by_category={key: len({t["round"] for t in tools if t["category"] == key}) for key in {t["category"] for t in tools}},
               tool_execution_union_seconds=union(all_intervals),
               tool_execution_sum_seconds=sum(b-a for a,b in all_intervals)/1000,
               category_union_seconds={key: union([t["interval"] for t in tools if t["category"] == key and t["interval"] is not None]) for key in {t["category"] for t in tools}},
               tool_time_unknown_count=sum(t["interval"] is None for t in tools),
               fatal_tool_errors=sum(t["status"] == "error" for t in tools),
               failed_shell_commands=sum(t["exit"] is not None and t["exit"] != 0 for t in tools),
               missing_item_records=sum(t["missing_items"] for t in tools),
               explicit_read_paths_or_returned_table_observations_proxy=dict(sorted(file_reads.items())),
               repeated_read_path_observations_including_continuations_proxy=sum(max(n-1,0) for n in file_reads.values()),
               tool_argument_json_bytes=sum(t["argument_json_bytes"] for t in tools),
               tool_output_text_bytes=sum(t["output_text_bytes"] for t in tools),
               first_mutation_attempt_seconds_from_user=(first_time-user_start)/1000 if first_time is not None and user_start is not None else None,
               first_mutation_round=(first_mutation["round"]+1) if first_mutation else None,
               normalized_tokens_before_mutation_round_lower=preedit_lower if first_mutation else None,
               normalized_tokens_through_mutation_round_upper=preedit_upper,
               user_to_idle_seconds=(user_end-user_start)/1000 if user_start is not None and user_end is not None else None,
               compaction_records=sum(m["type"] == "compaction" for m in messages))
    if row["user_to_idle_seconds"] is not None:
        row["outside_tool_execution_user_wait_seconds"] = row["user_to_idle_seconds"] - row["tool_execution_union_seconds"]
    counter = folder / "evidence/provider-request-counts.jsonl"
    if counter.exists():
        records = [json.loads(line) for line in counter.read_text().splitlines()]
        row["wire"] = {"requests": len(records), "sha256": sha(counter),
                       "all_inventories_match": bool(records) and all(r.get("tool_inventory_matches_expected") is True for r in records),
                       "full_raw_body_tokens_proxy": known_sum(r.get("raw_body_tokens_proxy") for r in records),
                       "tool_fields_repeated_tokens_proxy": known_sum(r.get("repeated_tool_fields_tokens_proxy") for r in records),
                       "first_seen_transmitted_call_tokens_proxy": known_sum(r.get("first_seen_transmitted_function_calls_tokens_proxy") for r in records),
                       "hook_pre_record_seconds": known_sum(r.get("hook_pre_record_seconds") for r in records),
                       "categories_tokens_proxy": {key: known_sum(r.get("categories", {}).get(key, {}).get("tokens_proxy") for r in records)
                                                   for key in ("instructions", "tool_definitions", "function_calls", "function_outputs", "remaining_input")}}
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--writers-stopped", action="store_true", required=True)
    args = parser.parse_args()
    assert re.fullmatch(r"[a-z0-9-]+", args.label)
    assert sha(PROTOCOL) == PROTOCOL_SHA
    p = load(PROTOCOL)
    assert load(args.run / "protocol-binding.json")["protocol_sha256"] == PROTOCOL_SHA
    assert load(PROTOCOL.with_name("seal.json"))["sha256"] == PROTOCOL_SHA
    for field in ("runtime_pins", "dec12_source_pins", "source_pins"):
        for name, expected in p[field].items():
            path = Path(name) if Path(name).is_absolute() else ROOT / name
            assert sha(path) == expected, str(path)
    amendment_binding = load(args.run / "amendment-binding.json")
    amendment_path = ROOT / "runs/dec12-live-recovery-v2-amendment/amendment.json"
    amendment = load(amendment_path)
    assert sha(amendment_path) == amendment_binding["amendment_sha256"] == load(amendment_path.with_name("seal.json"))["sha256"]
    assert amendment_binding["protocol_sha256"] == PROTOCOL_SHA
    assert sha(ROOT / "scripts/rust_tools_benchmark/dec12/recovery_v2.py") == amendment["overlay_sha256"]
    previous_path = Path(amendment["previous_amendment"]["path"])
    previous = load(previous_path)
    assert sha(previous_path) == amendment["previous_amendment"]["sha256"]
    assert sha(ROOT / "scripts/rust_tools_benchmark/dec12/recovery.py") == previous["overlay_sha256"]
    assert amendment["schedule"] == previous["schedule"] == p["attempts"]
    tasks = {t["id"]: t for t in p["tasks"]}
    for task in tasks.values():
        for name, expected in task["asset_hashes"].items():
            assert sha(Path(name)) == expected, name
    rows = [audit_attempt(a, tasks[a["task_id"]], args.run/a["id"]) for a in p["attempts"]]
    pairs = []
    for task in p["tasks"]:
        pair = {r["arm"]:r for r in rows if r["task"] == task["id"]}
        n,r = pair["native"], pair["rust"]
        ratio = lambda key: r.get(key)/n[key] if r.get(key) is not None and n.get(key) else None
        pairs.append({"task":task["id"], "quality_native":n.get("quality"), "quality_rust":r.get("quality"),
                      "full_ratio_rust_native":ratio("full_seconds"), "tokens_ratio_rust_native":ratio("normalized_tokens"),
                      "client_ratio_rust_native": r.get("phases", {}).get("agent_interval_seconds")/n["phases"]["agent_interval_seconds"]
                      if r.get("phases", {}).get("agent_interval_seconds") is not None and n.get("phases", {}).get("agent_interval_seconds") else None})
    resources = load(args.run / "resource-monitor.json")
    network_cleanup = list(args.run.glob("network-*/network-cleanup.json"))
    assert len(network_cleanup) == 1
    assert all(r.get("returncode") == 0 or r.get("absent") is True for r in load(network_cleanup[0]))
    result = {"schema":"cami-dec12-independent-completed-recount/1", "audit_script_sha256":sha(Path(__file__)),
              "protocol_sha256":PROTOCOL_SHA, "amendment_sha256":sha(amendment_path),
              "original_pins_and_task_assets_unchanged":True,
              "run":str(args.run.resolve()), "attempts":rows, "pairs":pairs,
              "total_normalized_tokens":known_sum(r.get("normalized_tokens") for r in rows),
              "invocation_workflow":load(args.run / "invocation-workflow.json"),
              "resources": {"samples":len(resources),
                            "minimum_available_MiB":min(r["MemAvailable"] for r in resources)/2**20 if resources else None,
                            "minimum_free_disk_GiB":min(r["free_disk_bytes"] for r in resources)/2**30 if resources else None,
                            "maximum_memory_PSI_full_avg10":max(r.get("memory_psi_full_avg10_percent",0) for r in resources) if resources else None,
                            "telemetry_complete":all(r.get("telemetry_complete") is True for r in resources),
                            "stopped":(args.run/"STOPPED.json").exists()},
              "network_cleanup_receipt_passed":True,
              "strict_tool_provider_tokens":None,
              "limits":["Two disclosed tasks and one session per arm do not establish stable 2x; all attempts retained.",
                        "Tool category unions may overlap and must not be added; outside-tool time includes inference/transport/queue/runtime, not pure model CPU.",
                        "Wire values use o200k_base proxy. Independently summable saved counters cannot be independently re-tokenized without live bodies; categories are not additive.",
                        "First mutation covers direct mutation-tool attempts, not proof of durable production change; shell writes require separate manual review. Shell categories are command-syntax heuristics. Within-round token attribution is bounded only.",
                        "Read-path repeats are explicit requested paths plus leading fast file tables; they can include directories, errors, deferred requests and valid continuation/freshness, and exclude unparsed shell reads. They are not source-byte loads or unnecessary-reread counts.",
                        "Original provider raw missing fields may normalize to zero in OpenCode. Hidden retries, immutable remote weights and provider billing remain unknown."]}
    target=HERE/(args.label+"-recount.json")
    if target.exists():
        assert load(target)==result,"Do not replace an earlier independent recount"
    else:
        target.write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n")
    print(json.dumps({"report":str(target),"sha256":sha(target),"complete_quality_pairs":sum(p["quality_native"] is True and p["quality_rust"] is True for p in pairs)},indent=2))


if __name__ == "__main__":
    main()
