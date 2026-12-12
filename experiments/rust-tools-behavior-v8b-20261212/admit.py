"""Verify sealed tasks with real_cases.grade. Only --docker emits a live catalog."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
PRIVATE = ROOT / "runs/dec12-behavior-v8b-admission"
FROZEN = PRIVATE / "frozen"
SEAL = PRIVATE / "seal.json"
ADAPTER = ROOT / "scripts/rust_tools_benchmark/real_cases.py"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    with path.open("x") as stream:
        json.dump(data, stream, sort_keys=True, indent=2, ensure_ascii=False)
        stream.write("\n")
    path.chmod(0o400)


def verify(digest):
    if not __debug__:
        raise ValueError("enable assertions")
    assert PRIVATE.resolve() == PRIVATE and not FROZEN.is_symlink() and not SEAL.is_symlink()
    if sha(SEAL) != digest:
        raise ValueError("use the original seal")
    assert SEAL.stat().st_nlink == 1 and not FROZEN.stat().st_mode & 0o222
    assert PRIVATE.stat().st_mode & 0o777 == 0o700
    assert sha(Path(__file__)) == sha(FROZEN / "admit.py")
    assert sha(ADAPTER) == sha(FROZEN / "real_cases.py")
    assert all(not p.is_symlink() and not p.stat().st_mode & 0o222 for p in FROZEN.rglob("*"))
    actual = {str(p.relative_to(FROZEN)): sha(p) for p in FROZEN.rglob("*") if p.is_file()}
    assert actual == {k: v["sha256"] for k, v in read(SEAL)["files"].items()}


def baseline(task):
    nodes = task["expected_regression_nodeids"]
    assert isinstance(nodes, list) and nodes and all(isinstance(n, str) and n for n in nodes)
    assert task["protected_test_nodeids"] == nodes and len(set(nodes)) == len(nodes)
    n = len(nodes)
    counts = task["expected_regression_counts"]
    assert counts == dict(collected=n, executed=n, passed=n, failed=0, skipped=0, xfailed=0,
                          xpassed=0, error=0) and all(type(v) is int for v in counts.values())
    total = task["expected_acceptance_checks"]
    assert type(total) is int and total > 0


def validate(tasks, cases):
    assert sorted(t["id"] for t in tasks) == ["behavior-v8b-01", "behavior-v8b-02"]
    assert len({t["repository"] for t in tasks}) == 2
    assert all(t["runtime_image"] == "sha256:48d217b06a6faa1e0fb66126cdc54b539a04e748056722299e66b225655d93aa" for t in tasks)
    for task in tasks:
        baseline(task)
        assert task["kind"] == "repository" and task["require_source_unchanged"] is False
        assert re.fullmatch("sha256:[a-f0-9]{64}", task["runtime_image"])
        assert task["fixture"] == str(PRIVATE / "admitted" / task["id"] / "fixture")
        assert task["symlinks"] == {} and "reviewed_controls" not in task
        source = FROZEN / task["id"] / "source"
        assert cases.inventory(source, {}) == task["fixture_inventory"]
        prefix = cases.relative_name(task["source_prefix"])
        assert prefix.parts and (source / prefix).is_dir()
        assert not any(part.lower() in ("agents.md", "claude.md", ".opencode", "opencode.json", "opencode.jsonc")
                       for name in task["fixture_inventory"] for part in Path(name).parts)
        turn, = task["turns"]
        assert set(turn) == {"prompt"} and re.search("[А-Яа-яЁё]", turn["prompt"])
        for key in ("grader", "public_spec") if "public_spec" in task else ("grader",):
            path = Path(task[key])
            assert str(path.resolve()) == task[key] and path.is_relative_to(FROZEN)
            assert task["asset_hashes"][str(path)] == task[key + "_sha256"] == sha(path)
            if key == "public_spec":
                spec = read(path)
                assert spec["prompt"] == turn["prompt"]
                assert all(spec[k] == task[k] for k in ("id", "base_commit"))


def check_control(task, label, grade, verdict, code):
    expected = label == "reference"
    assert type(code) is int and code == int(not expected)
    assert grade["task_id"] == task["id"] and grade["acceptance"] is expected
    assert verdict["quality"] is expected and grade["quality"] is expected
    assert verdict["source_policy_pass"] is True and verdict["outside_source_changes"] == []
    total = task["expected_acceptance_checks"]
    for result in (grade, verdict):
        assert type(result["acceptance_checks_executed"]) is int and result["acceptance_checks_executed"] == total
    regression = grade["regression"]
    assert type(regression["returncode"]) is int and regression["returncode"] == 0
    assert verdict["regression_nodes_match"] is True and regression["nodeids"] == task["protected_test_nodeids"]
    for counts in (regression["counts"], verdict["regression_counts"]):
        assert counts == task["expected_regression_counts"] and all(type(v) is int for v in counts.values())
    failures = grade["failures"]
    assert isinstance(failures, list) and bool(failures) != expected
    assert all(type(i) is int and 1 <= i <= total and reason == "mismatch" for i, reason in failures)
    assert len({i for i, _ in failures}) == len(failures)


def resources():
    free = int(next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                    if line.startswith("MemAvailable:"))) * 1024
    if free < 768 * 1024**2 or shutil.disk_usage(PRIVATE).free < 5 * 1024**3:
        raise RuntimeError("insufficient free memory or disk")


def invoke(command, timeout):
    result = subprocess.run(command, timeout=timeout, text=True, capture_output=True)
    return dict(argv=command, returncode=result.returncode, stdout=result.stdout, stderr=result.stderr)


def host_check(command, timeout):
    # Exercise the adapter's canonical staging on trusted controls only.
    mounts = {x.split("dst=")[1].split(",")[0]: x.split("src=")[1].split(",")[0]
              for x in command if x.startswith("type=bind,src=")}
    return invoke([sys.executable, "-I", "-B", mounts["/grader/grade.py"],
                   command[command.index("/grader/grade.py") + 1], "--workspace", mounts["/workspace"]], timeout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seal", required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--docker", action="store_true")
    group.add_argument("--host", action="store_true")
    group.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    resources()
    verify(args.seal)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(FROZEN))
    import real_cases
    assert real_cases.inventory(FROZEN, {}) == read(SEAL)["files"]
    tasks = read(FROZEN / "tasks.json")
    validate(tasks, real_cases)
    if args.verify:
        return
    out = PRIVATE / ("admitted" if args.docker else "host-check")
    out.mkdir(mode=0o700)
    # Docker reads bind mounts as uid 65534. The enclosing host directory stays private.
    os.umask(0o022)
    receipts = []
    for task in tasks:
        folder = out / task["id"]
        folder.mkdir(mode=0o700)
        assets = FROZEN / task["id"]
        fixture = folder / "fixture"
        shutil.copytree(assets / "source", fixture)
        # copytree preserves modes into the model workspace. Restore upstream writability.
        for path in [fixture, *fixture.rglob("*")]:
            path.chmod(path.stat().st_mode & 0o777 | 0o200)
        assert not (fixture / ".git").exists()
        assert real_cases.inventory(fixture, {}) == task["fixture_inventory"]
        if args.docker:
            assert str(fixture) == task["fixture"]
            image = task["runtime_image"]
            assert subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", image],
                                           text=True).strip() == image
        else:
            task["fixture"] = str(fixture)
        for label in ("base", "reference", "wrong"):
            resources()
            verify(args.seal)
            case = folder / label
            case.mkdir(mode=0o700)
            source = fixture
            if label != "base":
                source = case / "source"
                shutil.copytree(fixture, source)
                target = (assets / (label + ".patch")).read_text().splitlines()[0].removeprefix("--- a/")
                assert target.startswith(task["source_prefix"] + "/") and target in task["fixture_inventory"]
                shutil.copyfile(assets / (label + ".py"), source / target)
                changes = real_cases.submission_inventory(task, source)
                assert changes["production_source_changes"] == [target]
                assert changes["tracked_input_changes"] == [target] and not changes["added_noncache_paths"]
                # If this candidate-owned test reaches pytest the control must fail.
                (source / "tests").mkdir(exist_ok=True)
                (source / "tests/conftest.py").write_text("raise RuntimeError('untrusted tests')\n")
            verdict = real_cases.grade(task, source, [], case, invoke if args.docker else host_check)
            raw = read(case / "grade-process.json")
            grade = read(case / "grade-result.json")
            check_control(task, label, grade, verdict, raw["returncode"])
            paths = grade["imported_sources"]
            assert task["subject_module"] in paths and len(paths) >= 2
            if args.docker:
                prefix = Path("/workspace") / task["source_prefix"]
                assert all(".." not in Path(path).parts and Path(path).is_relative_to(prefix)
                           for path in paths.values())
            assert verdict["candidate_test_changes"] == ([] if label == "base" else ["tests/conftest.py"])
            record = case / "receipt.json"
            save(record, dict(task_id=task["id"], seal=args.seal, label=label, grade=grade,
                 source=str(source), grader_sha256=task["grader_sha256"], returncode=raw["returncode"],
                 image=task["runtime_image"] if args.docker else None, verdict=verdict,
                 files={p.name:sha(p) for p in case.iterdir() if p.is_file()}))
            pin = dict(path=str(record), sha256=sha(record))
            task[{"base":"base_failure_admission", "reference":"admission",
                  "wrong":"wrong_failure_admission"}[label]] = pin
            task["asset_hashes"][str(record)] = pin["sha256"]
            receipts.append(pin)
        task["asset_hashes"].update({str(SEAL):args.seal, str(ADAPTER):sha(ADAPTER),
                                      str(FROZEN / "tasks.json"):sha(FROZEN / "tasks.json")})
    verify(args.seal)
    assert len(receipts) == 6 and len(tasks) == 2
    for task in tasks:
        assert real_cases.inventory(task["fixture"], {}) == task["fixture_inventory"]
        assert all(sha(Path(p)) == digest for p, digest in task["asset_hashes"].items())
    if args.docker:
        save(out / "task-catalog.json", dict(schema="cami-dec12-development-selection/1",
             scope="development", tasks=tasks))
    save(out / "verification.json", dict(seal=args.seal, docker=args.docker, receipts=receipts,
         catalog_sha256=sha(out / "task-catalog.json") if args.docker else None, real_model_calls=0))
    print("verified", sha(out / "verification.json"))


if __name__ == "__main__":
    main()
