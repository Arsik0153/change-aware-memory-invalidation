"""Compare projection with the compiler model's literal identity-gap predicate."""
from itertools import product

from cami.ecma_models import EcmaIdentityGap, EcmaSymbolKey
from cami.product.memory.adapters import _IdentityGapIndex, ecma_view
from cami.product.memory.models import IndexRef, PathCoverage
from cami.typescript_analyzer import analyze_typescript


def test_index_matches_literal_coverage():
    def gap(name, *kinds, descendants=True, path="a.ts"):
        return EcmaIdentityGap(path=path, qualname=name, node_kinds=kinds,
                               descendants=descendants, reason="fixture")

    gaps = (
        gap("C.m.n", "function"),
        gap("C.m", "method"),
        gap("C.m!", "method"),
        gap("C.m", "arrow", "arrow", descendants=False),
        gap("C.m", "method"),
        gap("C", "method", descendants=False),
        gap('C."a', "function_expression"),
        gap("C.#private", "method"),
        gap("α..\0\U0010ffff"),
        gap("", "function", descendants=False),
        gap("other", "method", path="unknown.ts"),
        gap("", path="unknown.ts"),
    )
    names = ("", ".", "C", "C.", "C.m", "C.m!", "C.m.n", "C.m2", 'C."a.b"',
             "C.#private", "α..\0\U0010ffff", "other", "unrelated")
    kinds = ("function", "method", "arrow", "function_expression")
    for entries in (gaps, tuple(reversed(gaps)), ()):
        index = _IdentityGapIndex(entries)
        for path, name, suffix, kind in product(("a.ts", "unknown.ts", "other.ts"), names,
                                                ("", ".", ".z", "..deep.child"), kinds):
            key = EcmaSymbolKey(path=path, qualname=name + suffix, kind=kind)
            expected = any(g.covers(path, key.qualname, kind) for g in entries)
            assert index.covers(key) == expected, key


def test_projection_preserves_compiler_gaps_and_occurrences_without_rescanning(monkeypatch):
    files = {
        "a.ts": b'''class C {
          [key]() {} m() { function inner() {} } "a.b"() {} #private() {}
        }
        class D { m() {} ["m"]() {} get value() { return 1; } }
        declare function pending(): void;
        function unrelated() {}''',
        "b.ts": b'class C { m() { function inner() {} } }',
        "unknown.ts": b'const obj = { [key]() {} }; function unrelated() {}',
        "broken.ts": b'function invalid(',
    }
    analysis = analyze_typescript(files)
    expected = [
        not d.implementation or any(g.covers(d.key.path, d.key.qualname, d.key.kind)
                                    for g in analysis.identity_gaps)
        for d in analysis.definitions
    ]
    assert any(expected) and not all(expected)
    assert any(d.ambiguous for d in analysis.definitions)
    assert any(not d.implementation for d in analysis.definitions)

    calls = 0
    covers = EcmaIdentityGap.covers

    def counted(*args):
        nonlocal calls
        calls += 1
        return covers(*args)

    monkeypatch.setattr(EcmaIdentityGap, "covers", counted)
    ref = IndexRef(**{field: "0" * 64 for field in IndexRef.model_fields})
    coverage = tuple(PathCoverage(path=p, status="present") for p in files)
    view = ecma_view(analysis, ref, files, coverage)
    assert calls <= len(analysis.definitions) + len(analysis.identity_gaps)
    assert view.identity_gaps == analysis.identity_gaps
    assert view.path_errors == (("broken.ts", "parse_error"),)
    assert [f.identity_uncertain for f in view.definitions] == expected
    for fact, d in zip(view.definitions, analysis.definitions, strict=True):
        assert (fact.subject.path, fact.subject.qualname, fact.subject.node_kind) == (
            d.key.path, d.key.qualname, d.key.kind)
        assert fact.ambiguous == d.ambiguous
