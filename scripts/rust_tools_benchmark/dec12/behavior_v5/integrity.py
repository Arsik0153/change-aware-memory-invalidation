"""Common strict receipt decoding and independent phase checks."""

import hashlib
import json
import math
import os
from pathlib import Path

PHASES = ("freeze", "preflight", "launch")
INVALID = (
    AssertionError,
    OSError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    IndexError,
    OverflowError,
    RecursionError,
)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(path):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), "expected ordinary file")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def number(value):
    return type(value) in (float, int) and math.isfinite(value) and value >= 0


def decode(raw):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "duplicate receipt field")
        return result

    def finite(value):
        result = float(value)
        require(math.isfinite(result), "nonfinite receipt value")
        return result

    return json.loads(raw, object_pairs_hook=unique, parse_float=finite, parse_constant=finite)


def load(path):
    return decode(Path(path).read_text(encoding="utf-8"))


def same(left, right):
    # JSON booleans must never stand in for integer counters or exit codes.
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def evidence(directory):
    """Cover all public-to-controller bytes, never a checkout or private state."""
    files = {}

    def visit(folder):
        require(not folder.is_symlink(), "linked evidence directory")
        for path in folder.iterdir():
            rel = path.relative_to(directory)
            if rel.parts == ("phase.json",):
                continue
            if len(rel.parts) == 2 and directory.name != "freeze" and path.name in ("workspace", "private-state"):
                if path.name == "private-state":
                    files[str(rel)] = "unremoved private state"
                continue
            require(not path.is_symlink(), "linked evidence")
            if path.is_dir():
                visit(path)
            else:
                files[str(rel)] = sha(path)

    visit(directory)
    return files


def check_phases(root, protocol_digest, controller_digest, expected, names=PHASES):
    phases = {}
    previous = {}
    for name in names:
        folder = root / name
        path = folder / "phase.json"
        row = phases[name] = dict(
            started=folder.exists(),
            seconds=None,
            verified=False,
            stopped=os.path.lexists(folder / "STOPPED.json"),
            expected_sha256=expected.get(name),
            issues=[],
        )
        try:
            row["sha256"] = sha(path)
            receipt = load(path)
            seconds = receipt.get("seconds")
            row["seconds"] = seconds if number(seconds) else None
            checks = {
                "external phase hash": row["sha256"] == expected.get(name),
                "phase": receipt.get("phase") == name,
                "protocol": receipt.get("protocol_sha256") == protocol_digest,
                "controller": receipt.get("controller_sha256") == controller_digest,
                "prerequisites": receipt.get("prior_phase_sha256") == previous
                and all(phases[p]["verified"] for p in previous),
                "outcome": receipt.get("passed") is True and not row["stopped"],
                "clock": row["seconds"] is not None,
                "evidence": receipt.get("evidence") == evidence(folder),
            }
            row["issues"] = [field for field, ok in checks.items() if not ok]
            row["verified"] = not row["issues"]
        except INVALID as exc:
            row["issues"].append("missing or unreadable evidence: " + type(exc).__name__)
        previous[name] = expected.get(name)
    return phases
