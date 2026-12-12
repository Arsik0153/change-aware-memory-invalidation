"""Validate the external process and its verdict against the canonical task."""

from pathlib import PurePosixPath

from integrity import INVALID, decode, load, require, same
from owned import succeeded


def check_grade(folder, task, verdict):
    process = load(folder / "grade-process.json")
    grade = load(folder / "grade-result.json")
    argv = process["argv"]
    entry = argv.index("--entrypoint")
    require(
        argv[:2] == ["docker", "run"]
        and "--network=none" in argv
        and "--pull=never" in argv
        and argv[entry + 1 : entry + 6] == ["python", task["runtime_image"], "-I", "/grader/grade.py", task["id"]]
        and f"type=bind,src={task['grader']},dst=/grader/grade.py,readonly" in argv
        and process.get("timed_out", False) is False
        and same(decode(process["stdout"]), grade)
        and grade["task_id"] == task["id"],
        "invalid grader process, task or output",
    )
    total = task["expected_acceptance_checks"]
    require(
        type(total) is int
        and total > 0
        and same(grade["acceptance_checks_executed"], total)
        and same(verdict["acceptance_checks_executed"], total),
        "incomplete acceptance checks",
    )
    failures = grade["failures"]
    require(
        isinstance(failures, list)
        and all(
            isinstance(item, list)
            and len(item) == 2
            and type(item[0]) is int
            and 1 <= item[0] <= total
            and isinstance(item[1], str)
            and item[1].isidentifier()
            for item in failures
        )
        and len({item[0] for item in failures}) == len(failures)
        and grade["acceptance"] is (not failures),
        "inconsistent acceptance",
    )
    imported = grade["imported_sources"]
    prefix = PurePosixPath("/workspace") / task["source_prefix"]
    require(
        task["subject_module"] in imported
        and len(imported) >= 2
        and all(
            PurePosixPath(p).is_relative_to(prefix) and ".." not in PurePosixPath(p).parts
            for p in imported.values()
        ),
        "unverified grade imports",
    )
    nodes = task["expected_regression_nodeids"]
    regression = grade["regression"]
    n = len(nodes)
    baseline = dict(collected=n, executed=n, passed=n, failed=0, skipped=0, xfailed=0, xpassed=0, error=0)
    require(
        n > 0
        and len(set(nodes)) == n
        and regression["nodeids"] == nodes
        and same(task["expected_regression_counts"], baseline)
        and verdict["regression_nodes_match"] is True,
        "regression coverage changed",
    )
    failed = regression["counts"]["failed"]
    require(
        type(failed) is int
        and 0 <= failed <= n
        and same(regression["counts"], dict(baseline, passed=n - failed, failed=failed))
        and same(verdict["regression_counts"], regression["counts"])
        and same(regression["returncode"], int(failed > 0)),
        "invalid regression counters or exit",
    )
    quality = not failures and failed == 0
    require(
        grade["quality"] is quality
        and verdict["quality"] is quality
        and verdict["source_policy_pass"] is True
        and same(process["returncode"], int(not quality)),
        "inconsistent verdict or exit",
    )
    return quality


def outcome(folder, task, result):
    try:
        require(
            result["task_id"] == task["id"]
            and succeeded(load(folder / "worker-process.json"))
            and same(result["worker_returncode"], 0)
            and not any(key in result for key in ("error", "publication_error", "publication_or_grade_error")),
            "wrong task or interrupted attempt",
        )
        return check_grade(folder, task, result)
    except INVALID:
        return None
