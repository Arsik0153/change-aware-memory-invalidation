"""Independent byte/admission audit of the prospectively selected development cases.

No model, Docker, project import, build, source mutation, or harness edit.
"""
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "reports/rust-tools-2x-dec12/admission"


def load(path):
    return json.loads(Path(path).read_text())


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical_sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def inventory(root):
    root = Path(root).resolve(strict=True)
    result = {}
    for folder, directories, filenames in os.walk(root, followlinks=False):
        if Path(folder) == root:
            directories[:] = [name for name in directories if name != ".git"]
        for name in directories + filenames:
            path = Path(folder) / name
            relative = path.relative_to(root).as_posix()
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                target = os.readlink(path)
                assert not os.path.isabs(target) and path.resolve(strict=True).is_relative_to(root)
                result[relative] = {"mode": "120000", "target": target,
                                    "sha256": hashlib.sha256(os.fsencode(target)).hexdigest()}
            elif stat.S_ISREG(info.st_mode):
                assert info.st_nlink == 1, relative
                result[relative] = {"mode": "100755" if info.st_mode & 0o111 else "100644",
                                    "sha256": sha(path), "bytes": info.st_size}
            else:
                assert stat.S_ISDIR(info.st_mode), relative
    return result


def git(repository, *args):
    environment = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.check_output(["git", "--no-pager", "-C", repository, *args], env=environment)


def verify_git_export(metadata, fixture):
    commit, tree, repository = (metadata[k] for k in ("base_commit", "base_tree", "repository"))
    assert git(repository, "rev-parse", commit + "^{tree}").decode().strip() == tree
    entries = {}
    for row in git(repository, "ls-tree", "-rz", "--full-tree", commit).split(b"\0"):
        if not row:
            continue
        header, name = row.split(b"\t", 1)
        mode, kind, expected = header.decode().split()
        name = name.decode()
        assert kind == "blob" and mode in ("100644", "100755", "120000")
        path = Path(fixture) / name
        payload = os.fsencode(os.readlink(path)) if mode == "120000" else path.read_bytes()
        actual = hashlib.sha1(b"blob " + str(len(payload)).encode() + b"\0" + payload).hexdigest()
        assert actual == expected and metadata["inventory"][name]["mode"] == mode, name
        entries[name] = expected
    assert set(entries) == set(metadata["inventory"])
    return {"commit": commit, "tree": tree, "tracked_blobs_verified": len(entries)}


def apply_exact_single_file_patch(original, patch):
    """Independent strict replay for the selected one-file unified reference patch."""
    lines = patch.splitlines(keepends=True)
    assert lines[0].startswith("--- a/") and lines[1].startswith("+++ b/")
    path = lines[1][6:].rstrip("\r\n")
    assert lines[0][6:].rstrip("\r\n") == path
    source, output, at, i = original.splitlines(keepends=True), [], 0, 2
    while i < len(lines):
        match = re.fullmatch(r"@@ -(\d+),(\d+) \+(\d+),(\d+) @@\n", lines[i])
        assert match, lines[i]
        old_start, old_count, new_start, new_count = map(int, match.groups())
        assert old_start - 1 >= at
        output.extend(source[at:old_start - 1])
        at = old_start - 1
        assert len(output) == new_start - 1
        old_seen = new_seen = 0
        i += 1
        while i < len(lines) and not lines[i].startswith("@@ "):
            line = lines[i]
            assert line[:1] in (" ", "+", "-")
            if line[0] in " -":
                assert source[at] == line[1:]
                at += 1
                old_seen += 1
            if line[0] in " +":
                output.append(line[1:])
                new_seen += 1
            i += 1
        assert (old_seen, new_seen) == (old_count, new_count)
    output.extend(source[at:])
    return path, "".join(output)


