"""Exact-input source-change replay into a NEW workspace; no model or script execution.

This is result memoization, not semantic reuse across changed repositories. Callers
must grade the materialized candidate before accepting it. Context identifies the
external toolchain/environment contract; repository bytes alone cannot bind it.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import sys
import tempfile
import unicodedata
import zlib

SCHEMA = "cami-exact-task-replay/2"
SOLUTION_SCHEMA = "cami-exact-solution-replay/1"
SOLUTION_NAMESPACE = "solutions-v1"
MAX_BYTES = 64 * 1024 * 1024
MAX_FILES = 10000


def digest(value):
    return hashlib.sha256(value).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def encode(content):
    return base64.b64encode(zlib.compress(content)).decode()


def decode(value):
    try:
        compressed = base64.b64decode(value, validate=True)
        inflater = zlib.decompressobj()
        content = inflater.decompress(compressed, MAX_BYTES + 1)
        if len(content) > MAX_BYTES or not inflater.eof or inflater.unused_data:
            raise ValueError("oversized or malformed compressed source")
        return content
    except (zlib.error, TypeError) as error:
        raise ValueError("invalid compressed source") from error


def publish(target, encoded):
    """Publish a complete durable file without replacing a concurrent winner."""
    descriptor, temporary = tempfile.mkstemp(prefix=".replay-", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError:
            if target.is_symlink() or target.read_bytes() != encoded:
                raise ValueError("different result already recorded for exact inputs") from None
        directory = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


def inventory(root):
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("regular workspace directory required")
    result, total = {}, 0
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if relative.parts[0] == ".git":
            continue
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) > 0o777:
            raise ValueError("nonregular or hardlinked workspace entry")
        total += info.st_size
        if total > MAX_BYTES or len(result) >= MAX_FILES:
            raise ValueError("workspace exceeds replay bound")
        content = path.read_bytes()
        if len(content) != info.st_size:
            raise ValueError("workspace changed during capture")
        result[relative.as_posix()] = {"sha256": digest(content), "mode": stat.S_IMODE(info.st_mode)}
    return result


def identity(files, task, context):
    return _identity(files, task, context, SCHEMA)


def _identity(files, task, context, schema):
    if not isinstance(task, str) or not task.strip() or not isinstance(context, str) or not context:
        raise ValueError("exact task and external context identity required")
    task_bytes = task.encode("utf-8")
    if schema == SOLUTION_SCHEMA and (
        not context.strip() or len(task_bytes) > MAX_BYTES or len(context.encode()) > MAX_BYTES
    ):
        raise ValueError("invalid solution task or context")
    return digest(canonical({"schema": schema, "files": files,
                             "task_sha256": digest(task_bytes), "context": context}))


def record(before, after, task, context, cache, *, solution=False):
    """Store src/ changes by default, or a caller-curated solution with explicit opt-in."""
    if type(solution) is not bool:
        raise ValueError("solution must be a boolean")
    if solution:
        return _record_solution(before, after, task, context, cache)
    before, after, cache = Path(before).resolve(), Path(after).resolve(), Path(cache).resolve()
    if cache.is_relative_to(before) or cache.is_relative_to(after):
        raise ValueError("cache must be outside workspaces")
    initial, final = inventory(before), inventory(after)
    key = identity(initial, task, context)
    changes = {}
    for name in sorted(set(initial) | set(final)):
        if not name.startswith("src/") or initial.get(name) == final.get(name):
            continue
        changes[name] = None if name not in final else {
            **final[name], "content": encode((after / name).read_bytes())}
        if changes[name] is not None and digest(decode(changes[name]["content"])) != final[name]["sha256"]:
            raise ValueError("candidate changed during capture")
    if not changes:
        raise ValueError("no source changes to remember")
    if inventory(before) != initial or inventory(after) != final:
        raise ValueError("inputs changed during capture")
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / (key + ".json")
    value = {"schema": SCHEMA, "key": key, "base_files_sha256": digest(canonical(initial)), "changes": changes,
             "quality": "not_inferred; caller must grade materialization"}
    encoded = canonical(value)
    publish(target, encoded)
    return {"key": key, "changed_files": len(changes), "stored_bytes": len(encoded)}


def materialize(workspace, task, context, cache, output, *, solution_sha256=None):
    """Return a miss without writes, or create a fresh candidate for mandatory grading."""
    if solution_sha256 is not None:
        return _materialize_solution(workspace, task, context, cache, output, solution_sha256)
    workspace, cache, output = Path(workspace).resolve(), Path(cache).resolve(), Path(output).resolve()
    if output.is_relative_to(workspace) or output.is_relative_to(cache) or output.exists():
        raise ValueError("output must be a new path outside input and cache")
    before = inventory(workspace)
    key = identity(before, task, context)
    path = cache / (key + ".json")
    if not path.is_file():
        return {"status": "miss", "reason": "no exact task, repository and context match", "key": key}
    if path.is_symlink() or path.stat().st_size > 2 * MAX_BYTES:
        raise ValueError("invalid replay artifact")
    value = json.loads(path.read_bytes())
    if value.get("schema") != SCHEMA or value.get("key") != key or value.get("base_files_sha256") != digest(canonical(before)):
        raise ValueError("invalid replay binding")
    changes = value.get("changes")
    if not isinstance(changes, dict) or not changes or len(changes) > MAX_FILES:
        raise ValueError("invalid replay changes")
    decoded, expected, total = {}, dict(before), 0
    for name, change in changes.items():
        rel = Path(name)
        if (not name.startswith("src/") or rel.is_absolute() or str(rel) != name
                or ".." in rel.parts or ".git" in rel.parts or "\\" in name):
            raise ValueError("unsafe replay source path")
        if change is None:
            if name not in before:
                raise ValueError("cannot delete absent source")
            expected.pop(name)
            decoded[name] = None
            continue
        content = decode(change["content"])
        total += len(content)
        mode = change.get("mode")
        if total > MAX_BYTES or digest(content) != change["sha256"] or type(mode) is not int or not 0 <= mode <= 0o777:
            raise ValueError("invalid replay content or mode")
        decoded[name] = content
        expected[name] = {"sha256": change["sha256"], "mode": mode}
    # Only publish a new workspace. A failed attempt is removed, never partially
    # applied to a user's working directory.
    output.mkdir(parents=False, exist_ok=False)
    try:
        shutil.copytree(workspace, output, dirs_exist_ok=True, ignore=lambda directory, names: [".git"] if Path(directory) == workspace else [])
        if inventory(workspace) != before or inventory(output) != before:
            raise ValueError("workspace changed during copy")
        for name, content in decoded.items():
            target = output / name
            if content is None:
                target.unlink()
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
                target.chmod(expected[name]["mode"])
        if inventory(output) != expected:
            raise ValueError("materialized candidate differs")
    except BaseException:
        shutil.rmtree(output)
        raise
    return {"status": "candidate_requires_grading", "key": key, "model_calls": 0,
            "changed_files": len(changes), "output": str(output)}


def _unlinked_path(path):
    # Resolving first would turn a dangling output link into a writable new path.
    path = Path(path).absolute()
    if (
        path.anchor == "//"
        or ".." in path.parts
        or any(p.is_symlink() for p in (path, *path.parents))
    ):
        raise ValueError("noncanonical path or symlink in solution path")
    return path


def _solution_cache(cache, *workspaces):
    cache = _unlinked_path(cache)
    if any(cache.is_relative_to(w) or w.is_relative_to(cache) for w in workspaces):
        raise ValueError("solution cache must be separate from workspaces")
    return _unlinked_path(cache / SOLUTION_NAMESPACE)


def _check_component(part):
    # Reject ambiguous spellings even on a case-sensitive POSIX filesystem.
    if (
        not part
        or part.endswith((" ", "."))
        or part.casefold() in {".git", "git~1"}
        or unicodedata.normalize("NFC", part) != part
        or not part.isprintable()
        or any(c in part for c in '/\\:<>"|?*')
        or PureWindowsPath(part).is_reserved()
    ):
        raise ValueError("unsafe solution path")


def _read_regular(path, limit):
    info = path.lstat()
    mode = stat.S_IMODE(info.st_mode)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or mode > 0o777:
        raise ValueError("nonregular, hardlinked or invalid mode in solution")
    if info.st_size > limit:
        raise ValueError("solution exceeds replay bound")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("solution changed during capture")
        content = stream.read(info.st_size + 1)
    if len(content) != info.st_size:
        raise ValueError("solution changed during capture")
    return content, mode


def _solution_inventory(root, contents=None):
    """Fail on traversal errors. Never descend into top-level Git metadata."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError("regular workspace directory required")
    files, remaining = {}, MAX_BYTES
    pending = [root]
    while pending:
        directory = pending.pop()
        seen = set()
        with os.scandir(directory) as entries:
            for entry in entries:
                if directory == root and entry.name == ".git":
                    continue
                _check_component(entry.name)
                if entry.name.casefold() in seen:
                    raise ValueError("aliased solution paths")
                seen.add(entry.name.casefold())
                path = Path(entry.path)
                if entry.is_dir(follow_symlinks=False):
                    pending.append(path)
                    continue
                if len(files) >= MAX_FILES:
                    raise ValueError("workspace exceeds replay bound")
                content, mode = _read_regular(path, remaining)
                remaining -= len(content)
                name = path.relative_to(root).as_posix()
                files[name] = {"sha256": digest(content), "mode": mode}
                if contents is not None:
                    contents[name] = content
    return files


