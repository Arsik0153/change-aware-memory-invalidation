"""Authored chronological feature sequence; gold/checks never mounted into the agent."""

from pathlib import Path
import hashlib
import json

ROOT = Path(__file__).resolve().parents[3]
DEST = ROOT / "runs/selective-isolated/warm-fixture"
BASE = """from urllib.parse import parse_qsl, urlencode


def coerce_switch(value):
    if isinstance(value, bool):
        return value
    if value == "true":
        return True
    if value == "false":
        return False
    raise ValueError("invalid switch")


def parse_query(text):
    return dict(parse_qsl(text, keep_blank_values=True))


def first_value(query, name, default=None):
    return query.get(name, default)


def encode_query(query):
    return urlencode(query)
"""
SWITCH = """def coerce_switch(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        value = value.strip().casefold()
        if value == "true":
            return True
        if value == "false":
            return False
    raise ValueError("invalid switch")"""
PARSE = """def parse_query(text):
    result = {}
    for key, value in parse_qsl(text, keep_blank_values=True):
        result.setdefault(key, []).append(value)
    return result"""
FIRST = """def first_value(query, name, default=None):
    values = query.get(name)
    return values[0] if values else default"""
ENCODE = """def encode_query(query, *, sort_keys=False):
    items = sorted(query.items()) if sort_keys else query.items()
    return urlencode([(key, value) for key, values in items for value in values])"""
CHECKS = [
    """import pytest
from querykit import coerce_switch

@pytest.mark.parametrize("value,expected", [(True,True),(False,False),(" TRUE ",True),("fAlSe",False),("\\ttrue\\n",True)])
def test_switch(value, expected):
    assert coerce_switch(value) is expected

@pytest.mark.parametrize("value", [None,0,1,[],{},"yes","",b"true"])
def test_invalid_switch(value):
    with pytest.raises(ValueError):
        coerce_switch(value)
""",
    """from querykit import parse_query, first_value

def test_duplicates_decoding_and_empty():
    assert parse_query("x=1&x=2&blank=&plus=a+b&escaped=%2B&bare") == {"x":["1","2"],"blank":[""],"plus":["a b"],"escaped":["+"],"bare":[""]}
    assert parse_query("") == {}
    assert parse_query("=zero&=one") == {"":["zero","one"]}

def test_first_value():
    q = parse_query("x=1&x=2&blank=")
    assert first_value(q,"x") == "1"
    assert first_value(q,"blank","fallback") == ""
    assert first_value(q,"missing","fallback") == "fallback"
    assert first_value({"x":[]},"x","fallback") == "fallback"
""",
    """from querykit import parse_query, encode_query

def test_encode_and_order():
    q = {"z":["a b","+"],"a":[""],"unused":[]}
    assert encode_query(q) == "z=a+b&z=%2B&a="
    assert encode_query(q,sort_keys=True) == "a=&z=a+b&z=%2B"
    assert encode_query({}) == ""
    assert parse_query(encode_query({"ки":["ю",""]})) == {"ки":["ю",""]}

def test_sorted_keyword_only():
    import pytest
    with pytest.raises(TypeError):
        encode_query({"x":["a"]},True)
""",
]
TASKS = [
    """Update coerce_switch in src/querykit.py. Accept bool unchanged and strings true/false after stripping whitespace and ignoring case. Other values, including integers and bytes, must raise ValueError. Keep the other functions compatible. Add suitable visible tests and run python3 -B -m pytest -q -p no:cacheprovider. Keep implementation in src/querykit.py; finish concisely.""",
    """Extend src/querykit.py for multi-valued query strings. parse_query(text) must return dict[str,list[str]], preserving repeated-value order, blank values, plus decoding and percent decoding. first_value(query,name,default=None) must return the first value, or default for missing/empty lists; an actual empty string is a value. Preserve the earlier coerce_switch behavior. Add suitable tests and run python3 -B -m pytest -q -p no:cacheprovider. Keep implementation in src/querykit.py; finish concisely.""",
    """Extend encode_query in src/querykit.py to encode mappings of string keys to lists of strings. Emit one pair per list item, preserve value order and blank values, skip empty lists, and percent-encode using urllib query conventions. Add keyword-only sort_keys=False: default preserves key insertion order; True sorts keys. Preserve all earlier behavior. Add tests and run python3 -B -m pytest -q -p no:cacheprovider. Keep implementation in src/querykit.py; finish concisely.""",
]


def main():
    DEST.mkdir(exist_ok=False)
    (DEST / "base/src").mkdir(parents=True)
    (DEST / "base/tests").mkdir()
    (DEST / "base/src/querykit.py").write_text(BASE)
    (DEST / "base/pytest.ini").write_text("[pytest]\npythonpath = src\n")
    (DEST / "base/tests/test_basic.py").write_text(
        'from querykit import coerce_switch\n\ndef test_basic_switch():\n    assert coerce_switch(True) is True\n    assert coerce_switch("false") is False\n'
    )
    variants = [BASE]
    one = (
        BASE[: BASE.index("def coerce_switch")]
        + SWITCH
        + "\n\n\n"
        + BASE[BASE.index("def parse_query") :]
    )
    variants.append(one)
    two = (
        one[: one.index("def parse_query")]
        + PARSE
        + "\n\n\n"
        + FIRST
        + "\n\n\n"
        + one[one.index("def encode_query") :]
    )
    variants.append(two)
    variants.append(two[: two.index("def encode_query")] + ENCODE + "\n")
    for stage in range(1, 4):
        folder = DEST / str(stage)
        folder.mkdir()
        (folder / "gold.py").write_text(variants[stage])
        (folder / "previous.py").write_text(variants[stage - 1])
        (folder / "test_contract.py").write_text("\n\n".join(CHECKS[:stage]))
    hashes = {
        str(p.relative_to(DEST)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in DEST.rglob("*")
        if p.is_file()
    }
    (DEST / "manifest.json").write_text(
        json.dumps(
            {
                "schema": "cami-authored-warm-sequence/1",
                "turns": TASKS,
                "hashes": hashes,
                "scope": "One authored dependent sequence, three turns. Not independent task generalization.",
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
