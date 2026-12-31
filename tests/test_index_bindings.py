import ast
from collections import Counter

import cami.index as index
from cami.models import Node
from cami.repository import Blob


def parse(source):
    return index.parse_module(Blob("module.py", "oid", "100644", source.encode(), None), "module")


def test_elif_arms_are_not_rescanned_for_each_ancestor(monkeypatch):
    original = index.bound_names
    visits = Counter()

    def counted(nodes):
        nodes = tuple(nodes)
        visits.update(node for node in nodes if isinstance(node, ast.If))
        return original(nodes)

    monkeypatch.setattr(index, "bound_names", counted)
    arms = 40
    module = parse("def choose(x):\n    if x == 0: return 0\n" + "".join(
        f"    elif x == {i}: return {i}\n" for i in range(1, arms)
    ))
    assert len(module.definitions) == 1
    # One pass for function locals and one for qualified assignments.
    assert len(visits) == arms
    assert max(visits.values()) <= 2


def test_control_flow_keeps_bindings_in_the_enclosing_scope():
    module = parse("""
for item in items:
    try:
        with item as resource:
            results = [(last := x) for x in resource]
    except Error as err:
        match err:
            case {"items": [first, *rest], **other} if (ok := first):
                def recover(): return (local := first)
    finally:
        del cache[key]
else:
    if (done := check()):
        pass
""")
    recover, = module.definitions
    assert recover.ambiguous
    assert recover.local_bindings == {"local"}
    assert set(module.unresolved) == {Node(path="module.py", qualname=name) for name in (
        "item", "resource", "results", "last", "err", "first", "rest", "other", "ok",
        "recover.<locals>.local", "cache", "key", "done",
    )}


def test_conditional_class_and_function_bodies_start_fresh_scans():
    module = parse("""
if (enabled := flag):
    class Service:
        global shared
        if (ready := enabled):
            @decorator(tag := "run")
            async def run(self, value=(default := 0)):
                if (seen := value):
                    def inner():
                        nonlocal seen
                        return (copy := seen)
""")
    run, inner = module.definitions
    assert run.ambiguous and inner.ambiguous
    assert run.local_bindings == {"self", "value", "seen", "inner"}
    assert inner.local_bindings == {"copy"}
    assert set(module.unresolved) == {Node(path="module.py", qualname=name) for name in (
        "enabled", "shared", "Service.ready", "Service.tag", "Service.default", "Service.run",
        "Service.run.<locals>.seen", "Service.run.<locals>.inner",
        "Service.run.<locals>.inner.<locals>.copy",
    )}
