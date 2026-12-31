import subprocess

import pytest

from cami.cli import main
from cami.errors import InputError
from cami.product import git_snapshot
from cami.repository import MAX_FILE_BYTES, git


@pytest.fixture
def reads(monkeypatch):
    calls = []

    def observe(root, *args, input_bytes=None):
        if args[:2] == ("cat-file", "--batch"):
            calls.append(input_bytes.decode().splitlines())
        elif args[0] == "cat-file":
            assert args[1] == "blob"
            calls.append([args[2]])
        return git(root, *args, input_bytes=input_bytes)

    monkeypatch.setattr(git_snapshot, "git", observe)
    return calls


def test_selected_objects_keep_path_modes_and_binary_bytes(repo, reads):
    raw = b"\x00\xff\nblob 42\r\nno final newline"
    (repo.root / "binary.py").write_bytes(raw)
    (repo.root / "link.py").symlink_to("binary.py")
    (repo.root / "directory").symlink_to("missing")
    base = repo.commit({
        "empty.py": "", "plain.py": "binary.py", "run.py": "binary.py",
        "large.py": "x" * (MAX_FILE_BYTES + 1),
        "pointer.py": "version https://git-lfs.github.com/spec/v1\noid sha256:abc\n",
        "tsconfig.json": "{}", "dist/ignored.py": "ignored",
    })
    repo.git("update-index", "--chmod=+x", "run.py")
    repo.git("update-index", "--add", "--cacheinfo", f"160000,{base},vendor")
    repo.git("commit", "-qm", "modes")
    (repo.root / "binary.py").write_bytes(b"dirty")

    snapshot = git_snapshot.read_product_snapshot(repo.root, "HEAD", None)
    assert [(b.path, b.mode, b.content, b.limitation) for b in snapshot.blobs] == [
        ("binary.py", "100644", raw, None),
        ("directory", "120000", None, "symlink_unsupported"),
        ("empty.py", "100644", b"", None),
        ("large.py", "100644", None, "file_too_large"),
        ("link.py", "120000", None, "symlink_unsupported"),
        ("plain.py", "100644", b"binary.py", None),
        ("pointer.py", "100644", None, "lfs_unsupported"),
        ("run.py", "100755", b"binary.py", None),
        ("vendor", "160000", None, "submodule_unsupported"),
    ]
    blobs = snapshot.by_path()
    assert blobs["link.py"].object_id == blobs["plain.py"].object_id == blobs["run.py"].object_id
    expected = ("binary.py", "empty.py", "plain.py", "pointer.py")
    assert reads == [[blobs[p].object_id for p in expected]]


def test_batches_bound_both_count_and_bytes_across_duplicate_paths(repo, reads, monkeypatch):
    monkeypatch.setattr(git_snapshot, "_BATCH_OBJECTS", 2)
    monkeypatch.setattr(git_snapshot, "_BATCH_BYTES", 5)
    files = {"a.py": "a", "b.py": "b", "c.py": "cc", "d.py": "dddd", "e.py": "e", "f.py": "a"}
    repo.commit(files)
    blobs = git_snapshot.read_product_snapshot(repo.root, "HEAD", None).by_path()
    assert {p: b.content for p, b in blobs.items()} == {p: s.encode() for p, s in files.items()}
    assert reads == [[blobs[name + ".py"].object_id for name in batch]
                     for batch in ("ab", "c", "de")]


def test_only_read_configuration_reachable_from_selected_sources(repo, reads):
    repo.commit({
        "src/a.ts": "export const a = 1", "other/b.ts": "throw 2",
        "src/package.json": '{"type":"module"}', "package.json": '{"name":"example"}',
        "other/package.json": '{"name":"other"}', "unrelated.json": "unrelated",
        "tsconfig.json": '{"extends":"./build/base"}', "jsconfig.json": '{"unused":true}',
        "build/base.json": '{"extends":"../tsconfig"}', "build/ignored.ts": "ignored",
    })
    git_snapshot.read_product_snapshot(repo.root, "HEAD", ("absent",))
    assert reads == []
    blobs = git_snapshot.read_product_snapshot(repo.root, "HEAD", ("src",)).by_path()
    expected = ["src/a.ts", "package.json", "src/package.json", "tsconfig.json", "build/base.json"]
    assert sorted(blobs) == sorted(expected)
    assert reads == [[blobs[p].object_id] for p in expected]


@pytest.mark.parametrize("second", [
    b"", b"b missing\n", b"b blob 2", b"b tree 2\nxy\n", b"a blob 2\nxy\n",
    b"b blob 1\nx\n", b"b blob z\nxy\n", b"b blob 2\nx\n", b"b blob 2\nxy",
    b"b blob 2\nxy!", b"b blob 2\nxy\nextra", b"\xff\n",
])
def test_reject_incomplete_or_misaligned_batch(tmp_path, monkeypatch, second):
    data = b"a blob 1\nx\n" + second
    monkeypatch.setattr(git_snapshot, "git", lambda *args, **kwargs: data)
    with pytest.raises(InputError, match="Git"):
        git_snapshot._read_batch(tmp_path, {"a": 1, "b": 2})


@pytest.mark.parametrize("failure, code, message", [
    ("missing", 2, "input error: Git blob unavailable offline"),
    ("exit", 2, "input error: bad object"),
    ("timeout", 3, "resource unavailable: Git command timed out"),
])
def test_batch_preserves_offline_invocation_and_errors(repo, monkeypatch, capsys,
                                                     failure, code, message):
    repo.commit({"a.py": "pass"})
    run = subprocess.run

    def fail_batch(args, **kwargs):
        if args[-2:] != ["cat-file", "--batch"]:
            return run(args, **kwargs)
        assert "--no-replace-objects" in args and "--no-optional-locks" in args
        assert "core.fsmonitor=false" in args
        assert kwargs["env"]["GIT_NO_LAZY_FETCH"] == "1"
        assert kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"
        if failure == "timeout":
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        if failure == "missing":
            response = kwargs["input"].strip() + b" missing\n"
            return subprocess.CompletedProcess(args, 0, response, b"")
        return subprocess.CompletedProcess(args, 1, b"", b"bad object")

    monkeypatch.setattr(subprocess, "run", fail_batch)
    assert main(["find", "x", "--repo", str(repo.root), "--revision", "HEAD"]) == code
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err.startswith(message)
