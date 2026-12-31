from dataclasses import replace

import pytest

from cami.artifacts import load_jsonl
from cami.index import build_index
from cami.models import Claim, Exists, Provenance, Subject
from cami.repository import Blob, Snapshot
from cami.validation import ValidationBatch, ValidationContext, validate_claim
from test_index import snapshot


def test_structural_outcomes(repo):
    parent = repo.commit({"module.py": "def f(x): return x\n"})
    states = [
        ("def f(x, y=1): return x\n", "supported", "predicate_matches"),
        ("def renamed(x): return x\n", "contradicted", "subject_absent"),
        ("def f(\n", "insufficient_evidence", "parse_error"),
        ("def f(): pass\ndef f(): pass\n", "insufficient_evidence", "ambiguous_subject"),
        ("f = factory()\n", "insufficient_evidence", "ambiguous_subject"),
    ]
    for source, expected, reason in states:
        child = repo.commit({"module.py": source})
        path = repo.config(parent, [child])
        claim = load_jsonl(path.parent / "claims.jsonl", Claim)[0]
        provenance = load_jsonl(path.parent / "provenance.jsonl", Provenance)[0]
        snap = snapshot(repo, child)
        result = validate_claim(claim, ValidationContext(snap, build_index(snap), provenance, path.parent, path.parent))
        assert (result.verdict, result.reason) == (expected, reason)


def existence_claim(path, name):
    return Claim(claim_id=name, repo_id="repo", origin_commit="parent", text=f"{name} exists",
                 subject=Subject(path=path, qualname=name, node_kind="function"),
                 kind="symbol_exists", predicate=Exists(type="symbol_exists", expected=True),
                 scope="symbol")


def test_batch_preserves_duplicate_definitions_and_limitation_order(tmp_path):
    source = Blob("pkg/module.py", "a", "100644", b"def f(): pass\n", None)
    claim = existence_claim(source.path, "f")
    prov = Provenance(claim_id="f", scenario_id="intact")
    ancestor = Blob("pkg", "b", "160000", None, "submodule_unsupported")
    exact = replace(source, content=None, limitation="file_too_large")
    sibling = replace(ancestor, path="pk")
    for blobs, expected in [
        ((sibling, source, source), "ambiguous_subject"),
        ((ancestor, exact), "submodule_unsupported"),
        ((exact, ancestor), "file_too_large"),
    ]:
        snap = Snapshot("repo", "child", blobs)
        index = build_index(snap)
        context = ValidationContext(snap, index, prov, tmp_path, tmp_path)
        batch = ValidationBatch(snap, index)
        direct = validate_claim(claim, context)
        shared = validate_claim(claim, replace(context, batch=batch))
        assert (shared.verdict, shared.reason) == ("insufficient_evidence", expected)
        timing = {"duration_seconds", "cpu_seconds"}
        assert shared.model_dump(exclude=timing) == direct.model_dump(exclude=timing)


def test_batch_rejects_another_snapshot_or_index_even_at_same_revision(tmp_path):
    snap = Snapshot("repo", "child", ())
    index = build_index(snap)
    context = ValidationContext(snap, index, Provenance(claim_id="f", scenario_id="intact"),
                                tmp_path, tmp_path, batch=ValidationBatch(snap, index))
    with pytest.raises(ValueError, match="validation batch"):
        replace(context, snapshot=replace(snap))
    with pytest.raises(ValueError, match="validation batch"):
        replace(context, index=replace(index))


def test_batch_reads_definitions_once_for_distinct_claims(tmp_path):
    scans = []

    class CountedDefinitions(tuple):
        def __iter__(self):
            scans.append(1)
            return super().__iter__()

    source = Blob("module.py", "a", "100644", b"def f(): pass\ndef g(): pass\n", None)
    snap = Snapshot("repo", "child", (source,))
    index = build_index(snap)
    module = index.modules[0]
    counted = replace(module, definitions=CountedDefinitions(module.definitions))
    index = replace(index, modules=(counted,))
    batch = ValidationBatch(snap, index)
    assert not scans
    for name, verdict in [("f", "supported"), ("g", "supported"), ("missing", "contradicted")]:
        claim = existence_claim(source.path, name)
        prov = Provenance(claim_id=name, scenario_id="intact")
        context = ValidationContext(snap, index, prov, tmp_path, tmp_path, batch=batch)
        assert validate_claim(claim, context).verdict == verdict
    assert len(scans) == 1
