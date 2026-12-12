"""V8B grading evidence. The pinned real adapter still constructs every mount."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat

import grading
from integrity import INVALID, load, require, same, sha
from owned import LABEL

CANARY = "tests/conftest.py"
CANARY_SHA = hashlib.sha256(b"raise RuntimeError('untrusted tests')\n").hexdigest()
CONFIG = {
    "conftest.py",
    "pytest.ini",
    ".pytest.ini",
    "pyproject.toml",
    "tox.ini",
    "setup.cfg",
    "pytest.toml",
    ".pytest.toml",
}
VERDICT_PATHS = ("candidate_test_changes", "outside_source_changes")
POLICY_PATHS = (
    *VERDICT_PATHS,
    "tracked_input_changes",
    "added_noncache_paths",
    "production_source_changes",
)


def paths(values):
    require(isinstance(values, list) and all(isinstance(v, str) for v in values), "invalid paths")
    return sorted(values)


def canonical(policy):
    return {**policy, **{k: paths(policy[k]) for k in POLICY_PATHS}}


def intake_same(left, right):
    # The private V6.1 intake also compares startup and scratch receipts.
    if isinstance(right, dict) and "tracked_input_changes" in right:
        return same(canonical(left), canonical(right))
    return same(left, right)


def relative(name):
    path = Path(name)
    require(
        path.parts
        and not path.is_absolute()
        and str(path) == name
        and not {"..", ".git"}.intersection(path.parts)
        and "\\" not in name
        and "\0" not in name,
        "noncanonical repository path",
    )
    return path


def protected(task):
    prefix = relative(task["source_prefix"])
    original = task["fixture_inventory"]
    pins = task["protected_files_sha256"]
    require(isinstance(pins, dict) and pins and prefix.parts[0] != "tests", "invalid protection")
    for name, digest in pins.items():
        require(
            not relative(name).is_relative_to(prefix)
            and re.fullmatch("[a-f0-9]{64}", digest)
            and name in original
            and original[name]["sha256"] == digest,
            "protected file absent, changed or replaceable",
        )
    for name in original:
        path = relative(name)
        if (
            path.name in CONFIG
            or {"test", "tests"}.intersection(path.parts[:-1])
            or path.match("test_*.py")
            or path.match("*_test.py")
        ):
            require(name in pins, "missing test or configuration pin")
    for node in task["protected_test_nodeids"]:
        name = node.partition("::")[0].removeprefix("/workspace/")
        require(str(relative(name)) in pins, "unprotected regression node")
    return prefix


def staged_inventory(task, submitted):
    prefix = protected(task)
    original = task["fixture_inventory"]
    expected = {k: v for k, v in original.items() if not Path(k).is_relative_to(prefix)}
    for name, record in submitted.items():
        path = relative(name)
        if path.is_relative_to(prefix) and not any(
            part == "__pycache__" or part.endswith((".pyc", ".pyo"))
            for part in path.relative_to(prefix).parts
        ):
            expected[name] = record
    return expected


def command(folder, task, argv, *, owned):
    require(isinstance(argv, list) and all(isinstance(s, str) for s in argv), "invalid grade argv")
    if owned:
        require(
            argv[2:3] == ["--label"]
            and re.fullmatch(re.escape(LABEL) + "=[0-9a-f]{32}", argv[3])
            and argv[4:5] == ["--name"]
            and re.fullmatch("cami-v5-grade-[0-9a-f]{32}", argv[5]),
            "invalid grader ownership",
        )
        argv = argv[:2] + argv[6:]
    grader = Path(task["grader"])
    refs = folder / "empty-reference-facts"
    answers = folder / "answers.json"
    require(
        folder.anchor == "/"
        and folder == folder.resolve(strict=True)
        and str(grader.resolve(strict=True)) == task["grader"]
        and not any(c in str(p) for c in ',"\r\n' for p in (grader, folder))
        and sha(grader) == task["grader_sha256"]
        and stat.S_ISDIR(refs.lstat().st_mode)
        and not any(refs.iterdir())
        and stat.S_ISREG(answers.lstat().st_mode)
        and answers.stat().st_nlink == 1,
        "unsafe grader, answers or nonempty references",
    )
    flags = [
        "docker",
        "run",
        "--rm",
        "--pull=never",
        "--network=none",
        "--user=65534:65534",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--read-only",
        "--memory=512m",
        "--cpus=1",
        "--pids-limit=128",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,size=128m",
        "--workdir",
        "/",
        "--mount",
    ]
    require(argv[: len(flags)] == flags and len(argv) > len(flags), "invalid grader options")
    mount = re.fullmatch(
        rf"type=bind,src=({re.escape(str(folder))}/canonical-grade-[a-z0-9_]{{8}}/workspace),dst=/workspace,readonly",
        argv[len(flags)],
    )
    require(mount, "invalid staged workspace mount")
    require(
        argv[len(flags) + 1 :]
        == [
            "--mount",
            f"type=bind,src={grader},dst=/grader/grade.py,readonly",
            "--mount",
            f"type=bind,src={answers},dst=/answers.json,readonly",
            "--mount",
            f"type=bind,src={refs},dst=/references,readonly",
            "--entrypoint",
            "python",
            task["runtime_image"],
            "-I",
            "/grader/grade.py",
            task["id"],
            "--workspace",
            "/workspace",
            "--answers",
            "/answers.json",
            "--reference-dir",
            "/references",
        ],
        "invalid grader mounts or invocation",
    )
    return Path(mount[1])


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def proof(folder, process, inventory):
    return dict(
        process_sha256=digest(process),
        inventory_sha256=digest(inventory),
        timeout=120,
        answers_sha256=sha(folder / "answers.json"),
        intake_sha256=sha(folder / "intake.json"),
        policy_sha256=digest(canonical(load(folder / "submission-inventory.json"))),
    )


def guarded_grade(intake_grade):
    def grade(cases, task, workspace, answers, folder, call, save, *, control=None):
        def checked(argv, *, timeout):
            stage = command(folder, task, argv, owned=False)
            require(
                same(timeout, 120)
                and stage.resolve(strict=True) == stage
                and stat.S_ISDIR(stage.lstat().st_mode)
                and not os.path.lexists(stage / ".git")
                and same(load(folder / "answers.json"), [] if control is not None else answers),
                "unsafe staging or answers",
            )
            policy = load(folder / "submission-inventory.json")
            actual = cases.inventory(stage, {})
            require(same(actual, staged_inventory(task, policy["inventory"])), "staged file drift")
            process = call(argv, timeout=timeout)
            require(
                command(folder, task, process["argv"], owned=True) == stage, "grader stage changed"
            )
            save(folder / "grade-stage.json", proof(folder, process, actual))
            return process

        return intake_grade(cases, task, workspace, answers, folder, checked, save, control=control)

    return grade


def verify(folder, task, verdict, *, role=None, owned=True):
    policy = load(folder / "submission-inventory.json")
    process = load(folder / "grade-process.json")
    command(folder, task, process["argv"], owned=owned)
    expected = staged_inventory(task, policy["inventory"])
    if owned:
        require(
            load(folder / "intake.json")["accepted"] is True
            and same(load(folder / "grade-stage.json"), proof(folder, process, expected)),
            "missing or changed staging proof",
        )
    answers = [] if role else load(folder / "evidence/manifest.json")["answers"]
    require(
        same(load(folder / "answers.json"), answers)
        and all(paths(verdict[k]) == paths(policy[k]) for k in VERDICT_PATHS),
        "answers or verdict paths changed",
    )
    imported = load(folder / "grade-result.json")["imported_sources"]
    for path in imported.values():
        require(
            path.startswith("/workspace/") and path.removeprefix("/workspace/") in expected,
            "import missing from staged files",
        )
    if role:
        require(
            same(imported, task["reviewed_controls"][role]["imported_sources"]),
            "control import drift",
        )


def outcome(folder, task, result):
    quality = grading.outcome(folder, task, result)
    if quality is not None:
        try:
            verify(folder, task, result)
        except INVALID:
            return None
    return quality
