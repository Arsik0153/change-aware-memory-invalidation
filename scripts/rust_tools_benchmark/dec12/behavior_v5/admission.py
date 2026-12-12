"""Reconcile the sealed source, diagnostic controls and reviewed fast release."""

from pathlib import Path

from grading import check_grade
from integrity import load, number, require, same, sha

SEAL = "441f2fb3b72a4c59387823dd68fbed7a9b0e9f2fce16d97afdd2940d8aa2f403"
VERIFICATION = "33eabaa6845726bf9e6be989ee348c4843d741ddb44495b4cab0b0f8e04a90ec"
CATALOG = "dbf1719bfa29aadc38cbcfb9526441b5472bab4bd6ed0d9eaf4159c6bb77fe2e"
RELEASE = "d28fce1d71590b61753aaafab8cb38427e533cfa4871a17d57f42d1b5fb61088"
PRODUCT_REVIEW = "68d853d93fef1a61758f339921fc317bf0e13b179640531dd418742b0b9a9c6f"
ROLES = {"base": "base_failure_admission", "reference": "admission", "wrong": "wrong_failure_admission"}


def ledger(costs):
    require(
        isinstance(costs, list)
        and {"task_preparation", "admission", "release", "prior_stops"} <= {c["phase"] for c in costs},
        "incomplete prior cost ledger",
    )
    for row in costs:
        require(
            row["scope"] in ("shared", "native", "rust")
            and isinstance(row["phase"], str)
            and row["phase"].strip()
            and all(v is None or number(v) for v in (row["seconds"], row["observed_tokens"])),
            "invalid prior costs",
        )
    return costs


def release(paths):
    manifest = paths["release"]
    digest = sha(manifest)
    if digest == PRODUCT_REVIEW:
        review = load(manifest)
        require(
            review["review"]["pilot"] == "conditional_go"
            and review["profile"] == "fast"
            and review["checksum_index_sha256"] == RELEASE,
            "unexpected product review",
        )
        files = review["release_files_sha256"]
    else:
        require(digest == RELEASE, "unreviewed release")
        files = {name: pin for pin, name in (line.split("  ", 1) for line in manifest.read_text().splitlines())}
    for key, name in (("binary", "cami-code-tools"), ("template", "rust-tools.fast.config.template.json")):
        require(sha(paths[key]) == files[name], "release asset mismatch")
    catalog = paths["binary"].with_name("catalog.json")
    require(sha(catalog) == files["catalog.json"], "release catalog mismatch")
    return catalog


def control(task, role, record, real_cases):
    case = record.parent
    receipt = load(record)
    expected = role == "reference"
    source = Path(task["fixture"]) if role == "base" else case / "source"
    require(
        receipt["seal"] == SEAL
        and receipt["task_id"] == task["id"]
        and receipt["label"] == role
        and receipt["image"] == task["runtime_image"]
        and receipt["grader_sha256"] == task["grader_sha256"]
        and receipt["source"] == str(source)
        and same(receipt["returncode"], int(not expected)),
        "incorrect admission identity",
    )
    files = ("answers.json", "submission-inventory.json", "grade-process.json", "grade-result.json")
    require(
        receipt["files"] == {name: sha(case / name) for name in files}
        and same(receipt["grade"], load(case / "grade-result.json"))
        and check_grade(case, task, receipt["verdict"]) is expected,
        "admission evidence changed",
    )
    require(
        not source.is_symlink()
        and real_cases.inventory(source, task["symlinks"])
        == load(case / "submission-inventory.json")["inventory"],
        "control source drift",
    )
    grade = receipt["grade"]
    require(
        all(reason == "mismatch" for _, reason in grade["failures"])
        and (1 in {index for index, _ in grade["failures"]}) == (role == "base")
        and same(grade["regression"]["counts"], task["expected_regression_counts"])
        and receipt["verdict"]["candidate_test_changes"] == ([] if role == "base" else ["tests/conftest.py"]),
        "unexpected admission control",
    )


def verify_tasks(paths, real_cases):
    catalog, verification = paths["catalog"], paths["admission"]
    folder = verification.parent
    frozen = folder.parent / "frozen"
    seal = folder.parent / "seal.json"
    require(
        sha(verification) == VERIFICATION
        and sha(catalog) == CATALOG
        and sha(seal) == SEAL
        and catalog == folder / "task-catalog.json"
        and folder.name == "admitted",
        "wrong sealed admission",
    )
    require(
        not frozen.is_symlink()
        and all(not p.is_symlink() and not p.stat().st_mode & 0o222 for p in frozen.rglob("*"))
        and real_cases.inventory(frozen, {}) == load(seal)["files"],
        "frozen inventory drift",
    )
    adapter = Path(real_cases.__file__).resolve()
    require(sha(adapter) == sha(frozen / "real_cases.py"), "grading adapter drift")
    tasks = load(frozen / "tasks.json")
    require(len(tasks) == len({t["runtime_image"] for t in tasks}) == 2, "need two admitted images")
    receipts = []
    for task in tasks:
        require(
            task["protected_test_nodeids"] == task["expected_regression_nodeids"]
            and task["fixture"] == str(folder / task["id"] / "fixture")
            and real_cases.inventory(task["fixture"], task["symlinks"]) == task["fixture_inventory"]
            and not any(
                Path(k).name.lower() in ("agents.md", "claude.md", ".opencode", "opencode.json")
                for k in task["fixture_inventory"]
            ),
            "fixture, instructions or protected nodes changed",
        )
        for role, field in ROLES.items():
            record = folder / task["id"] / role / "receipt.json"
            pin = {"path": str(record), "sha256": sha(record)}
            control(task, role, record, real_cases)
            receipts.append(pin)
            task[field] = pin
            task["asset_hashes"][str(record)] = pin["sha256"]
        task["asset_hashes"].update(
            {str(seal): SEAL, str(adapter): sha(adapter), str(frozen / "tasks.json"): sha(frozen / "tasks.json")}
        )
        require(all(sha(name) == digest for name, digest in task["asset_hashes"].items()), "task asset drift")
    require(
        same(
            load(verification),
            dict(docker=True, real_model_calls=0, seal=SEAL, receipts=receipts, catalog_sha256=CATALOG),
        )
        and same(load(catalog)["tasks"], tasks),
        "catalog or six receipt bindings changed",
    )
    return sorted(tasks, key=lambda t: t["id"])


def inputs(path, digest, real_cases):
    require(path.is_absolute() and path.resolve() == path and sha(path) == digest, "input receipt changed")
    data = load(path)
    require(data["admitted_behavior_only"] is True, "independent admission required")
    costs = ledger(data["costs"])
    assets = {str(path): digest}
    paths = {}
    for key, ref in data["assets"].items():
        item = paths[key] = Path(ref["path"])
        require(item.is_absolute() and item.resolve() == item and sha(item) == ref["sha256"], "asset drift")
        assets[str(item)] = ref["sha256"]
    catalog = release(paths)
    assets[str(catalog)] = sha(catalog)
    return paths, assets, costs, verify_tasks(paths, real_cases), load(catalog)["tools"]