def main():
    selection = load(OUT / "selection.json")
    catalog_path = OUT / "task-catalog.json"
    assert sha(catalog_path) == selection["catalog_sha256"]
    source_path = ROOT / selection["source_catalog"]
    assert sha(source_path) == selection["source_catalog_sha256"]
    assert sha(ROOT / "scripts/rust_tools_benchmark/dec12/admission/select.py") == selection["selection_script_sha256"]
    source = load(source_path)
    manifest_path = Path(source["real_manifest"]["path"])
    assert sha(manifest_path) == source["real_manifest"]["sha256"]
    rows = []
    for task in load(catalog_path)["tasks"]:
        assert task == next(t for t in source["tasks"] if t["id"] == task["id"])
        assets = []
        for path, expected in task["asset_hashes"].items():
            assert not Path(path).is_symlink() and sha(path) == expected, path
            assets.append({"path": path, "sha256": expected})
        metadata = load(task["source_inventory"]["path"])
        assert metadata["base_commit"] == task["base_commit"] and metadata["base_tree"] == task["base_tree"]
        assert task["fixture_inventory"] == metadata["inventory"] == inventory(task["fixture"])
        assert inventory(metadata["fixture"]) == metadata["inventory"]
        git_proof = verify_git_export(metadata, task["fixture"])
        spec = load(task["public_spec"])
        assert task["turns"] == [{"prompt": spec["prompt"]}]
        positive = load(task["admission"]["path"])
        grade = positive["grade"]
        assert positive["task_id"] == grade["task_id"] == task["id"]
        assert positive["returncode"] == 0 and grade["quality"] and grade["acceptance"]
        assert positive["image"] == task["runtime_image"] and positive["grader_sha256"] == task["grader_sha256"]
        assert grade["acceptance_checks_executed"] == task["expected_acceptance_checks"]
        assert grade["regression"]["counts"] == task["expected_regression_counts"]
        assert grade["regression"]["nodeids"] == task["expected_regression_nodeids"]
        assert grade["regression"]["returncode"] == 0
        grader_tree = ast.parse(Path(task["grader"]).read_text())
        assignments = {node.targets[0].id: node.value for node in grader_tree.body
                       if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)}
        regression_map = ast.literal_eval(assignments["REGRESSIONS"])
        key = task["id"].removeprefix("realdev-").removesuffix("-v1")
        assert regression_map[key] == task["protected_test_nodeids"]
        protected = sorted({node.split("::")[0] for node in task["expected_regression_nodeids"]})
        protected_hashes = {name: sha(Path(task["fixture"]) / name) for name in protected}
        proof = {"id": task["id"], "family": task["family"], "repository": task["repository"],
                 "runtime_image": task["runtime_image"], "git_export": git_proof,
                 "fixture_inventory_sha256": canonical_sha(task["fixture_inventory"]),
                 "assets": assets, "protected_test_hashes": protected_hashes,
                 "expected_acceptance_checks": task["expected_acceptance_checks"],
                 "expected_regression_counts": task["expected_regression_counts"],
                 "expected_regression_nodeids": task["expected_regression_nodeids"],
                 "prior_positive_admission_verified": True}
        if task["require_source_unchanged"]:
            runtime = load(task["runtime_reference_admission"]["path"])
            assert runtime["returncode"] == 0 and runtime["grade"]["quality"]
            assert runtime["image"] == task["runtime_image"] and runtime["grader_sha256"] == task["grader_sha256"]
            assert runtime["grade"]["regression"]["counts"] == task["expected_regression_counts"]
            reference = runtime["grade"]["reference"]
            sources = ast.literal_eval(assignments["SOURCES"])[key]
            assert sources == reference["sources"]
            assert set(reference["ansi"].values()) == {False, True}
            answer_path = ROOT / "runs/real-code-development-author-admission-v1/click-nav-answer.json"
            assert json.loads(load(answer_path)[-1]) == reference
            proof.update(no_edit_policy=True, positive_answer_sha256=sha(answer_path),
                         runtime_reference_sha256=canonical_sha(reference),
                         negative_requirement="Wrong answer or any non-cache source/test/config mutation must fail; a failing base is inapplicable to a no-edit task.")
        else:
            negative = load(task["base_failure_admission"]["path"])
            assert negative["task_id"] == task["id"] and negative["image"] == task["runtime_image"]
            assert negative["grader_sha256"] == task["grader_sha256"]
            assert negative["returncode"] != 0 and not negative["grade"]["quality"]
            assert negative["grade"]["regression"]["counts"] == task["expected_regression_counts"]
            reference_root = Path(positive["source"])
            reference_inventory = inventory(reference_root)
            changed = [name for name in set(reference_inventory) | set(task["fixture_inventory"])
                       if reference_inventory.get(name) != task["fixture_inventory"].get(name)]
            assert len(changed) == 1
            patch = Path(task["reference_patch"])
            changed_path, expected = apply_exact_single_file_patch((Path(task["fixture"]) / changed[0]).read_text(), patch.read_text())
            assert changed_path == changed[0] and (reference_root / changed_path).read_text() == expected
            proof.update(prior_base_negative_verified=True, exact_reference_patch_replay_verified=True,
                         reference_changed_paths=changed, reference_inventory_sha256=canonical_sha(reference_inventory))
        rows.append(proof)
    assert [r["id"] for r in rows] == selection["selected_ids"]
    result = {"schema": "cami-dec12-independent-static-admission/1", "audit_script_sha256": sha(Path(__file__)),
              "selection_sha256": sha(OUT / "selection.json"), "catalog_sha256": sha(catalog_path),
              "status": "Static byte and historical admission checks passed; live protocol/configuration/capture admission still required.",
              "real_model_calls": 0, "docker_runs": 0, "builds": 0, "tasks": rows,
              "limits": ["No new runtime admission was executed: original per-task image digests, graders and fixture bytes must remain unchanged.",
                         "Navigation negative-answer rejection follows frozen grader equality and no-edit policy; it is not a new executed Docker negative test.",
                         "These two disclosed development cases are not holdout and cannot establish broad superiority."]}
    (OUT / "verification.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"status": result["status"], "tasks": [r["id"] for r in rows],
                      "verification_sha256": sha(OUT / "verification.json")}, indent=2))


if __name__ == "__main__":
    main()