@contextmanager
def _solution_artifact(namespace, key, *, write=False):
    # publish() briefly links two names to one inode. Readers and other writers
    # must only see the durable single-link file, never that intermediate state.
    import fcntl

    directory = os.open(namespace, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
        yield namespace / (key + ".json")
    finally:
        os.close(directory)


def _record_solution(before, after, task, context, cache):
    before, after = _unlinked_path(before), _unlinked_path(after)
    namespace = _solution_cache(cache, before, after)
    initial = _solution_inventory(before)
    key = _identity(initial, task, context, SOLUTION_SCHEMA)
    contents = {}
    final = _solution_inventory(after, contents)
    changes = {
        name: None if name not in final else {**final[name], "content": encode(contents[name])}
        for name in initial.keys() | final.keys()
        if initial.get(name) != final.get(name)
    }
    if not changes or len(changes) > MAX_FILES:
        raise ValueError("empty or oversized solution change set")
    encoded = canonical(
        {
            "schema": SOLUTION_SCHEMA,
            "key": key,
            "changes": changes,
            "base_files_sha256": digest(canonical(initial)),
            "final_files_sha256": digest(canonical(final)),
        }
    )
    if len(encoded) > 2 * MAX_BYTES:
        raise ValueError("solution artifact exceeds replay bound")
    if _solution_inventory(before) != initial or _solution_inventory(after) != final:
        raise ValueError("inputs changed during capture")
    namespace.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _solution_artifact(namespace, key, write=True) as path:
        if path.is_symlink() or path.exists():
            if _read_regular(path, 2 * MAX_BYTES)[0] != encoded:
                raise ValueError("different solution already recorded for exact inputs")
        else:
            publish(path, encoded)
    return {
        "key": key,
        "changed_files": len(changes),
        "stored_bytes": len(encoded),
        "solution_sha256": digest(encoded),
    }


def _restore_solution(encoded, key, initial, contents):
    value = json.loads(encoded)
    if (
        not isinstance(value, dict)
        or canonical(value) != encoded
        or set(value) != {"schema", "key", "changes", "base_files_sha256", "final_files_sha256"}
        or value["schema"] != SOLUTION_SCHEMA
        or value["key"] != key
        or value["base_files_sha256"] != digest(canonical(initial))
    ):
        raise ValueError("invalid solution binding")
    changes = value["changes"]
    if not isinstance(changes, dict) or not changes or len(changes) > MAX_FILES:
        raise ValueError("invalid solution changes")
    expected = dict(initial)
    remaining = MAX_BYTES - sum(len(data) for name, data in contents.items() if name not in changes)
    for name, change in changes.items():
        for part in name.split("/"):
            _check_component(part)
        if change is None:
            if name not in initial:
                raise ValueError("cannot delete absent file")
            del expected[name], contents[name]
            continue
        if (
            not isinstance(change, dict)
            or set(change) != {"mode", "sha256", "content"}
            or type(change["mode"]) is not int
            or not 0 <= change["mode"] <= 0o777
            or not isinstance(change["content"], str)
        ):
            raise ValueError("invalid solution content or mode")
        content = decode(change["content"])
        remaining -= len(content)
        entry = {"mode": change["mode"], "sha256": digest(content)}
        if remaining < 0 or entry["sha256"] != change["sha256"] or entry == initial.get(name):
            raise ValueError("invalid solution content")
        contents[name], expected[name] = content, entry
    if len(expected) > MAX_FILES or digest(canonical(expected)) != value["final_files_sha256"]:
        raise ValueError("invalid final solution inventory")
    _check_solution_paths(expected)
    return expected, len(changes)


def _check_solution_paths(files):
    """Check all final paths together, including parents shared with unchanged files."""
    aliases = {}
    for name in files:
        path = Path(name)
        for prefix in (path, *path.parents):
            spelling = prefix.as_posix()
            if aliases.setdefault(spelling.casefold(), spelling) != spelling:
                raise ValueError("aliased solution paths")
            if spelling != name and spelling in files:
                raise ValueError("file is also a directory")


def _materialize_solution(workspace, task, context, cache, output, solution_sha256):
    if not isinstance(solution_sha256, str) or not re.fullmatch("[0-9a-fA-F]{64}", solution_sha256):
        raise ValueError("expected independent solution SHA-256")
    workspace, output = _unlinked_path(workspace), _unlinked_path(output)
    namespace = _solution_cache(cache, workspace, output)
    if output.is_relative_to(workspace) or output.exists():
        raise ValueError("output must be a new path outside input and cache")
    contents = {}
    initial = _solution_inventory(workspace, contents)
    key = _identity(initial, task, context, SOLUTION_SCHEMA)
    try:
        with _solution_artifact(namespace, key) as path:
            encoded = _read_regular(path, 2 * MAX_BYTES)[0]
    except FileNotFoundError:
        return {
            "status": "miss",
            "reason": "no exact task, repository and context match",
            "key": key,
        }
    if digest(encoded) != solution_sha256.lower():
        raise ValueError("solution artifact does not match independent digest")
    expected, count = _restore_solution(encoded, key, initial, contents)

    # Build only the final files from verified bytes. This also handles file/directory
    # replacements without applying a sequence of potentially overlapping edits.
    output.mkdir(mode=0o700)
    try:
        for name, content in contents.items():
            target = output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(content)
                os.fchmod(stream.fileno(), expected[name]["mode"])
        if _solution_inventory(workspace) != initial or _solution_inventory(output) != expected:
            raise ValueError("workspace or candidate changed during materialization")
    except BaseException:
        shutil.rmtree(output)
        raise
    return {
        "status": "candidate_requires_grading",
        "key": key,
        "model_calls": 0,
        "changed_files": count,
        "output": str(output),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    remember = commands.add_parser("record", help="Remember source changes; this does not certify quality")
    remember.add_argument("--before", type=Path, required=True)
    remember.add_argument("--after", type=Path, required=True)
    remember.add_argument("--solution", action="store_true",
                          help="Record every file change in a trusted, clean solution")
    reuse = commands.add_parser("materialize", help="Create a new candidate that still requires grading")
    reuse.add_argument("--workspace", type=Path, required=True)
    reuse.add_argument("--out", type=Path, required=True)
    reuse.add_argument("--solution-sha256", metavar="HEX",
                       help="Replay a full solution using the independently kept record digest")
    for command in (remember, reuse):
        command.add_argument("--task-file", type=Path, required=True)
        command.add_argument("--context-id", required=True, help="Caller-bound external environment/toolchain identity")
        command.add_argument("--cache", type=Path, required=True)
    args = parser.parse_args()
    full = args.solution if args.command == "record" else args.solution_sha256 is not None
    if full:
        # Preserve argparse's v2 abbreviations without letting --s opt into broader capture.
        flag = "--solution" if args.command == "record" else "--solution-sha256"
        if not any(arg.partition("=")[0] == flag for arg in sys.argv[1:]):
            parser.error(f"spell out {flag} to opt in to full solutions")
        task = _read_regular(args.task_file, MAX_BYTES)[0].decode("utf-8")
    else:
        task = args.task_file.read_text()
    if args.command == "record":
        result = record(args.before, args.after, task, args.context_id, args.cache,
                        solution=args.solution)
    else:
        result = materialize(args.workspace, task, args.context_id, args.cache, args.out,
                             solution_sha256=args.solution_sha256)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
