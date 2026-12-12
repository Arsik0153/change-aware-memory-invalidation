"""Authenticated V8B input, incremental costs, product and six independent controls."""

import os
from pathlib import Path
import re
import stat

import admission
import contract as v61
from behavior_v8 import isolation
from grading import check_grade
from integrity import load, require, same

ID_ROOT = Path(__file__).resolve().parents[4] / "runs/dec12-behavior-v8b-admission"
INPUT_ROOT = ID_ROOT.with_name("dec12-behavior-v8b-inputs")
IDS = ("behavior-v8b-01", "behavior-v8b-02")
PRIOR = "93b69f6e614847bdac31b2c7239a9cd86376e5f787363f34d2f6476434a78b5f"
HISTORY = {
    "execution.md": "f2715753c247bf53d2c7c0841fe700fad820afe082ea6afe7c3f83dc2863e842",
    "preflight.md": "07f3fc5917561490d5c92ad0d5c0b23895220c61d053a6c2bc0b0890f9c0c9f6",
}
BINARY_V61 = "ec3f5be50af6ba0f48e0f29b949b0b646f19df55ccae81d45b49c26a4a4a208b"
ADMISSION_FILES = {
    "seal": "seal.json",
    "catalog": "admitted/task-catalog.json",
    "admission": "admitted/verification.json",
}


def ledger(old, additions):
    # Published microseconds. Sum rounded native launch attempts and the
    # four individual preflights. Assign rounding residuals within phase.
    phases = [
        ("freeze", 9570517, 31224, 0, 0, 0),
        ("preflight", 23574871, 5818757 + 5981767, 4946312 + 4557393, 0, 0),
        ("launch", 231030370, 109645618, 65613599 + 51829677, 115754, 169976),
    ]
    rows = []
    for phase, total, rust, native, rt, nt in phases:
        for scope, us, tokens in (
            ("rust", rust, rt),
            ("native", native, nt),
            ("shared", total - rust - native, 0),
        ):
            if us:
                rows.append(
                    dict(
                        item=f"v61.phases.{phase}.{scope}",
                        scope=scope,
                        phase="prior_stops",
                        seconds=us / 1000000,
                        observed_tokens=tokens,
                    )
                )
    rows.append(
        dict(
            item="v61.phases.unmeasured",
            scope="shared",
            phase="prior_stops",
            seconds=None,
            observed_tokens=None,
        )
    )
    require(len(old) == 46 and isinstance(additions, list), "wrong historical ledger or increments")
    new_items = {c["item"] for c in additions}
    require(
        len(new_items) == len(additions)
        and not new_items.intersection(c.get("item") for c in old)
        and all(re.fullmatch(r"v8\.[a-z0-9_.-]+", k) for k in new_items)
        and {c["phase"] for c in additions}
        == {"release", "task_preparation", "admission", "prior_stops"}
        and any(c["phase"] == "release" and c["scope"] == "rust" for c in additions)
        and any(
            c["item"] == "v8.stopped_selection"
            and c["phase"] == "prior_stops"
            and c["scope"] == "shared"
            and same(c["seconds"], 74.088435)
            and c["observed_tokens"] in (None, 0)
            for c in additions
        )
        and all(
            c["observed_tokens"] is None or type(c["observed_tokens"]) is int for c in additions
        ),
        "need unique incremental V8B preparation, admission, release and overhead",
    )
    return admission.ledger(old + rows + additions)


def ordinary(path):
    require(
        path.anchor == "/"
        and not any(
            re.fullmatch(
                r"dec12-behavior-(?:v(?:5|61|8)-(?:admission|inputs|runner)|v8b-runner)", part
            )
            for part in path.parts
        ),
        "noncanonical or closed handoff path",
    )
    return v61.ordinary(path)


def release(paths):
    manifest = paths["release"]
    digest = ordinary(manifest)
    review = load(paths["review"])
    require(
        manifest.name == "SHA256SUMS"
        and digest not in (admission.RELEASE, v61.RELEASE)
        and review["schema"] == "cami-v8-release-review/1"
        and review["profile"] == "fast"
        and review["server_alias"] == "cami_code"
        and review["materially_new"] is True
        and review["pilot"] == "conditional_go"
        and review["checksum_index_sha256"] == digest,
        "unreviewed or historical release",
    )
    files = {}
    for line in manifest.read_text().splitlines():
        pin, name = line.split("  ", 1)
        require(
            re.fullmatch("[a-f0-9]{64}", pin)
            and all(
                part not in (".", "..") and re.fullmatch(r"[A-Za-z0-9_.-]+", part)
                for part in name.split("/")
            )
            and name != manifest.name
            and name not in files,
            "unsafe or duplicate release entry",
        )
        require(ordinary(manifest.parent / name) == pin, "release file drift")
        files[name] = pin
    reviewed = review["release_files_sha256"]
    require(all(files.get(k) == v and k in files for k, v in reviewed.items()), "review drift")
    for role, name in v61.RELEASE_FILES.items():
        require(
            paths[role] == manifest.parent / name and reviewed[name] == files[name],
            "release role mismatch",
        )
    require(
        files[v61.RELEASE_FILES["binary"]] not in (v61.BINARY_V5, BINARY_V61), "historical binary"
    )
    return load(paths["product_catalog"])["tools"]


