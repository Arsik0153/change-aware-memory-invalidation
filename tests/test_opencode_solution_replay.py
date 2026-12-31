"""Full solutions are separate, digest-pinned, ungraded exact-task candidates."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
import shutil
import subprocess
import sys

import pytest

from integrations.opencode import task_replay as replay


TASK = "update café\r\n"
CONTEXT = "environment-v1"


@pytest.fixture
def trees(tmp_path):
    before, after, cache, out = (tmp_path / name for name in ("before", "after", "cache", "out"))
    (before / "pkg").mkdir(parents=True)
    (before / "pkg/app.py").write_text("old")
    (before / "removed").touch()
    (before / "tool").write_bytes(b"\x00\xff")
    (before / "tool").chmod(0o644)
    (before / "config").write_text("unchanged")
    (before / ".git").write_text("private worktree metadata")
    shutil.copytree(before, after)
    (after / ".git").unlink()
    (after / ".git").mkdir()
    (after / ".git/config").write_text("private credentials")
    (after / "pkg/app.py").write_text("new")
    (after / "removed").unlink()
    (after / "tool").chmod(0o755)
    (after / "tests").mkdir()
    (after / "tests/test_app.py").write_text("regression")
    (after / "README.md").write_bytes(b"new documentation\r\n")
    return before, after, cache, out


@pytest.fixture
def saved(trees):
    before, after, cache, _ = trees
    receipt = replay.record(before, after, TASK, CONTEXT, cache, solution=True)
    path = cache / "solutions-v1" / (receipt["key"] + ".json")
    return receipt, path


def test_full_solution_requires_pin_and_fresh_grading(trees, saved):
    before, after, cache, out = trees
    receipt, path = saved
    assert receipt["changed_files"] == 5
    pin = receipt["solution_sha256"]
    assert pin == replay.digest(path.read_bytes())
    value = json.loads(path.read_bytes())
    initial, final = replay.inventory(before), replay.inventory(after)
    assert value["base_files_sha256"] == replay.digest(replay.canonical(initial))
    assert value["final_files_sha256"] == replay.digest(replay.canonical(final))
    assert not any(name.startswith(".git") for name in value["changes"])
    assert replay.materialize(before, TASK, CONTEXT, cache, out)["status"] == "miss"
    with pytest.raises(ValueError, match="no source changes"):
        replay.record(before, after, TASK, CONTEXT, cache)
    result = replay.materialize(before, TASK, CONTEXT, cache, out, solution_sha256=pin)
    assert result["status"] == "candidate_requires_grading" and result["model_calls"] == 0
    assert replay.inventory(out) == final and not (out / ".git").exists()
    assert replay.inventory(before) == initial
    assert (before / ".git").read_text() == "private worktree metadata"


def test_v2_artifact_stays_byte_identical_and_coexists_with_solution(tmp_path):
    before, after, cache, out = (tmp_path / name for name in ("before", "after", "cache", "out"))
    for i, root in enumerate((before, after)):
        (root / "src").mkdir(parents=True)
        for name, body in (("src/x", bytes([i])), ("outside", str(i).encode())):
            (root / name).write_bytes(body)
            (root / name).chmod(0o644)
    args = before, after, "task", "environment", cache
    original = replay.record(*args)
    assert original == {
        "key": "dd3b450012864304b8b8ede58f1673d26b7f88b033ccfd4c46e2c4371e2fa694",
        "changed_files": 1,
        "stored_bytes": 391,
    }
    artifact = cache / (original["key"] + ".json")
    assert replay.digest(artifact.read_bytes()) == (
        "4bc83164c5582b960e581830440ac793399bb91b592780ee523d71b2f01ce4cf"
    )
    receipt = replay.record(*args, solution=True)
    assert receipt["key"] != original["key"]
    replay.materialize(before, "task", "environment", cache, out)
    assert (out / "outside").read_bytes() == b"0"
    assert (out / "src/x").read_bytes() == b"\x01"


def test_round_trip_file_directory_swaps_and_read_only_files(trees):
    before, after, cache, out = trees
    (before / "tests").touch()
    (before / "README.md").mkdir()
    (before / "README.md/old").touch()
    (after / "README.md").chmod(0o444)
    pin = replay.record(before, after, TASK, CONTEXT, cache, solution=True)["solution_sha256"]
    replay.materialize(before, TASK, CONTEXT, cache, out, solution_sha256=pin)
    assert replay.inventory(out) == replay.inventory(after)


@pytest.mark.parametrize("changed", ["task", "context", "mode", "content", "extra"])
def test_any_changed_input_misses(trees, saved, changed):
    before, _, cache, out = trees
    task, context = TASK, CONTEXT
    if changed == "task":
        task = TASK.replace("\r", "")
    elif changed == "context":
        context += "2"
    elif changed == "mode":
        (before / "tool").chmod(0o755)
    elif changed == "content":
        (before / "config").write_text("new")
    else:
        (before / "untracked").touch()
    result = replay.materialize(
        before, task, context, cache, out, solution_sha256=saved[0]["solution_sha256"]
    )
    assert result["status"] == "miss" and not out.exists()


@pytest.mark.parametrize("pin", ["", "a" * 63, "g" * 64, False, "0" * 64])
def test_bad_pin_never_falls_back(trees, saved, pin):
    before, _, cache, out = trees
    with pytest.raises(ValueError):
        replay.materialize(before, TASK, CONTEXT, cache, out, solution_sha256=pin)
    assert not out.exists()


def test_valid_replacement_for_same_input_cannot_replace_pinned_solution(trees, saved, tmp_path):
    before, after, cache, out = trees
    receipt, path = saved
    (after / "tool").write_bytes(b"different script")
    with pytest.raises(ValueError, match="different solution"):
        replay.record(before, after, TASK, CONTEXT, cache, solution=True)
    other_cache = tmp_path / "other"
    replay.record(before, after, TASK, CONTEXT, other_cache, solution=True)
    shutil.copyfile(other_cache / path.relative_to(cache), path)
    with pytest.raises(ValueError, match="independent digest"):
        replay.materialize(
            before, TASK, CONTEXT, cache, out, solution_sha256=receipt["solution_sha256"]
        )
    assert not out.exists()


@pytest.mark.parametrize(
    "fault",
    [
        "base_files_sha256",
        "final_files_sha256",
        "schema",
        "key",
        "content",
        "sha256",
        "setuid",
        "bool",
        "missing",
        "duplicate",
    ],
)
def test_invalid_artifact_rejected_even_with_matching_digest(trees, saved, fault):
    before, _, cache, out = trees
    _, path = saved
    value = json.loads(path.read_bytes())
    change = value["changes"]["tool"]
    if fault in value:
        value[fault] = "0" * 64
    elif fault in ("setuid", "bool"):
        change["mode"] = 0o4755 if fault == "setuid" else True
    elif fault == "missing":
        del value["changes"]["removed"]
    elif fault in change:
        change[fault] = "bad"
    encoded = replay.canonical(value)
    if fault == "duplicate":
        encoded = b'{"key":"ignored",' + encoded[1:]
    path.write_bytes(encoded)
    with pytest.raises(ValueError):
        replay.materialize(
            before, TASK, CONTEXT, cache, out, solution_sha256=replay.digest(encoded)
        )
    assert not out.exists()


@pytest.mark.parametrize(
    "name",
    [
        "../escape",
        "/absolute",
        "a/../b",
        "a//b",
        "./b",
        "a/",
        "a\\b",
        "C:/file",
        ".git/config",
        "pkg/.GiT/config",
        "pkg/git~1/config",
        "a\x00b",
        "a:b",
        "a.",
        "aux.txt",
        "e\u0301",
        "PKG/new",
        "CONFIG",
        "config/name",
    ],
)
def test_unsafe_or_aliased_final_paths_rejected_before_output(trees, saved, name):
    before, after, cache, out = trees
    _, path = saved
    value = json.loads(path.read_bytes())
    value["changes"][name] = value["changes"].pop("README.md")
    final = replay.inventory(after)
    final[name] = final.pop("README.md")
    value["final_files_sha256"] = replay.digest(replay.canonical(final))
    encoded = replay.canonical(value)
    path.write_bytes(encoded)
    with pytest.raises(ValueError, match="path|directory"):
        replay.materialize(
            before, TASK, CONTEXT, cache, out, solution_sha256=replay.digest(encoded)
        )
    assert not out.exists() and not (out.parent / "escape").exists()


@pytest.mark.parametrize(
    "fault",
    [
        "nested_git",
        "git_file",
        "alias",
        "link",
        "hardlink",
        "fifo",
        "mode",
        "unsafe",
        "bytes",
        "files",
    ],
)
def test_unsafe_solution_never_recorded(trees, fault, monkeypatch):
    before, after, cache, _ = trees
    entry = after / "pkg/extra"
    if fault == "nested_git":
        (after / "pkg/.git").mkdir()
    elif fault == "git_file":
        (after / "pkg/.git").touch()
    elif fault == "alias":
        (after / "PKG").mkdir()
    elif fault == "link":
        entry.symlink_to(before)
    elif fault == "hardlink":
        entry.hardlink_to(before / "config")
    elif fault == "fifo":
        os.mkfifo(entry)
    elif fault == "mode":
        (after / "tool").chmod(0o4755)
    elif fault == "unsafe":
        (after / "bad\\name").touch()
    elif fault == "bytes":
        monkeypatch.setattr(replay, "MAX_BYTES", 1024)
        entry.write_bytes(b"x" * 1024)
    else:
        monkeypatch.setattr(replay, "MAX_FILES", 4)
    with pytest.raises(ValueError):
        replay.record(before, after, TASK, CONTEXT, cache, solution=True)
    assert not cache.exists()


@pytest.mark.parametrize(
    "fault",
    [
        "existing",
        "dangling",
        "parent",
        "checkout",
        "cache",
        "artifact_link",
        "artifact_hardlink",
        "namespace",
        "oversize",
    ],
)
def test_no_aliases_or_writes_outside_new_candidate(trees, saved, tmp_path, fault):
    before, _, cache, out = trees
    receipt, path = saved
    outside = tmp_path / "outside"
    initial = replay.inventory(before)
    if fault == "existing":
        out.mkdir()
        (out / "user").write_text("keep")
    elif fault == "dangling":
        out.symlink_to(outside)
    elif fault == "parent":
        out.symlink_to(tmp_path, target_is_directory=True)
        out /= "outside"
    elif fault == "checkout":
        out = before / "out"
    elif fault == "cache":
        out = cache / "out"
    elif fault == "artifact_link":
        path.rename(outside)
        path.symlink_to(outside)
    elif fault == "artifact_hardlink":
        outside.hardlink_to(path)
    elif fault == "namespace":
        path.parent.rename(outside)
        path.parent.symlink_to(outside, target_is_directory=True)
    else:
        with path.open("wb") as stream:
            stream.truncate(2 * replay.MAX_BYTES + 1)
    with pytest.raises(ValueError):
        replay.materialize(
            before, TASK, CONTEXT, cache, out, solution_sha256=receipt["solution_sha256"]
        )
    assert replay.inventory(before) == initial
    if fault == "existing":
        assert (out / "user").read_text() == "keep"
    else:
        assert not out.exists()
    if fault in {"dangling", "parent"}:
        assert not outside.exists()


def test_concurrent_recordings_and_immutable_cache(trees):
    before, after, cache, _ = trees

    def save(_):
        return replay.record(before, after, TASK, CONTEXT, cache, solution=True)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(save, range(8)))
    assert all(receipt == results[0] for receipt in results)
    assert len(list((cache / "solutions-v1").iterdir())) == 1


def test_cli_binds_exact_utf8_task_bytes(trees, tmp_path):
    before, after, cache, out = trees
    task = tmp_path / "task"
    task.write_bytes(TASK.encode())
    common = ["--task-file", task, "--context-id", CONTEXT, "--cache", cache]

    def run(*args):
        return json.loads(
            subprocess.check_output([sys.executable, replay.__file__, *args, *common])
        )

    receipt = run("record", "--solution", "--before", before, "--after", after)
    command = [
        "materialize",
        "--workspace",
        before,
        "--out",
        out,
        "--solution-sha256",
        receipt["solution_sha256"],
    ]
    task.write_bytes(TASK.replace("\r", "").encode())
    assert run(*command)["status"] == "miss" and not out.exists()
    task.write_bytes(TASK.encode())
    assert run(*command)["status"] == "candidate_requires_grading"
    assert replay.inventory(out) == replay.inventory(after)


@pytest.mark.parametrize("limit", ["MAX_BYTES", "MAX_FILES"])
def test_final_bounds_include_unchanged_files(trees, monkeypatch, limit):
    before, after, cache, out = trees
    for root in (before, after):
        (root / "config").write_bytes(b"x" * 2048)
        (root / "extra").touch()
    receipt = replay.record(before, after, TASK, CONTEXT, cache, solution=True)
    # Both the base inventory and the delta fit. The full candidate would not.
    monkeypatch.setattr(replay, limit, 2060 if limit == "MAX_BYTES" else 5)
    with pytest.raises(ValueError, match="invalid solution content|final solution inventory"):
        replay.materialize(
            before, TASK, CONTEXT, cache, out, solution_sha256=receipt["solution_sha256"]
        )
    assert not out.exists()


def test_input_edit_during_materialization_discards_only_own_output(trees, saved, monkeypatch):
    before, _, cache, out = trees
    original = replay._solution_inventory

    def change(root, contents=None):
        if root == before and out.exists():
            (before / "config").write_text("concurrent edit")
        return original(root, contents)

    monkeypatch.setattr(replay, "_solution_inventory", change)
    with pytest.raises(ValueError, match="changed during materialization"):
        replay.materialize(
            before, TASK, CONTEXT, cache, out, solution_sha256=saved[0]["solution_sha256"]
        )
    assert not out.exists() and (before / "config").read_text() == "concurrent edit"


def test_workspace_and_cache_roots_cannot_be_aliased(trees, tmp_path):
    before, after, cache, _ = trees
    link = tmp_path / "linked"
    link.symlink_to(after)
    for source, target in [
        (link, cache),
        (after, link / "cache"),
        (after, before / "cache"),
        (after, "/" + str(before / "cache")),
    ]:
        with pytest.raises(ValueError):
            replay.record(before, source, TASK, CONTEXT, target, solution=True)
    assert not cache.exists() and not (before / "cache").exists() and not (after / "cache").exists()


def test_cli_requires_explicit_flag_but_keeps_abbreviated_v2_options(trees, tmp_path):
    before, after, cache, _ = trees
    task = tmp_path / "task"
    task.write_bytes(TASK.encode())
    command = [
        sys.executable,
        replay.__file__,
        "record",
        "--bef",
        before,
        "--aft",
        after,
        "--task-file",
        task,
        "--context-id",
        CONTEXT,
        "--cache",
        cache,
    ]
    for root in (before, after):
        (root / "src").mkdir()
    (after / "src/x").touch()
    assert subprocess.run([*command, "--sol"], capture_output=True).returncode != 0
    assert not cache.exists()
    result = json.loads(subprocess.check_output(command))
    assert result == replay.record(before, after, TASK.replace("\r", ""), CONTEXT, cache)
