import errno
import subprocess
from unittest.mock import patch

import pytest

from cami import repository
from cami.errors import InputError, ResourceError
from cami.repository import chain, git, resolve


@pytest.mark.parametrize("algorithm, size", [("sha1", 512), ("sha256", 256)])
def test_full_ids_are_batched_across_boundaries(tmp_path, algorithm, size):
    git(tmp_path, "init", "-q", f"--object-format={algorithm}")
    data = "".join(
        f"commit refs/heads/test\ncommitter Fixture <f@example.invalid> {1700000000+i} +0000\n"
        "data 3\nrow\n\n"
        for i in range(size + 2)
    )
    git(tmp_path, "fast-import", "--quiet", input_bytes=data.encode())
    ids = git(tmp_path, "rev-list", "--reverse", "refs/heads/test").decode().splitlines()
    assert len(ids) == size + 2
    with patch.object(repository, "git", wraps=git) as calls:
        children = tuple(ids[1:])
        assert chain(tmp_path, "test~" + str(size + 1), children) == (ids[0], children)
        assert calls.call_count == 3  # parent resolution and two batches


def test_chain_resolves_names_abbreviations_and_tag_objects(repo):
    base, first, last = (repo.commit({}) for _ in range(3))
    repo.git("tag", "-a", "middle", first, "-m", "annotated")
    tag = repo.git("rev-parse", "middle")
    assert chain(repo.root, "HEAD~2", ()) == (base, ())
    for children in ((first[:12], "HEAD"), ("middle", last.upper()), (tag, last)):
        assert chain(repo.root, base, children) == (base, (first, last))


def test_chain_checks_every_edge_and_ignores_replacements(repo):
    base, first, last = (repo.commit({}) for _ in range(3))
    merge = repo.git("commit-tree", "HEAD^{tree}", "-p", first, "-p", last, "-m", "merge")
    repo.git("replace", "--graft", last, base)
    assert chain(repo.root, base, (first, last)) == (base, (first, last))
    for children, bad, previous in [
        ((first, merge), merge, first), ((first, first), first, first),
        ((last, first), last, base), ((base,), base, base),
    ]:
        with pytest.raises(InputError) as raised:
            chain(repo.root, base, children)
        assert str(raised.value) == f"{bad} must have exactly one parent, {previous}"


def test_chain_resolves_all_children_before_reporting_bad_edges(repo):
    base, _, last = (repo.commit({}) for _ in range(3))
    for bad in ("0" * len(base), repo.git("rev-parse", "HEAD^{tree}")):
        with pytest.raises(InputError) as expected:
            resolve(repo.root, bad)
        with pytest.raises(InputError) as raised:
            chain(repo.root, base, (last, bad))
        assert str(raised.value) == str(expected.value)


def test_invalid_revision_never_becomes_a_batch_argument(repo):
    base = repo.commit({})
    for bad in ("--all", "HEAD\0", "--max-count=".ljust(len(base), "1")):
        with patch.object(repository, "git", wraps=git) as calls:
            with pytest.raises(InputError, match="invalid Git revision"):
                chain(repo.root, base, (bad,))
            assert calls.call_count == 1  # only the base was sent to Git


def test_chain_preserves_ambiguous_revision_filename_error(repo):
    base, first, last = (repo.commit({}) for _ in range(3))
    (repo.root / first).touch()
    with pytest.raises(InputError) as expected:
        git(repo.root, "rev-list", "--parents", "-n", "1", first)
    with pytest.raises(InputError) as raised:
        chain(repo.root, base, (first, last))
    assert str(raised.value) == str(expected.value)


def test_commit_graph_cannot_stand_in_for_missing_commit(repo):
    base, first, last = (repo.commit({}) for _ in range(3))
    repo.git("commit-graph", "write", "--reachable")
    (repo.root / ".git" / "objects" / first[:2] / first[2:]).unlink()
    with pytest.raises(InputError) as expected:
        resolve(repo.root, first)
    with pytest.raises(InputError) as raised:
        chain(repo.root, base, (first, last))
    assert str(raised.value) == str(expected.value)


def test_chain_respects_shallow_boundary_even_with_base_present(repo, tmp_path):
    base, first, last = (repo.commit({}) for _ in range(3))
    repo.git("branch", "old", base)
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth=2", "--no-single-branch", "--no-local",
                    repo.root, shallow], check=True)
    assert chain(shallow, first, (last,)) == (first, (last,))
    with pytest.raises(InputError, match=f"{first} must have exactly one parent, {base}"):
        chain(shallow, base, (first, last))


@pytest.mark.parametrize("failure", [
    InputError("unsupported option"), ResourceError("timed out"), OSError(errno.E2BIG, "argv"),
    b"", b"bad row\xff\n",
])
def test_inconclusive_batch_retries_individual_checks(repo, monkeypatch, failure):
    base, first, last = (repo.commit({}) for _ in range(3))
    calls = []

    def probe(path, *args):
        calls.append(args)
        if "--no-walk=unsorted" in args:
            if isinstance(failure, Exception):
                raise failure
            return failure
        return git(path, *args)

    monkeypatch.setattr(repository, "git", probe)
    assert chain(repo.root, base, (first, last)) == (base, (first, last))
    assert len(calls) == 6
    assert calls[-1] == ("rev-list", "--parents", "-n", "1", last)
    with pytest.raises(InputError, match=f"{last} must have exactly one parent, {base}"):
        chain(repo.root, base, (last,))
