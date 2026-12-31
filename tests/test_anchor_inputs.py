import errno
import json
from unittest.mock import patch

import pytest

from cami.artifacts import read_jsonl, write_jsonl
from cami.errors import InputError, ResourceError
from cami.inputs import check_inputs
from cami.repository import git, resolve


def set_anchors(config, *pairs):
    path = config.parent / "provenance.jsonl"
    row = json.loads(path.read_text())
    row["anchors"] = [dict(row["anchors"][0], observed_commit=rev, path=name)
                      for rev, name in pairs]
    path.write_text(json.dumps(row) + "\n")


def test_anchor_queries_are_per_revision_and_per_call(repo):
    parent = repo.commit({"module.py": "", "dir/a b": "", "old": ""})
    child = repo.commit({"old": None, "new": ""})
    config = repo.config(parent, [child])
    pairs = [(parent, "module.py"), (child, "module.py"), (parent, "dir/a b"),
             (parent, "old"), (child, "new")] * 2
    set_anchors(config, *pairs)
    with (
        patch("cami.inputs.resolve", wraps=resolve) as revisions,
        patch("cami.inputs.git", wraps=git) as trees,
    ):
        for _ in range(2):
            anchors = check_inputs(config).provenance[0].anchors
            assert [(a.observed_commit, a.path) for a in anchors] == pairs
    assert [call.args[1] for call in revisions.call_args_list] == [parent, child] * 2
    assert [call.args[1:] for call in trees.call_args_list] == [
        ("ls-tree", "-z", parent, "--", "module.py", "dir/a b", "old"),
        ("ls-tree", "-z", child, "--", "module.py", "new"),
    ] * 2
    set_anchors(config, *pairs, (child, "old"))
    with pytest.raises(InputError, match="^anchor evidence absent: old$"):
        check_inputs(config)


def test_literal_batches_are_bounded_and_keep_git_pathspec_semantics(repo):
    ordinary = [f"dir/f{i}" for i in range(600)]
    unusual = ["--help", "tab\tand\nnewline", "α", "q?", "[abc]", "x" * 150]
    parent = repo.commit(dict.fromkeys(["module.py", *ordinary, *unusual], ""))
    config = repo.config(parent, [repo.commit({})])
    singles = [*unusual, ":module.py", "."]
    set_anchors(config, *((parent, path) for path in [*ordinary, *singles]))
    with patch("cami.inputs.git", wraps=git) as trees:
        check_inputs(config)
    paths = [call.args[5:] for call in trees.call_args_list]
    assert [len(group) for group in paths[:-len(singles)]] == [256, 256, 88]
    assert paths[-len(singles):] == [(name,) for name in singles]


@pytest.mark.parametrize("bad", ["dir", "dir/sub", "link", "submodule"])
def test_unsupported_anchors_with_descendants(repo, bad):
    parent = repo.commit({"module.py": "", "dir/sub/file": ""})
    blob = repo.git("rev-parse", f"{parent}:module.py")
    repo.git("update-index", "--add", "--cacheinfo", f"120000,{blob},link")
    repo.git("update-index", "--add", "--cacheinfo", f"160000,{parent},submodule")
    repo.git("commit", "-qm", "unsupported modes")
    child = repo.git("rev-parse", "HEAD")
    config = repo.config(parent, [child])
    set_anchors(config, (child, "module.py"), (child, bad), (child, "dir/sub/file"),
                (child, "missing"))
    with pytest.raises(InputError) as error:
        check_inputs(config)
    assert str(error.value) == f"unsupported anchor evidence: {bad}"


@pytest.mark.parametrize("revision,reason", [
    ("HEAD", "anchor requires resolved object ID"),
    ("--help", "invalid Git revision"),
    ("bad\0rev", "invalid Git revision"),
])
def test_anchor_errors_follow_input_order(repo, revision, reason):
    parent = repo.commit({"module.py": ""})
    config = repo.config(parent, [repo.commit({})])
    good, missing, invalid = (parent, "module.py"), (parent, "absent"), (revision, "module.py")
    for pairs, message in [([good, missing, invalid], "anchor evidence absent: absent"),
                           ([good, invalid, missing], reason)]:
        set_anchors(config, *pairs)
        with pytest.raises(InputError) as error:
            check_inputs(config)
        assert str(error.value) == message


def test_scenario_mismatch_stays_between_earlier_and_later_anchor_errors(repo):
    parent = repo.commit({"module.py": ""})
    config = repo.config(parent, [repo.commit({})])
    claims = config.parent / "claims.jsonl"
    provenance = config.parent / "provenance.jsonl"
    claim, = read_jsonl(claims)
    row, = read_jsonl(provenance)
    write_jsonl(claims, [claim, dict(claim, claim_id="second")])
    later = dict(row, claim_id="second", scenario_id="other",
                 anchors=[dict(row["anchors"][0], path="later")])
    write_jsonl(provenance, [row, later])
    with pytest.raises(InputError, match="^provenance scenario mismatch$"):
        check_inputs(config)
    row["anchors"][0]["path"] = "earlier"
    write_jsonl(provenance, [row, later])
    with pytest.raises(InputError, match="^anchor evidence absent: earlier$"):
        check_inputs(config)


@pytest.mark.parametrize("failure", [InputError("batch failed"), OSError(errno.E2BIG, "argv")])
def test_batch_failure_replays_individual_paths_in_order(repo, monkeypatch, failure):
    parent = repo.commit({"module.py": ""})
    config = repo.config(parent, [repo.commit({})])
    set_anchors(config, (parent, "module.py"), (parent, "missing"), (parent, "other"))

    def lookup(root, *args):
        if len(args) > 5:
            raise failure
        return git(root, *args)

    monkeypatch.setattr("cami.inputs.git", lookup)
    with pytest.raises(InputError, match="^anchor evidence absent: missing$"):
        check_inputs(config)


@pytest.mark.parametrize("failure", [ResourceError("Git command timed out"), PermissionError()])
def test_batch_resource_errors_are_not_retried(repo, failure):
    parent = repo.commit({"module.py": "", "other": ""})
    config = repo.config(parent, [repo.commit({})])
    set_anchors(config, (parent, "module.py"), (parent, "other"))
    with patch("cami.inputs.git", side_effect=failure) as trees:
        with pytest.raises(type(failure)) as error:
            check_inputs(config)
    assert error.value is failure
    assert trees.call_count == 1
