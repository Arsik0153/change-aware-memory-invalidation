import json
from pathlib import Path


OPENCODE = Path(__file__).resolve().parents[1] / "integrations" / "opencode"


def test_coding_only_excludes_opencode_management_and_mcp_resources() -> None:
    working_set = json.loads((OPENCODE / "rust-tools.working-set.config.template.json").read_text())
    coding = json.loads((OPENCODE / "rust-tools.coding.config.template.json").read_text())

    exclusions = ["-opencode.tools", "-opencode.tools.mcp-resources"]
    assert set(exclusions).isdisjoint(working_set["plugins"])
    plugin = "/ABS/CAMI/integrations/opencode/working_set_plugin"
    index = working_set["plugins"].index(plugin)
    working_set["plugins"][index:index] = exclusions
    assert coding == working_set


def test_coding_keeps_direct_working_set_tools_and_native_fallbacks() -> None:
    coding = json.loads((OPENCODE / "rust-tools.coding.config.template.json").read_text())
    server = coding["mcp"]["servers"]["cami_code"]
    assert server["codemode"] is False
    command = server["command"]
    assert command[command.index("--profile") + 1] == "working-set"
    assert set(coding["plugins"]).isdisjoint(
        {"-opencode.tool.shell", "-opencode.tool.patch", "-opencode.tool.skill", "-opencode.skill"}
    )