def control(folder, task, role, verdict, policy, *, owned):
    """Same gate for admission and every recheck of the offline freeze controls."""
    passed = role == "reference"
    require(check_grade(folder, task, verdict) is passed, "wrong control quality")
    grade = load(folder / "grade-result.json")
    regression = grade["regression"]
    expected = task["reviewed_controls"][role]
    require(
        same(regression["returncode"], 0)
        and same(regression["counts"], task["expected_regression_counts"])
        and same(regression["nodeids"], task["protected_test_nodeids"]),
        "control regression failed",
    )
    failures = grade["failures"]
    require(
        same(failures, expected["failures"])
        and bool(failures) != passed
        and all(reason == "mismatch" for _, reason in failures),
        "unexpected semantic outcome",
    )
    isolation.verify(folder, task, verdict, role=role, owned=owned)
    before, after = task["fixture_inventory"], policy["inventory"]
    changes = {
        k: after.get(k)
        for k in before.keys() | after.keys()
        if not same(before.get(k), after.get(k))
    }
    require(
        same(
            isolation.canonical(policy),
            isolation.canonical(load(folder / "submission-inventory.json")),
        )
        and same(changes, expected["changes"])
        and (
            not changes
            if role == "base"
            else policy["production_source_changes"]
            and policy["candidate_test_changes"] == [isolation.CANARY]
            and changes[isolation.CANARY]["sha256"] == isolation.CANARY_SHA
        )
        and not policy["outside_source_changes"],
        "control file delta or isolation drift",
    )


def check_control(folder, task, role, case):
    record = task[admission.ROLES[role]]
    require(
        case / "receipt.json" == Path(record["path"])
        and ordinary(case / "receipt.json") == record["sha256"]
        and load(folder / "intake.json")["accepted"] is True,
        "missing control identity or intake",
    )
    policy = load(case / "submission-inventory.json")
    require(
        same(
            load(folder / "startup.json"),
            dict(task_id=task["id"], scratch_absent=True, inventory=policy["inventory"]),
        ),
        "missing control startup proof",
    )
    control(folder, task, role, load(folder / "verdict.json"), policy, owned=True)


def admitted_control(task, role, record, seal, cases):
    case = record.parent
    receipt = load(record)
    source = Path(task["fixture"]) if role == "base" else case / "source"
    require(
        receipt["seal"] == seal
        and receipt["task_id"] == task["id"]
        and receipt["label"] == role
        and receipt["image"] == task["runtime_image"]
        and receipt["grader_sha256"] == task["grader_sha256"]
        and receipt["source"] == str(source)
        and same(receipt["returncode"], int(role != "reference"))
        and stat.S_ISDIR(source.lstat().st_mode)
        and not os.path.lexists(source / ".git"),
        "incorrect admission identity",
    )
    files = ("answers.json", "submission-inventory.json", "grade-process.json", "grade-result.json")
    require(
        receipt["files"] == {key: ordinary(case / key) for key in files}
        and same(receipt["grade"], load(case / "grade-result.json")),
        "control evidence drift",
    )
    control(
        case, task, role, receipt["verdict"], cases.submission_inventory(task, source), owned=False
    )


def screened(tasks, approved):
    images = {t["repository"]: t["runtime_image"] for t in tasks}
    require(
        sorted(t["id"] for t in tasks) == list(IDS)
        and len(images) == 2
        and all(isinstance(k, str) and k.strip() == k and k for k in images)
        and all(re.fullmatch("sha256:[a-f0-9]{64}", v) for v in images.values())
        and same(images, approved),
        "need two distinct V8B repositories and their screened images",
    )


