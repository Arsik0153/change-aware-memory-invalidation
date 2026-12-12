"""One bounded read of a stopped workspace. Never resolve a candidate path."""

import hashlib
import os
from pathlib import Path
import stat
import tempfile

from integrity import load, require, same

SCRATCH = ".pytest-tmp"
LIMIT = 64 * 1024**2
DIRECTORY = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY


def startup(task, workspace, expected):
    # The admitted trees have no source links. Even an empty scratch directory
    # or a missing component invalidates the claim that it appeared later.
    require(not task["symlinks"], "unexpected source links")
    prefix = task["source_prefix"].strip("/")
    for path in [prefix, "tests", *task["fixture_inventory"], *expected]:
        require(SCRATCH not in path.split("/"), "scratch overlaps input")
    require(stat.S_ISDIR(workspace.lstat().st_mode), "non-directory checkout")
    try:
        (workspace / SCRATCH).lstat()
    except FileNotFoundError:
        require(snapshot(workspace, None, {}) == expected, "checkout drift at startup")
        return {"task_id": task["id"], "scratch_absent": True, "inventory": expected}
    raise ValueError("scratch at startup")


def destination(path, target, records):
    """Check raw components against recorded types, never the host filesystem."""
    require(target and "\\" not in target, "unsafe target")
    if target.startswith("/"):
        require(target.startswith("/workspace/.pytest-tmp/"), "external target")
        parts = [SCRATCH]
        names = target[len("/workspace/.pytest-tmp/") :].split("/")
    else:
        parts = path.split("/")[:-1]
        names = target.split("/")
    for name in names:
        require(records["/".join(parts)]["type"] == "directory", "indirect link")
        if name == "..":
            require(len(parts) > 1, "scratch escape")
            parts.pop()
        else:
            require(name not in ("", ".", ".git"), "ambiguous target")
            parts.append(name)
        require("/".join(parts) in records, "dangling target")
    key = "/".join(parts)
    require(
        len(parts) > 1 and records[key]["type"] in ("file", "directory") and not path.startswith(key + "/"),
        "cyclic or indirect link",
    )
    return key


def snapshot(workspace, shadow, records):
    """Copy ordinary submission bytes by descriptor. Include Git in the audit only."""
    total = 0
    unsafe = False
    inventory = {}

    def visit(fd, parent):
        nonlocal total, unsafe
        with os.scandir(fd) as entries:
            for entry in entries:
                name = entry.name
                path = parent + name
                require(
                    len(records) < 16384 and path.count("/") < 48 and len(os.fsencode(path)) <= 1024,
                    "workspace inventory limit",
                )
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                mode = info.st_mode
                parts = path.split("/")
                area = {SCRATCH: "scratch", ".git": "git"}.get(parts[0], "submission")
                record = records[path] = dict(area=area, mode=mode, bytes=info.st_size)
                if (
                    "\\" in name
                    or ".git" in parts[1:]
                    or SCRATCH in parts[1:]
                    or (path in (SCRATCH, ".git") and not stat.S_ISDIR(mode))
                ):
                    unsafe = True
                out = shadow / path if shadow is not None and area == "submission" else None
                if stat.S_ISDIR(mode):
                    record["type"] = "directory"
                    if out:
                        out.mkdir(mode=0o755)
                    child = os.open(name, DIRECTORY, dir_fd=fd)
                    try:
                        require(os.path.samestat(info, os.fstat(child)), "directory replaced")
                        visit(child, path + "/")
                    finally:
                        os.close(child)
                elif info.st_nlink != 1:
                    record.update(type="hardlink", links=info.st_nlink)
                    unsafe = True
                elif stat.S_ISLNK(mode):
                    target = os.readlink(name, dir_fd=fd)
                    record.update(
                        type="symlink", target=target, sha256=hashlib.sha256(os.fsencode(target)).hexdigest()
                    )
                    if area != "scratch":
                        unsafe = True
                elif stat.S_ISREG(mode):
                    total += info.st_size
                    require(total <= LIMIT, "workspace byte limit")
                    with os.fdopen(
                        os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb"
                    ) as f:
                        opened = os.fstat(f.fileno())
                        require(os.path.samestat(info, opened) and opened.st_nlink == 1, "file replaced")
                        data = f.read(info.st_size + 1)
                        require(len(data) == info.st_size and os.fstat(f.fileno()).st_nlink == 1, "file changed")
                    record.update(type="file", sha256=hashlib.sha256(data).hexdigest())
                    if out:
                        with out.open("xb") as stream:
                            stream.write(data)
                        out.chmod(0o755 if mode & 0o111 else 0o644)
                    if area == "submission":
                        inventory[path] = dict(
                            mode="100755" if mode & 0o111 else "100644", bytes=len(data), sha256=record["sha256"]
                        )
                else:
                    record["type"] = "special"
                    unsafe = True

    root = os.open(workspace, DIRECTORY)
    try:
        visit(root, "")
    finally:
        os.close(root)
    require(not unsafe, "unsafe workspace entry")
    for path, record in records.items():
        if record["type"] == "symlink":
            record["destination"] = destination(path, record["target"], records)
    return inventory


def retain(workspace, folder, save):
    """Publication may fail before grading. Preserve only after proven cleanup."""
    records = {}
    try:
        snapshot(workspace, None, records)
    finally:
        save(folder / "intake.json", dict(accepted=False, records=records))


def grade(cases, task, workspace, answers, folder, call, save, *, control=None):
    records = {}
    audit = dict(records=records, accepted=False)
    with tempfile.TemporaryDirectory(dir=folder, prefix="intake-") as tmp:
        shadow = Path(tmp)
        try:
            actual = snapshot(workspace, shadow, records)
            original = task["fixture_inventory"]
            expected = original if control is None else control
            require(
                same(
                    load(folder / "startup.json"),
                    dict(task_id=task["id"], scratch_absent=True, inventory=expected),
                ),
                "missing startup proof",
            )
            if control is not None:
                require(actual == expected, "control changed")
            else:
                require(
                    same(load(folder / "evidence/scratch-start.json"), {"absent": True}), "scratch before turn"
                )
            changes = sorted(k for k in actual.keys() | original.keys() if actual.get(k) != original.get(k))
            audit["changes_including_cache"] = changes
            policy = cases.submission_inventory(task, shadow)
            accounted = policy["tracked_input_changes"] + policy["added_noncache_paths"]
            require(
                actual == policy["inventory"]
                and sorted(accounted) == [k for k in changes if not cases.generated_cache(k)],
                "unaccounted change",
            )
            audit["accepted"] = True
        finally:
            save(folder / "intake.json", audit)
        # Only the existing grader constructs the canonical tree, mounts it and
        # interprets its result. It never sees the candidate's actual workspace.
        verdict = cases.grade(task, shadow, answers, folder, call)
        require(same(load(folder / "submission-inventory.json"), policy), "submission changed")
        return verdict
