import json
import os

import pytest

from cami.artifacts import canonical, file_hash, read_json, read_jsonl
from cami.demo import POLICIES, create_fixture
from cami.engine import run_experiment
from cami.errors import IncompleteError, InputError
from cami.models import MemoryState


def test_policies_replay_and_cache(tmp_path):
    config = create_fixture(tmp_path / "fixture")
    outputs = {}
    for policy in POLICIES:
        output = tmp_path / policy
        run_experiment(config.parent / f"{policy}.json", output)
        outputs[policy] = read_jsonl(output / "states.jsonl")
    for policy in ("all_validate", "file_validate", "symbol_validate"):
        states = outputs[policy]
        removed = [s for s in states if s["claim_id"] == "removed-exists"]
        assert [s["state"] for s in removed] == ["valid", "retired", "valid"]
        signature = [s for s in states if s["claim_id"] == "add-signature"]
        assert [s["state"] for s in signature] == ["valid", "stale", "valid"]
    assert all(s["available"] for s in outputs["keep_all"])
    assert all(not s["available"] for s in outputs["clear_all"])
    assert all(s["state"] == "valid" for s in outputs["clear_all"])
    assert all(not s["available"] for s in outputs["file_invalidate"])
    stable = [s for s in outputs["symbol_validate"] if s["claim_id"] == "stable-exists"]
    assert all(s["basis"] == "carried_forward" for s in stable)
    assert len({s["last_checked_commit"] for s in stable}) == 1
    for policy in ("keep_all", "clear_all"):
        assert all(c["index_seconds"] == 0 for c in read_jsonl(tmp_path / policy / "costs.jsonl"))
    with pytest.raises(InputError):
        run_experiment(config, tmp_path / "keep_all")
    data = read_json(config)
    data["cache_dir"] = "cache"
    data["policy"]["id"] = "all_validate"
    config.write_text(json.dumps(data))
    run_experiment(config, tmp_path / "cold")
    run_experiment(config, tmp_path / "warm")
    cold, warm = (read_jsonl(tmp_path / p / "costs.jsonl")[1:] for p in ("cold", "warm"))
    assert sum(c["actual_validations"] for c in cold) == 15
    assert sum(c["actual_validations"] for c in warm) == 0
    assert sum(c["logical_validations"] for c in warm) == 15
    assert sum(c["reconstructed_validation_seconds"] for c in warm) > 0


def test_labels_do_not_affect_run(tmp_path):
    config = create_fixture(tmp_path / "fixture")
    run_experiment(config, tmp_path / "first")
    (config.parent / "labels.jsonl").unlink()
    run_experiment(config, tmp_path / "second")
    for artifact in ("claims", "provenance", "states", "selections"):
        assert read_jsonl(tmp_path / "first" / f"{artifact}.jsonl") == read_jsonl(tmp_path / "second" / f"{artifact}.jsonl")


def test_uncertainty_rechecked(repo):
    a = repo.commit({"module.py": "def f(): pass\n"})
    b = repo.commit({"module.py": "def f(\n"})
    c = repo.commit({})
    config = repo.config(a, [b, c])
    out = config.parent / "out"
    run_experiment(config, out)
    states = read_jsonl(out / "states.jsonl")
    assert all(s["state"] == "needs_validation" and not s["available"] for s in states)
    assert len(read_jsonl(out / "validations.jsonl")) == 2


def test_depth_and_independent_change(repo):
    a = repo.commit({"module.py": "def f(): return g()\ndef g(): return 1\ndef independent(): return 1\n"})
    b = repo.commit({"module.py": "def f(): return g()\ndef g(): return 2\ndef independent(): return 1\n"})
    config = repo.config(a, [b])
    data = read_json(config)
    for depth, expected in [(0, 0), (1, 1), (2, 1)]:
        data["policy"]["dependency_depth"] = depth
        config.write_text(json.dumps(data))
        out = config.parent / f"depth{depth}"
        run_experiment(config, out)
        assert len(read_jsonl(out / "validations.jsonl")) == expected
    c = repo.commit({"module.py": "def f(): return g()\ndef g(): return 2\ndef independent(): return 3\n"})
    config = repo.config(b, [c])
    out = config.parent / "independent"
    run_experiment(config, out)
    assert not read_jsonl(out / "validations.jsonl")


def test_exact_subject_selected_even_with_other_anchor(repo):
    a = repo.commit({"module.py": "def f(): pass\ndef g(): pass\n"})
    b = repo.commit({"module.py": "def g(): pass\n"})
    config = repo.config(a, [b])
    path = config.parent / "provenance.jsonl"
    row = json.loads(path.read_text())
    row["anchors"][0]["qualname"] = "g"
    path.write_text(json.dumps(row) + "\n")
    out = config.parent / "out"
    run_experiment(config, out)
    assert read_jsonl(out / "states.jsonl")[0]["state"] == "retired"


def test_import_rebinding_selects_unchanged_caller(repo):
    a = repo.commit({"module.py":"from a import g\ndef f(): return g()\n", "a.py":"def g(): return 1\n", "b.py":"def g(): return 2\n"})
    b = repo.commit({"module.py":"from b import g\ndef f(): return g()\n"})
    config = repo.config(a,[b])
    out = config.parent / "out"
    run_experiment(config,out)
    assert read_jsonl(out / "selections.jsonl")[0]["selected"]


