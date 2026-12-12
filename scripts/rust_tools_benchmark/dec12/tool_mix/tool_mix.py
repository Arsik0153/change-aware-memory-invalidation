"""Offline call mix for a separately authorized, closed four-slot copy."""

from collections import Counter
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "round_costs"))
import round_costs as costs


def simple(words):
    """Recognize command purpose, without interpreting arguments as a program."""
    if re.fullmatch(r"PYTHONPATH=[\w./:-]+", words[0]):
        words = words[1:]
        if not words or words[0] not in ("python", "python3", "pytest"):
            return "unknown"
    name, *args = words
    if (name == "pytest" or (name in ("python", "python3") and args[:2] in (
            ["-m", "pytest"], ["-m", "unittest"])) or words[:2] in (["go", "test"], ["cargo", "test"])):
        return "shell_test"
    if name == "git" and args:
        if args[0] == "status" and set(args[1:]) <= {"--short", "-s", "--porcelain"}:
            return "shell_inspect"
        if args[0] == "diff" and set(args[1:]) <= {"--check", "--stat", "--name-only", "--cached"}:
            return "shell_inspect"
    if name == "sed" and len(args) >= 2 and args[0] == "-n" and re.fullmatch(r"\d+(,\d+)?p", args[1]):
        if all(not a.startswith("-") for a in args[2:]):
            return "shell_inspect"
    options = {
        "ls": {"-a", "-l", "-al", "-la"}, "pwd": set(), "cat": {"-n"},
        "head": {"-n"}, "tail": {"-n"}, "rg": {"-n", "-l", "-i", "--files"},
        "grep": {"-n", "-l", "-i", "-r"}, "wc": {"-l", "-c"},
    }
    if name in options and all(not a.startswith("-") or a in options[name]
                               or (name in ("head", "tail") and re.fullmatch(r"-\d+", a)) for a in args):
        return "shell_inspect"
    return "unknown"


# Small grammar. Only literal words, single-quoted arguments and two connectors.
# A quoted separator stays an argument. Reject unsupported syntax as a whole.
TOKEN = re.compile(r"[ \t]+|;|&&|[\w/.:,=+@-]+|'[^'\r\n\x00]*'")


def shell(command):
    if not isinstance(command, str):
        return "unknown"
    kinds, words = set(), []
    pos = 0
    while pos < len(command):
        match = TOKEN.match(command, pos)
        if not match:
            return "unknown"
        token = match.group()
        pos = match.end()
        if token.isspace():
            continue
        if token in (";", "&&"):
            if not words:
                return "unknown"
            kinds.add(simple(words))
            words = []
        else:
            if pos < len(command) and command[pos] not in " \t;&":
                return "unknown"
            words.append(token.strip("'"))
    if not words:
        return "unknown"
    kinds.add(simple(words))
    if "unknown" in kinds:
        return "unknown"
    return "mixed" if len(kinds) > 1 else kinds.pop()


def classify(part):
    name = part["name"]
    if name == "cami_code_code_get":
        return "rust_read"
    if name in ("read", "grep", "glob"):
        return "native_read"
    if name == "shell":
        payload = part["state"].get("input")
        return shell(payload.get("command") if isinstance(payload, dict) else None)
    if name == "execute":
        return "unknown"
    return "patch" if name == "patch" else "other"


def partition(calls):
    """Disjoint milliseconds by active class set, also counting same-class concurrency."""
    events = []
    for kind, (start, end) in calls:
        if start < end:
            events.extend(((start, 1, kind), (end, -1, kind)))
    active, buckets = Counter(), Counter()
    previous = concurrent = 0
    for t, delta, kind in sorted(events):
        if active and t > previous:
            buckets["+".join(sorted(active))] += t - previous
            if active.total() > 1:
                concurrent += t - previous
        active[kind] += delta
        if not active[kind]:
            del active[kind]
        previous = t
    return dict(buckets), concurrent


def summarize(messages, slot):
    parts = [p for m in messages if m["type"] == "assistant" for p in m["content"] if p["type"] == "tool"]
    calls = [(classify(p), costs.interval(p, "ran")) for p in parts]
    buckets, overlap = partition(calls)
    totals = slot["analysis"]["totals"]
    costs.same(sum(buckets.values()) / 1000, totals["tool_union_seconds"])
    costs.same(overlap > 0, totals["tools_overlap"])
    records = []
    for p, (kind, (start, end)) in zip(parts, calls):
        record = dict(kind=kind, elapsed_ms=end-start)
        if p["name"] == "shell":
            metadata = p["state"].get("metadata")
            code = metadata.get("exit") if isinstance(metadata, dict) else None
            record["nonzero_exit"] = code != 0 if type(code) is int else None
        records.append(record)
    return dict(slot=slot["slot"], arm=slot["arm"], calls=records, disjoint_ms=buckets,
                concurrent_ms=overlap, union_ms=sum(buckets.values())), calls


def bounds(calls, rust_ms, native_ms):
    target = native_ms / 2

    def remove(kinds):
        remaining, _ = partition([(k, span) for k, span in calls if k not in kinds])
        wall = sum(remaining.values())
        return dict(max_saved_ms=rust_ms-wall, remaining_ms=wall, gap_ms=wall-target)

    return dict(target_ms=target, reads=remove({"rust_read"}),
                reads_and_inspection=remove({"rust_read", "shell_inspect"}))


def analyze(read, report_pin, launch_pin):
    # Only reuse the exact bytes verified by round_costs. Never reopen evidence.
    retained = {}

    def capture(name):
        raw = read(name)
        if name == "report.json" or name.endswith("/evidence/messages.json"):
            retained[name] = raw
        return raw

    verified = costs.analyze(capture, report_pin, launch_pin)
    costs.require(verified["complete"] and all(s["state"] == "passed" for s in verified["slots"]))
    rows = costs.decode(retained["report.json"])["rows"]
    slots, timelines = [], []
    for row, slot in zip(rows, verified["slots"], strict=True):
        messages = costs.decode(retained["launch/" + row["id"] + "/evidence/messages.json"])
        summary, calls = summarize(messages, slot)
        slots.append(summary)
        timelines.append(calls)
    for rust, native in ((0, 1), (3, 2)):
        slots[rust]["bounds"] = bounds(timelines[rust], slots[rust]["union_ms"], slots[native]["union_ms"])
    return dict(slots=slots)


def main():
    parser = costs.PrivateParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--report-sha256", required=True)
    parser.add_argument("--launch-sha256", required=True)
    args = parser.parse_args()
    try:
        costs.require(args.snapshot.is_absolute())
        data = analyze(lambda name: costs.read_file(args.snapshot / name), args.report_sha256, args.launch_sha256)
        print(json.dumps(data, indent=2, allow_nan=False))
    except (ValueError, KeyError, TypeError, AttributeError, OSError, OverflowError, RecursionError):
        raise SystemExit("Cannot verify complete successful snapshot or tool intervals.") from None


if __name__ == "__main__":
    main()
