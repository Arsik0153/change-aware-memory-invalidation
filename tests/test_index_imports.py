from dataclasses import replace

import pytest

from cami import index
from cami.models import Node, RepoLocation
from cami.repository import read_snapshot


def snapshot(repo, files):
    revision = repo.commit(files)
    return read_snapshot(RepoLocation(repo_id="fixture", path=str(repo.root)), revision)


@pytest.mark.parametrize("build_graph", [True, False])
def test_from_imports_preserve_exact_names_and_alias_order(repo, build_graph):
    source = snapshot(repo, {
        "pkg/api.py": (
            "def a(): pass\ndef b(): pass\n"
            "class C:\n    def a(self): pass\n    def method(self): pass\n"
            "def duplicate(): pass\ndef duplicate(): pass\n"
            "if flag:\n    def conditional(): pass\n"
            "def rebound(): pass\nrebound = 0\n"
        ),
        "pkg/use.py": (
            "from .api import a as run, b as run, missing as run\n"
            "from .api import method, duplicate, conditional, rebound\n"
            "def caller(): return run()\n"
            "def unresolved(): return method(), duplicate(), conditional(), rebound()\n"
        ),
    })
    result = index.build_index(source, index.IndexConfig(build_graph=build_graph))
    assert result.global_unresolved
    assert result.unresolved == {
        Node(path="pkg/api.py", qualname="rebound"),
        Node(path="pkg/use.py"),
        Node(path="pkg/use.py", qualname="unresolved"),
    }
    edges = [(e.source.qualname, e.relation, e.target.qualname) for e in result.edges]
    assert edges == ([(None, "imports", "a"), (None, "imports", "b"), ("caller", "calls", "b")]
                     if build_graph else [])


def test_from_imports_count_only_eligible_definitions_in_cached_module(repo):
    source = snapshot(repo, {
        "api.py": "def a(): pass\ndef b(): pass\n",
        "use.py": "from api import a, b\n",
    })
    cache = {}
    index.build_index(source, cache=cache)
    key = next(key for key, module in cache.items() if module.path == "api.py")
    api = cache[key]
    a, b = api.definitions
    cache[key] = replace(api, definitions=(a, a, a, b, replace(b, ambiguous=True)))
    result = index.build_index(source, cache=cache)
    assert [edge.target for edge in result.edges] == [b.node]
    assert result.unresolved == {Node(path="use.py")}


def test_import_targets_built_once_per_unique_requested_module_per_build(repo, monkeypatch):
    source = snapshot(repo, {
        "api.py": "def a(): pass\ndef b(): pass\n",
        "unused.py": "def f(): pass\n",
        "plain.py": "def f(): pass\n",
        "star.py": "def f(): pass\n",
        "collision.py": "def f(): pass\n",
        "collision/__init__.py": "def f(): pass\n",
        "one.py": "from api import a, b\nfrom collision import f\n",
        "two.py": "import plain\nfrom star import *\nfrom api import b\n",
    })
    seen = []
    original = index._import_targets

    def observe(module):
        seen.append(module.path)
        return original(module)

    monkeypatch.setattr(index, "_import_targets", observe)
    cache = {}
    first = index.build_index(source, cache=cache)
    assert seen == ["api.py"]
    assert first.unresolved == {Node(path="one.py"), Node(path="two.py")}
    assert len(first.edges) == 3
    changed = snapshot(repo, {"api.py": "def a(): pass\n"})
    second = index.build_index(changed, cache=cache)
    assert seen == ["api.py", "api.py"]
    assert [edge.target for edge in second.edges] == [Node(path="api.py", qualname="a")]