@pytest.mark.parametrize('cross_module', [False, True])
def test_file_policy_conservatively_checks_unresolved_transitive_support(repo, cross_module):
    files = {"module.py": "def f(): return g()\ndef g(): return missing()\n"}
    if cross_module:
        files = {"module.py": "from dependency import g\ndef f(): return g()\n",
                 "dependency.py": "def g(): return missing()\n"}
    parent = repo.commit(files)
    child = repo.commit({})
    config = repo.config(parent, [child], policy="file_validate")
    out = config.parent / "out"
    run_experiment(config, out)
    selection = read_jsonl(out / "selections.jsonl")[0]
    assert selection["selected"]
    assert "graph_free_unresolved_fallback" in selection["reasons"]
    assert len(read_jsonl(out / "validations.jsonl")) == 1


@pytest.mark.parametrize('policy', ['symbol_validate', 'file_validate', 'all_validate'])
def test_same_blob_symlink_transition_withholds_and_restores(repo, tmp_path, policy):
    parent = repo.commit({'module.py': 'def f(): pass\n'})
    oid = repo.git('rev-parse', f'{parent}:module.py')
    repo.git('update-index', '--cacheinfo', f'120000,{oid},module.py')
    repo.git('commit', '-qm', 'same bytes become an unsupported symlink')
    link = repo.git('rev-parse', 'HEAD')
    repo.git('update-index', '--cacheinfo', f'100644,{oid},module.py')
    repo.git('commit', '-qm', 'same bytes become a regular source file again')
    restored = repo.git('rev-parse', 'HEAD')
    config = repo.config(parent, [link, restored], policy=policy)
    out = tmp_path / 'run'
    run_experiment(config, out)
    states = read_jsonl(out / 'states.jsonl')
    assert [row['available'] for row in states] == [False, True]
    assert [row['last_checked_commit'] for row in states] == [link, restored]
    assert [row['last_verdict'] for row in states] == ['insufficient_evidence', 'supported']


def test_each_checkpoint_publishes_the_complete_canonical_prefix(repo, monkeypatch):
    parent = repo.commit({"module.py": "def f(): return 1\n"})
    first = repo.commit({})
    second = repo.commit({"module.py": "def f(): return 2\n", "café.txt": "edit"})
    children = [first, second, repo.commit({})]
    config = repo.config(parent, children, policy="file_validate")
    out = config.parent / "out"
    prefix_lengths = {
        "states": (1, 2, 3),
        "selections": (1, 2, 3),
        "validations": (0, 1, 1),
        "costs": (2, 3, 4),
        "transitions": (1, 2, 3),
    }
    published = []
    encoded = []
    replace, dump = os.replace, MemoryState.model_dump

    def observe_replace(src, dst):
        replace(src, dst)
        if dst.parent == out and dst.stem in prefix_lengths:
            published.append((dst.stem, dst.read_bytes()))
            if len(published) == len(prefix_lengths):
                # The next checkpoint must be independent of prior files on disk.
                (out / "states.jsonl").write_bytes(b"corrupt\n")

    def observe_dump(state, **kwargs):
        encoded.append(state.revision)
        return dump(state, **kwargs)

    monkeypatch.setattr(os, "replace", observe_replace)
    monkeypatch.setattr(MemoryState, "model_dump", observe_dump)
    manifest = run_experiment(config, out)
    assert encoded == children
    assert [name for name, _ in published] == list(prefix_lengths) * len(children)
    for name, lengths in prefix_lengths.items():
        path = out / f"{name}.jsonl"
        lines = [canonical(row) + b"\n" for row in read_jsonl(path)]
        assert len(lines) == lengths[-1]
        assert manifest["artifact_hashes"][path.name] == file_hash(path)
        assert [data for key, data in published if key == name] == [
            b"".join(lines[:count]) for count in lengths
        ]
    assert [row["commit"] for row in read_jsonl(out / "costs.jsonl")] == [parent, *children]
    assert [row["commit"] for row in read_jsonl(out / "validations.jsonl")] == [second]


@pytest.mark.parametrize("failure, raised", [
    (KeyboardInterrupt, KeyboardInterrupt),
    (OSError, IncompleteError),
])
def test_failed_checkpoint_preserves_last_replaced_files(repo, monkeypatch, failure, raised):
    parent = repo.commit({"module.py": "def f(): return 1\n"})
    first, second = repo.commit({}), repo.commit({})
    config = repo.config(parent, [first, second], policy="all_validate")
    out = config.parent / "out"
    replace = os.replace

    def fail_second_validation_write(src, dst):
        if dst == out / "validations.jsonl" and dst.exists():
            raise failure("stopped during checkpoint")
        replace(src, dst)

    monkeypatch.setattr(os, "replace", fail_second_validation_write)
    with pytest.raises(raised, match="stopped during checkpoint"):
        run_experiment(config, out)
    manifest = read_json(out / "manifest.json")
    assert manifest["status"] == "failed"
    assert manifest["failure"] == f"{failure.__name__}: stopped during checkpoint"
    assert "artifact_hashes" not in manifest
    assert not list(out.rglob(".pending-*"))
    assert [r["revision"] for r in read_jsonl(out / "states.jsonl")] == [first, second]
    assert [r["commit"] for r in read_jsonl(out / "selections.jsonl")] == [first, second]
    assert [r["commit"] for r in read_jsonl(out / "validations.jsonl")] == [first]
    assert [r["commit"] for r in read_jsonl(out / "costs.jsonl")] == [parent, first]
    assert [r["commit"] for r in read_jsonl(out / "transitions.jsonl")] == [first]
