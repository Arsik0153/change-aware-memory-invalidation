"""Check restoration against successful original solves in a trusted, local records.json."""

import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import tempfile

from integrations.opencode import task_replay as replay


def prepare(row, root):
    protocol = Path(row["protocol"]).read_bytes()
    attempt = Path(row["study"]) / "run" / row["id"] / "attempt"
    if (
        replay.digest(protocol) != row["sha256"]
        or replay.digest((attempt / "result.json").read_bytes()) != row["result_hash"]
    ):
        raise ValueError("study evidence changed")
    (task,) = json.loads(protocol)["tasks"]
    (turn,) = task["turns"]
    before, after = root / "before", root / "after"
    ignore = shutil.ignore_patterns(".git", ".pytest_cache")
    shutil.copytree(task["fixture"], before, symlinks=True, ignore=ignore)
    shutil.copytree(attempt / "workspace", after, symlinks=True, ignore=ignore)
    inputs = turn["prompt"], row["context"]
    initial, final = replay.inventory(before), replay.inventory(after)
    key = replay.identity(initial, *inputs)
    changed = {n for n in initial.keys() | final.keys() if initial.get(n) != final.get(n)}
    if (
        key != row["identity"]
        or task["id"] != row["key"]
        or changed != {n for n in row["files"] if ".pytest_cache" not in Path(n).parts}
    ):
        raise ValueError("inputs or changed files differ from original record")
    return before, after, inputs, final, {n for n in changed if n.startswith(("test/", "tests/"))}


def restore(before, inputs, cache, out, pin):
    result = replay.materialize(before, *inputs, cache, out, solution_sha256=pin)
    if result["status"] != "candidate_requires_grading" or result["model_calls"]:
        raise ValueError("expected an ungraded exact candidate")
    return replay.inventory(out)


def measure(records):
    counts = {"src": Counter(), "solution": Counter()}
    first = {}
    with tempfile.TemporaryDirectory() as tmp:
        for index, row in enumerate(sorted(records, key=lambda row: row["ts"])):
            if row["arm"] != "original" or not row["quality"]:
                continue
            root = Path(tmp) / str(index)
            before, after, inputs, final, tests = prepare(row, root)
            # Independent recording trials can have different solutions to identical inputs.
            cache, pins = root / "cache", {}
            key = row["identity"]
            for mode, count in counts.items():
                solution = mode == "solution"
                count["solves"] += 1
                try:
                    receipt = replay.record(before, after, *inputs, cache, solution=solution)
                except ValueError as error:
                    if solution or str(error) != "no source changes to remember":
                        raise
                else:
                    count["recorded"] += 1
                    pins[mode] = receipt["solution_sha256"] if solution else None
                    restored = restore(before, inputs, cache, root / mode, pins[mode])
                    count["exact"] += restored == final
                    if tests:
                        count["all_test_changes"] += all(
                            restored.get(n) == final.get(n) for n in tests
                        )
                # Compare later inputs to the first solution, never to the later model's edits.
                if key in first:
                    origin, digests, expected = first[key]
                    count["repeats"] += 1
                    if mode in digests:
                        out = root / ("repeat-" + mode)
                        candidate = restore(before, inputs, origin, out, digests[mode])
                        count["replayed"] += 1
                        count["repeat_exact"] += candidate == expected
            first.setdefault(key, (cache, pins, final))
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records", type=Path)
    manifest = parser.parse_args().records.read_bytes()
    print(
        json.dumps(
            {"records_sha256": replay.digest(manifest), **measure(json.loads(manifest))}, indent=2
        )
    )