def verify_tasks(paths, cases):
    root = ID_ROOT
    frozen, admitted = root / "frozen", root / "admitted"
    pins = {k: ordinary(paths[k]) for k in ADMISSION_FILES}
    review = load(paths["admission_review"])
    require(
        all(paths[k] == root / name for k, name in ADMISSION_FILES.items())
        and stat.S_IMODE(root.stat().st_mode) == 0o700
        and review["schema"] == "cami-v8-admission-review/1"
        and review["fresh_real_behavior"] is True
        and review["autonomous_russian_no_hints"] is True
        and review["original_regressions_and_parity"] is True
        and same(review["sha256"], pins)
        and set(review["controls"]) == set(IDS) == set(review["protected_files_sha256"]),
        "independent V8B admission required",
    )
    adapter = Path(cases.__file__).resolve()
    tasks_path = frozen / "tasks.json"
    require(
        stat.S_ISDIR(frozen.lstat().st_mode)
        and not os.path.lexists(frozen / ".git")
        and all(not p.is_symlink() and not p.stat().st_mode & 0o222 for p in frozen.rglob("*"))
        and same(cases.inventory(frozen, {}), load(paths["seal"])["files"])
        and ordinary(adapter) == ordinary(frozen / "real_cases.py"),
        "frozen assets or grading adapter changed",
    )
    tasks = load(tasks_path)
    screened(tasks, review["screened_images"])
    receipts = []
    for task in tasks:
        key = task["id"]
        fixture = admitted / key / "fixture"
        nodes = task["expected_regression_nodeids"]
        require(
            not task["symlinks"]
            and task["fixture"] == str(fixture)
            and Path(task["grader"]).is_relative_to(frozen)
            and ordinary(Path(task["grader"])) == task["grader_sha256"]
            and stat.S_ISDIR(fixture.lstat().st_mode)
            and stat.S_ISDIR(fixture.parent.lstat().st_mode)
            and same(cases.inventory(fixture, {}), task["fixture_inventory"])
            and same(cases.inventory(frozen / key / "source", {}), task["fixture_inventory"])
            and not any(
                part.lower()
                in ("agents.md", "claude.md", ".opencode", "opencode.json", "opencode.jsonc")
                for k in task["fixture_inventory"]
                for part in Path(k).parts
            )
            and isinstance(nodes, list)
            and all(isinstance(n, str) and n for n in nodes)
            and same(task["protected_test_nodeids"], nodes)
            and set(review["controls"][key]) == set(admission.ROLES)
            and "reviewed_controls" not in task
            and "protected_files_sha256" not in task,
            "fixture, instructions, original nodes or reviewed roles changed",
        )
        task["reviewed_controls"] = review["controls"][key]
        task["protected_files_sha256"] = review["protected_files_sha256"][key]
        isolation.protected(task)
        for role, field in admission.ROLES.items():
            record = admitted / key / role / "receipt.json"
            pin = dict(path=str(record), sha256=ordinary(record))
            admitted_control(task, role, record, pins["seal"], cases)
            receipts.append(pin)
            task[field] = pin
            task["asset_hashes"][str(record)] = pin["sha256"]
        task["asset_hashes"].update(
            {
                str(paths["seal"]): pins["seal"],
                str(adapter): ordinary(adapter),
                str(tasks_path): ordinary(tasks_path),
            }
        )
        require(
            all(ordinary(Path(k)) == v for k, v in task["asset_hashes"].items()), "task asset drift"
        )
        del task["reviewed_controls"], task["protected_files_sha256"]
    require(
        same(
            load(paths["admission"]),
            dict(
                docker=True,
                real_model_calls=0,
                seal=pins["seal"],
                receipts=receipts,
                catalog_sha256=pins["catalog"],
            ),
        )
        and same(
            load(paths["catalog"]),
            dict(schema="cami-dec12-development-selection/1", scope="development", tasks=tasks),
        ),
        "catalog or six receipt bindings changed",
    )
    return sorted(
        [
            dict(
                t,
                reviewed_controls=review["controls"][t["id"]],
                protected_files_sha256=review["protected_files_sha256"][t["id"]],
            )
            for t in tasks
        ],
        key=lambda t: t["id"],
    )


def inputs(path, digest, cases, controller, root, *, retain_costs=None):
    require(
        path.parent == INPUT_ROOT and not path.is_relative_to(root) and ordinary(path) == digest,
        "input receipt drift",
    )
    data = load(path)
    require(
        data["schema"] == "cami-v8-inputs/1"
        and data["controller_sha256"] == controller
        and data["admitted_behavior_only"] is True
        and data["incremental_costs_only"] is True,
        "independent V8B handoff required",
    )
    refs = data["assets"]
    prior = Path(refs["prior_costs"]["path"])
    require(
        prior.is_relative_to(INPUT_ROOT)
        and not prior.is_relative_to(root)
        and ordinary(prior) == refs["prior_costs"]["sha256"] == PRIOR,
        "wrong V6.1 ledger",
    )
    costs = ledger(load(prior), data["new_costs"])
    if retain_costs:
        retain_costs(costs)
    paths, assets = {}, {str(path): digest}
    for key, ref in refs.items():
        item = paths[key] = Path(ref["path"])
        require(
            str(item) == ref["path"]
            and not item.is_relative_to(root)
            and (key not in {"review", "admission_review"} or item.is_relative_to(INPUT_ROOT))
            and ordinary(item) == ref["sha256"],
            "asset drift",
        )
        assets[str(item)] = ref["sha256"]
    require(
        all(
            not p.is_relative_to(paths["release"].parent) and not p.is_relative_to(ID_ROOT)
            for p in (path, paths["review"], paths["admission_review"])
        ),
        "separate reviews required",
    )
    return paths, assets, costs, verify_tasks(paths, cases), release(paths)
