"""Publish a reviewed V5-compatible aggregate report into a fresh directory."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median

SCHEDULE = ("rust", "native", "native", "rust")
TOOLS = ("shell", "execute", "cami_code_code_get", "read", "grep", "glob", "patch", "skill")
PRIOR = ("task_preparation", "admission", "release", "prior_stops")
PHASES = ("freeze", "preflight", "launch")
FLAGS = ("started", "complete", "grade_valid", "quality", "operational", "wire_valid",
         "usage_complete", "container_cleanup_proven", "state_removed", "regression_nodes_match")
USAGE = ("input", "output", "reasoning", "cache_read", "cache_write")
PROXY = ("repeated_tool_fields_tokens_proxy", "raw_body_tokens_proxy", "first_seen_transmitted_function_calls")
CATEGORIES = ("tool_definitions", "function_calls", "function_outputs", "instructions", "remaining_input")
COUNTS = ("assistant_requests", "hook_invocations", "observed_tokens", "known_observed_tokens",
          "failed_commands", "failed_tool_calls", "acceptance_checks_executed", *PROXY)
CLOCKS = ("preflight_seconds", "launch_seconds", "client_seconds", "tool_union_seconds")
DETAIL = ("source_copy_and_git_seconds", "container_launch_seconds", "startup_seconds",
          "offline_grading_seconds", "server_cleanup_seconds", "container_cleanup_seconds")
REGRESSION = ("collected", "executed", "passed", "failed", "error", "skipped", "xfailed", "xpassed")
METRICS = ("launch_seconds", "client_seconds", "tool_union_seconds", "observed_tokens",
           PROXY[0], "assistant_requests", "charged_seconds", "charged_observed_tokens",
           *USAGE, *CATEGORIES, PROXY[1], "strict_tool_provider_tokens")


def decode(raw):
    def unique(items):
        obj = dict(items)
        if len(obj) != len(items):
            raise ValueError
        return obj

    def finite(value):
        result = float(value)
        if not math.isfinite(result):
            raise ValueError
        return result

    return json.loads(raw, object_pairs_hook=unique, parse_constant=finite, parse_float=finite)


def sealed(path, digest):
    if path.is_symlink() or not path.is_file():
        raise ValueError
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest.lower():
        raise ValueError
    return data.decode("utf-8")


def number(x):
    return x if type(x) in (float, int) and math.isfinite(x) and x >= 0 else None


def count(x):
    return x if type(x) is int and x >= 0 else None


def flag(x):
    return x if type(x) is bool else None


def select(obj, keys, convert):
    return {k: convert((obj or {}).get(k)) for k in keys}


def total(values):
    values = list(values)
    return sum(values) if values and None not in values else None


def sends(lines, row):
    records = [decode(line) for line in lines.splitlines()]
    if row["wire_valid"] is not True or not records or len(records) != row["hook_invocations"] or len(records) != row["assistant_requests"]:
        raise ValueError
    result = []
    for i, h in enumerate(records, 1):
        if not (count(h.get("hook_sequence")) == i and h.get("schema") == "cami-wire-counts/1"
                and h.get("encoding") == "o200k_base" and h.get("content_exported") is False
                and not h.get("capture_failed") and h.get("hook_before_delivery") is True
                and h.get("model_and_effort_match") is True and h.get("tool_inventory_matches_expected") is True
                and h.get("tool_schema_sha256") == h.get("tool_inventory_expected_sha256")
                and h.get("tool_schema_sha256") == records[0].get("tool_schema_sha256")
                and digest(h.get("tool_schema_sha256"))):
            raise ValueError
        entry = select(h, PROXY, count)
        entry.update({k: count(h["categories"][k]["tokens_proxy"]) for k in CATEGORIES})
        if None in entry.values():
            raise ValueError
        result.append(entry)
    if any(sum(s[k] for s in result) != row[k] for k in PROXY):
        raise ValueError
    return result


def digest(value):
    return isinstance(value, str) and bool(re.fullmatch("[a-f0-9]{64}", value))


def project(r, slot):
    row = dict(task=slot // 2 + 1, arm=SCHEDULE[slot], strict_tool_provider_tokens=None,
               sends=None, counts_valid=None, invalid_evidence=r.get("invalid_evidence") is True)
    row.update(select(r, FLAGS, flag))
    row.update(select(r, COUNTS, count))
    row.update(select(r, CLOCKS, number))
    row.update(select(r.get("phases"), DETAIL, number))
    tokens = r.get("session_tokens") or {}
    row.update(select(tokens, USAGE[:3], count))
    row.update({"cache_" + k: v for k, v in select(tokens.get("cache"), ("read", "write"), count).items()})
    row["regression"] = select(r.get("regression_counts"), REGRESSION, count)
    calls, times = r.get("tool_calls") or {}, r.get("by_tool_union_seconds") or {}
    row["tools"] = {k: [count(calls.get(k)), number(times.get(k))] for k in TOOLS if k in calls or k in times}
    row["other_tools"] = len((calls.keys() | times.keys()) - set(TOOLS)) if calls or times or row["complete"] else None
    row.update(dict.fromkeys((*CATEGORIES, "charged_seconds", "charged_observed_tokens")))
    return row


def valid_row(r, row):
    reg = row["regression"]
    return (not row["invalid_evidence"]
            and None not in reg.values() and reg["collected"] == reg["executed"] > 0
            and reg["passed"] + reg["failed"] == reg["executed"]
            and not any(reg[k] for k in REGRESSION[4:]) and not (row["quality"] and reg["failed"])
            and not row["other_tools"] and row["acceptance_checks_executed"]
            and all(row[k] is True for k in FLAGS if k != "quality") and row["quality"] is not None
            and all(row[k] is not None for k in (*CLOCKS, *COUNTS))
            and row["assistant_requests"] == row["hook_invocations"] > 0
            and row["observed_tokens"] == row["known_observed_tokens"] == total(row[k] for k in USAGE)
            and isinstance(r.get("tool_calls"), dict) and isinstance(r.get("by_tool_union_seconds"), dict)
            and all(n and t is not None and t <= row["tool_union_seconds"] for n, t in row["tools"].values())
            and row["tool_union_seconds"] <= sum(round(t * 1000) for _, t in row["tools"].values()) / 1000
            and row["counts_valid"] is not False)


def phase(p):
    return dict(**select(p, ("verified", "stopped", "started"), flag), seconds=number(p.get("seconds")),
                issues=len(p["issues"]) if isinstance(p.get("issues"), list) else None,
                sealed=digest(p.get("sha256")) and p["sha256"] == p.get("expected_sha256"))


def charges(data, source):
    costs, rows = data["prior_costs"], data["rows"]
    measured = total(p["seconds"] for p in data["phases"].values())
    setup = data["rust_setup_seconds_in_freeze"]
    if not costs or not set(PRIOR) <= {c["phase"] for c in costs}:
        return False
    if measured is None or setup is None or any(c["scope"] is None for c in costs):
        return False
    overhead = measured - setup - sum(r["launch_seconds"] + r["preflight_seconds"] for r in rows)
    if overhead < 0:
        return False
    for row, original in zip(rows, source):
        base = row["launch_seconds"] + row["preflight_seconds"] + overhead / 4
        if row["arm"] == "rust":
            base += setup / 2
        for key, current in (("seconds", base), ("observed_tokens", row["observed_tokens"])):
            shares = [None if c[key] is None else c[key] / (4 if c["scope"] == "shared" else 2)
                      for c in costs if c["scope"] in ("shared", row["arm"])]
            expected = total([current, *shares])
            value = original.get("charged_" + key)
            if (value is None) != (expected is None) or (value is not None and
                    (number(value) is None or not math.isclose(value, expected))):
                return False
            row["charged_" + key] = number(value)
    return True


def compare(rows, key):
    a, b, c, d = (r[key] for r in rows)
    ratios = [rust / native if native and rust is not None else None for rust, native in ((a, b), (d, c))]
    return dict(rust_over_native=ratios, median=median(ratios) if None not in ratios else None,
                sums=dict(native=total([b, c]), rust=total([a, d])))


def analyze(report, extras):
    source = report["rows"]
    if len(source) != 4 or any(r.get("arm") != arm for r, arm in zip(source, SCHEDULE)):
        raise ValueError
    rows = [project(r, i) for i, r in enumerate(source)]
    for slot, pin, path in extras:
        if slot not in ("1", "2", "3", "4"):
            raise ValueError
        row = rows[int(slot) - 1]
        if row["counts_valid"] is not None:
            raise ValueError
        try:
            row["sends"] = sends(sealed(Path(path), pin), row)
            row.update({k: sum(s[k] for s in row["sends"]) for k in CATEGORIES})
            row["counts_valid"] = True
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            row["counts_valid"] = False
    phases = {k: phase(report.get("phases", {}).get(k, {})) for k in PHASES}
    costs = report.get("prior_costs")
    ledger = [dict(phase=c.get("phase") if c.get("phase") in PRIOR else None,
                   scope=c["scope"] if c.get("scope") in ("shared", "native", "rust") else None,
                   seconds=number(c.get("seconds")), observed_tokens=number(c.get("observed_tokens")))
              for c in costs] if isinstance(costs, list) else None
    data = dict(rows=rows, phases=phases, prior_costs=ledger, comparisons=None, efficacy_claim_allowed=False,
                hidden_retries=None, provider_billing=None, issues=len(report["issues"]) if isinstance(report.get("issues"), list) else None,
                rust_setup_seconds_in_freeze=number(report.get("rust_setup_seconds_in_freeze")))
    ids = [r.get("task_id") for r in source]
    ok = (report.get("complete") is True and report.get("partial") is False and report.get("issues") == []
          and digest(report.get("protocol_sha256")) and digest(report.get("controller_sha256"))
          and report["controller_sha256"] == report.get("expected_controller_sha256")
          and all(p["started"] and p["sealed"] and p["verified"] and p["stopped"] is False
                  and p["issues"] == 0 for p in phases.values())
          and all(isinstance(k, str) and k for k in ids) and ids[0] == ids[1] < ids[2] == ids[3]
          and all(r.get("id") == f'{i // 2 + 1:02d}-{ids[i]}-{row["arm"]}'
                  and count(r.get("repetition")) == 1 and valid_row(r, row)
                  for i, (r, row) in enumerate(zip(source, rows)))
          and report.get("all_external_checks_passed") is all(r["quality"] for r in rows)
          and all(all(k in c and (c[k] is None or number(c[k]) is not None)
                      for k in ("seconds", "observed_tokens")) for c in costs or [])
          and charges(data, source))
    if ok:
        data["comparisons"] = {k: compare(rows, k) for k in METRICS}
    else:
        for row in rows:
            row["charged_seconds"] = row["charged_observed_tokens"] = None
    return data


def main():
    from chart import render
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--counts", nargs=3, action="append", default=[], metavar=("SLOT", "SHA256", "PATH"))
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        data = analyze(decode(sealed(args.report, args.sha256)), args.counts)
        results = json.dumps(data, indent=2, allow_nan=False)
        html = render(data)
        args.out.mkdir(mode=0o700)
        for name, body in (("results.json", results), ("index.html", html)):
            with (args.out / name).open("x", encoding="utf-8") as stream:
                stream.write(body + "\n")
    except (ValueError, KeyError, TypeError, AttributeError, OSError, OverflowError, RecursionError):
        raise SystemExit("Cannot publish. Check sealed inputs, schema and fresh output directory.") from None


if __name__ == "__main__":
    main()
