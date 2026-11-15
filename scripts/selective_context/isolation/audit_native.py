"""Audit final native observations once; distinguish structural proxies from useful edits."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[3]
RUN = ROOT / "runs/selective-isolated"
REPORT = ROOT / "reports/selective-context-20261115/isolated"


def load(path):
    return json.loads(path.read_text())


def audit_attempt(target):
    evidence = target / "session/evidence"
    if not (evidence / "messages.json").exists():
        return {"export_available": False}
    messages = load(evidence / "messages.json")
    assert len({m["id"] for m in messages}) == len(messages), "duplicate final message IDs"
    audits = (
        [
            json.loads(line)
            for line in (evidence / "context-projection.jsonl").read_text().splitlines()
        ]
        if (evidence / "context-projection.jsonl").exists()
        else []
    )
    tools = Counter()
    reads = Counter()
    native_ranges = []
    chars = 0
    before_mutation = 0
    first_mutation = None
    initial = audits[0].get("selectedBlocks", []) if audits else []
    packet_ranges = [(b["path"], b["first"], b["last"]) for b in initial]
    full_coverage = 0
    for message in messages:
        for part in message.get("content", []):
            if part.get("type") != "tool":
                continue
            name = part.get("name", "unknown")
            tools[name] += 1
            state = part.get("state", {})
            arguments = state.get("input", {})
            text = "".join(
                p.get("text", "") for p in state.get("content", []) if p.get("type") == "text"
            )
            chars += len(text)
            if name in {"patch", "edit", "write"} and first_mutation is None:
                first_mutation = {
                    "message_id": message["id"],
                    "name": name,
                    "message_created_ms": message.get("time", {}).get("created"),
                }
            elif first_mutation is None:
                before_mutation += len(text)
            if name == "read":
                reads[json.dumps(arguments, sort_keys=True)] += 1
                match = re.match(r"Read file (.+), lines (\d+)-(\d+)\n", text)
                if match:
                    path, first, last = (
                        match.group(1).removeprefix("/workspace/"),
                        int(match.group(2)),
                        int(match.group(3)),
                    )
                    native_ranges.append({"path": path, "first": first, "last": last})
                    full_coverage += any(
                        p == path and a <= first <= last <= b for p, a, b in packet_ranges
                    )
    return {
        "export_available": True,
        "assistant_requests": sum(m["type"] == "assistant" for m in messages),
        "tools": dict(tools),
        "native_read_calls": sum(reads.values()),
        "repeated_identical_read_arguments": sum(n - 1 for n in reads.values()),
        "native_read_intervals": native_ranges,
        "reads_geometrically_covered_by_initial_packet": full_coverage,
        "tool_output_chars": chars,
        "tool_output_chars_before_first_named_mutation": before_mutation,
        "first_named_mutation": first_mutation,
        "hook_requests": len(audits),
        "hook_elapsed_ms": sum(a.get("elapsedMs", 0) for a in audits),
        "removed_intervals": sum(len(a.get("removals", [])) for a in audits),
        "sum_request_before_bytes": sum(a["beforeBytes"] for a in audits)
        if audits and all("beforeBytes" in a for a in audits)
        else None,
        "sum_request_after_bytes": sum(a["afterBytes"] for a in audits)
        if audits and all("afterBytes" in a for a in audits)
        else None,
        "retrieval_modes": dict(Counter(a.get("retrievalMode", "plain") for a in audits)),
        "initial_packet_proxy_tokens": audits[0].get("packetTokens") if audits else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=["development-v2", "final", "warm"], required=True)
    args = parser.parse_args()
    protocol = load(REPORT / args.phase / "protocol.json")
    rows = []
    for attempt in protocol["attempts"]:
        target = RUN / args.phase / "attempts" / attempt["id"]
        if not (target / "timing.json").exists():
            continue
        rows.append({**attempt, **audit_attempt(target)})
    result = {
        "schema": "cami-native-cost-audit/1",
        "phase": args.phase,
        "rows": rows,
        "limits": [
            "Counts use final uniquely identified native messages, not streaming deltas.",
            "A first patch/edit/write is a named-tool proxy; shell edits may precede it. This is not time to first useful edit.",
            "Geometric interval coverage does not prove byte identity, currentness, usefulness or a causal saved read.",
            "Before/after bytes describe projected request messages, not provider token usage or wire totals. Source injection can increase them.",
            "Full quality is checked independently on final/stage source; no grading of every edit prefix is claimed.",
        ],
    }
    (REPORT / args.phase / "native-cost-audit.json").write_text(json.dumps(result, indent=2) + "\n")
    print("audited", len(rows), "attempts")


if __name__ == "__main__":
    main()
