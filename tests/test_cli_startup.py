import subprocess
import sys
from typing import get_args

import pytest

from cami.cli import main
from cami.product.memory.cli import _MEMORY_KINDS
from cami.product.memory.models import MemoryKind


@pytest.mark.parametrize(
    ("args", "exit_code"),
    [
        (["--help"], 0),
        (["task", "--help"], 0),
        (["memory", "remember", "--help"], 0),
        (["watch", "--help"], 0),
        (["find", "--help"], 0),
        (["memory", "remember", "unknown"], 2),
    ],
)
def test_argument_parsing_without_models(args, exit_code):
    # A fresh interpreter avoids reusing modules already imported during pytest collection.
    script = """
import sys
sys.modules["pydantic"] = None
sys.modules["cami.product.memory.models"] = None
from cami.cli import main
raise SystemExit(main())
"""
    result = subprocess.run(
        [sys.executable, "-c", script, *args], capture_output=True, text=True, timeout=15
    )
    assert result.returncode == exit_code, result.stderr
    if exit_code == 0:
        assert result.stdout.startswith("usage: cami")
    else:
        assert "invalid choice: 'unknown'" in result.stderr


def test_remember_choices_match_memory_kind():
    assert _MEMORY_KINDS == get_args(MemoryKind)


def test_invalid_context_is_an_input_error(repo, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    context = tmp_path / "context.json"
    context.write_text("{}")
    args = [
        "memory",
        "remember",
        "symbol_exists",
        "example",
        "--repo",
        str(repo.root),
        "--from-context",
        str(context),
        "--request-id",
        "invalid-context",
    ]
    assert main(args) == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err.startswith("input error:")
    assert "AgentContext" in output.err
