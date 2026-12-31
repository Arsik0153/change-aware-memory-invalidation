from dataclasses import replace

import pytest

from cami.index import ChangeSet
from cami.models import (
    Anchor, Claim, Dependency, Exists, MemoryState, Node, PolicyConfig, Provenance, Subject,
)
from cami.policies import SelectionContext, select_claims


def node(name):
    return Node(path=f"{name}.py", qualname=name)


def edge(source, target):
    return Dependency(source=node(source), target=node(target), relation="calls", origin="static")


class CountingEdges(tuple):
    scans = 0

    def __iter__(self):
        self.scans += 1
        return super().__iter__()


def context():
    # The explicit target is a seed even when its incoming edge is absent from the graph.
    claims, provenance, previous = [], [], []
    for key, subject, target in (("syntax", "a", None), ("declared", "x", "a"), ("other", "x", "y")):
        claims.append(Claim(
            claim_id=key, repo_id="test", origin_commit="old", kind="symbol_exists",
            text="exists", scope="symbol", predicate=Exists(type="symbol_exists", expected=True),
            subject=Subject(path=node(subject).path, qualname=subject, node_kind="function"),
        ))
        anchor = Anchor(path=node(subject).path, qualname=subject, scope="symbol",
                        observed_commit="old", content_hash="0" * 64, origin="static")
        prov = Provenance(claim_id=key, scenario_id="intact", anchors=(anchor,),
                          dependencies=(edge(subject, target),) if target else ())
        provenance.append(prov)
        previous.append(MemoryState(
            claim_id=key, revision="old", state="valid", last_checked_commit="old",
            last_supported_commit="old", last_verdict="supported", basis="validated",
            current_provenance=prov, available=True,
        ))
    edges = CountingEdges((edge("a", "b"), edge("b", "c"), edge("c", "a"),
                           edge("c", "d"), edge("c", "e"), edge("d", "x")))
    changes = ChangeSet(frozenset(), frozenset({node("c")}), edges,
                        frozenset({Node(path="d.py")}), frozenset({"e.py"}), True)
    return SelectionContext("new", tuple(claims), tuple(provenance), tuple(previous), changes,
                            protocol_version="1.1")


@pytest.mark.parametrize("depth", [0, 1, 2])
@pytest.mark.parametrize("policy", ["symbol_validate", "symbol_invalidate"])
def test_forward_closure_crosses_cycle_and_depth_limit_without_sharing_visits(depth, policy):
    ctx = context()
    config = PolicyConfig(id=policy, dependency_depth=depth)
    syntax, declared, other = select_claims(ctx, config)
    assert not syntax.selected and not other.selected
    changed = ("explicit_dependency_changed",) if depth == 2 else ()
    assert declared.reasons == ("analysis_limitation", *changed, "unresolved_dependency")

    syntax, repeated, other = select_claims(replace(ctx, protocol_version="1.0"), config)
    changed = ("subject_changed", "symbol_or_dependency_changed") if depth == 2 else ()
    assert syntax.reasons == ("analysis_limitation", *changed, "unresolved_dependency")
    assert repeated == declared and not other.selected


@pytest.mark.parametrize("policy", ["file_validate", "file_invalidate"])
def test_forward_closure_preserves_file_fallback_and_each_independent_trigger(policy):
    ctx = context()
    config = PolicyConfig(id=policy)
    limited = replace(ctx.changes, unresolved=frozenset(), global_unresolved=False)
    assert [s.reasons for s in select_claims(replace(ctx, changes=limited), config)] == [
        (), ("analysis_limitation",), (),
    ]
    unresolved = replace(ctx.changes, limited_paths=frozenset(),
                         unresolved=frozenset({node("d")}), global_unresolved=False)
    assert [s.reasons for s in select_claims(replace(ctx, changes=unresolved), config)] == [
        (), ("graph_free_unresolved_fallback", "unresolved_dependency"),
        ("graph_free_unresolved_fallback",),
    ]


def test_forward_edges_scanned_once_per_call_and_only_when_needed():
    ctx = context()
    # Depth zero isolates the forward scan from the reverse scans in impacted().
    config = PolicyConfig(id="symbol_validate", dependency_depth=0)
    direct_limit = replace(ctx.changes, limited_paths=frozenset({"a.py"}))
    exact = replace(ctx, claims=ctx.claims[:1], changes=direct_limit)
    assert select_claims(exact, config)[0].reasons == ("analysis_limitation",)
    clean = replace(ctx.changes, unresolved=frozenset(), limited_paths=frozenset(),
                    global_unresolved=False)
    select_claims(replace(ctx, changes=clean), config)
    assert ctx.changes.edges.scans == 0
    select_claims(ctx, config)
    assert ctx.changes.edges.scans == 1
    select_claims(ctx, config)
    assert ctx.changes.edges.scans == 2
