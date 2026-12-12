"""Append-only costs and a separately reviewed release for the two sealed tasks."""

from pathlib import Path
import re
import stat

import admission
from integrity import load, require, sha

INPUTS_V2 = "68a9be6fdeef40cb9b686dd547308d51a656f8f487c0b7738a4a981d47fcdca4"
RELEASE = "e92b84101e07f519c34da197a4028de4a30ec93f1fa860d19a83f634a27437e6"
BINARY_V5 = "2cd6339e2b61729798d8369a93d505316e612cf50ecefa21ba4defbe12998d4e"
RELEASE_FILES = dict(
    binary="cami-code-tools", template="rust-tools.fast.config.template.json", product_catalog="catalog.json"
)
# Public V5 phase clocks (microsecond precision), with no separate charge
# for measurements nested inside them. Keep the unmeasured residuals.
STOP = [
    dict(item="v5.rust", scope="rust", seconds=82.809848, observed_tokens=92183),
    dict(item="v5.native", scope="native", seconds=9.312248, observed_tokens=0),
    dict(item="v5.shared", scope="shared", seconds=3.720680, observed_tokens=0),
    dict(item="v5.unmeasured", scope="shared", seconds=None, observed_tokens=None),
]


def ledger(old, additions):
    require(len(old) == 19 and isinstance(additions, list) and additions, "missing incurred costs")
    items = {c["item"] for c in additions}
    require(
        len(items) == len(additions)
        and all(re.fullmatch(r"v61\.[a-z0-9_.-]+", item) for item in items)
        and all(c["phase"] in ("task_preparation", "admission", "release", "prior_stops") for c in additions)
        and any(c["phase"] == "release" and c["scope"] == "rust" for c in additions),
        "need unique incremental V6.1 costs including release",
    )
    return admission.ledger(old + [dict(c, phase="prior_stops") for c in STOP] + additions)


def ordinary(path):
    require(
        path.is_absolute() and ".." not in path.parts and "dec12-behavior-v5-runner" not in path.parts,
        "noncanonical or closed-series asset",
    )
    for parent in reversed(path.parents):
        require(stat.S_ISDIR(parent.lstat().st_mode), "non-directory release component")
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "expected ordinary single-link asset")
    return sha(path)


def release(paths):
    manifest = paths["release"]
    digest = ordinary(manifest)
    review = load(paths["review"])
    require(
        manifest.name == "SHA256SUMS"
        and digest == RELEASE
        and review["schema"] == "cami-v61-release-review/1"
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
            and all(part not in (".", "..") and re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in name.split("/"))
            and name != "SHA256SUMS"
            and name not in files,
            "invalid or duplicate checksum entry",
        )
        require(ordinary(manifest.parent / name) == pin, "release file drift")
        files[name] = pin
    for role, name in RELEASE_FILES.items():
        require(
            paths[role] == manifest.parent / name and files[name] == review["release_files_sha256"][name],
            "release role or review mismatch",
        )
    require(files[RELEASE_FILES["binary"]] != BINARY_V5, "old binary")
    return load(paths["product_catalog"])["tools"]


def inputs(path, digest, cases, controller, root, *, retain_costs=None):
    require(not path.is_relative_to(root) and ordinary(path) == digest, "input receipt drift")
    data = load(path)
    require(
        data["schema"] == "cami-v61-inputs/1"
        and data["controller_sha256"] == controller
        and data["admitted_behavior_only"] is True
        and data["incremental_costs_only"] is True,
        "independent review required",
    )
    prior = Path(data["assets"]["v5_inputs"]["path"])
    require(not prior.is_relative_to(root) and ordinary(prior) == INPUTS_V2, "wrong historical handoff")
    combined = ledger(load(prior)["costs"], data["new_costs"])
    if retain_costs:
        retain_costs(combined)
    paths = {}
    assets = {str(path): digest}
    for key, ref in data["assets"].items():
        item = paths[key] = Path(ref["path"])
        require(not item.is_relative_to(root) and ordinary(item) == ref["sha256"], "asset drift")
        assets[str(item)] = ref["sha256"]
    # Reuse the pre-execution handoff and every old admission check. No read
    # of the V5 run root, submitted code, report, or model evidence.
    _, historical, _, tasks, _ = admission.inputs(paths["v5_inputs"], INPUTS_V2, cases)
    return paths, {**historical, **assets}, combined, tasks, release(paths)
