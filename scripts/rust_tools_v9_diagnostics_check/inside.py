"""Container entrypoint. Exactly two synthetic shell calls in independent sessions."""

import http.server
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from urllib.parse import urlencode

OPT = Path("/opt")
WORK = Path("/tmp/work")
MODEL = {"providerID": "openai", "id": "gpt-6.1-sol", "variant": "high"}
COMMAND = "python -m pytest -q -p no:cacheprovider failure.py"
CASES = [COMMAND, COMMAND + " -k total"]
PLUGIN = "cami.diagnostic_frames"


def environment(port):
    env = dict(PATH="/usr/local/bin:/usr/bin:/bin", LANG="C.UTF-8", SHELL="/bin/bash",
               PYTHONPATH="/opt/python", PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
               HOME="/tmp/home", OPENCODE_TEST_HOME="/tmp/home", OPENCODE_DB="/tmp/private/session.db",
               OPENCODE_CONFIG_PROJECT_DISABLE="1", OPENCODE_DISABLE_MODELS_FETCH="1",
               OPENCODE_DISABLE_CLAUDE_CODE="1", OPENCODE_DISABLE_AUTOUPDATE="1")
    for key in ("CONFIG", "DATA", "CACHE", "STATE"):
        env[f"XDG_{key}_HOME"] = "/tmp/" + key.lower()
    for key, path in env.items():
        if key.endswith("HOME"):
            Path(path).mkdir(exist_ok=True)
    config = json.loads((OPT / "fast.json").read_text().replace("/ABS/TARGET_REPO", str(WORK))
                        .replace("/ABS/CAMI/rust/code-tools/target/release", str(OPT)))
    config["plugins"].append({"package": "/opt/v9", "options": {"root": str(WORK)}})
    config["permissions"] = [{"action": "shell", "resource": "*", "effect": "allow"}]
    config["providers"] = {"openai": {
        "settings": {"baseURL": f"http://127.0.0.1:{port}/v1", "apiKey": "offline-dummy",
                     "transport": "http", "encoding": "none"},
        "models": {MODEL["id"]: {
            "modelID": MODEL["id"], "package": "@opencode/ai/providers/openai/responses",
            "variants": [{"id": "high", "settings": {"reasoningEffort": "high"}}],
            "capabilities": {"tools": True, "input": ["text"], "output": ["text"],
                             "reasoning": {"supported": True, "effort": ["high"]}},
        }},
    }}
    path = Path("/tmp/config/opencode/opencode.json")
    path.parent.mkdir()
    path.write_text(json.dumps(config))
    env.update(OPENCODE_CONFIG=str(path), OPENCODE_CONFIG_DIR=str(path.parent))
    return env


def handler(support):
    class Stub(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            index, followup = divmod(len(support.requests), 2)
            if self.path != "/v1/responses" or index >= len(CASES):
                self.send_error(400)
                return
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            support.requests.append(body)
            if followup:
                item = {"type": "message", "id": f"msg_done_{index}", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": "AUTHORED_DONE", "annotations": []}]}
            else:
                item = {"type": "function_call", "id": f"fc_v9_{index}", "call_id": f"call_v9_{index}",
                        "name": "shell", "arguments": json.dumps({"command": CASES[index]}), "status": "completed"}
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for event in support.events_for(item, function=not followup):
                self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())

    return Stub


def wait_for(read, ready, label):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        value = read()
        if ready(value):
            return value
        time.sleep(0.1)
    raise TimeoutError(label)


def activate(server):
    query = "?" + urlencode({"location[directory]": str(WORK)})
    plugins = wait_for(lambda: server.request("GET", "/api/plugin" + query)["data"],
                       lambda rows: any(p.get("id") == PLUGIN for p in rows), "V9 registration")
    ids = {p["id"] for p in plugins}
    assert len(ids) == len(plugins) and "opencode.tool.shell" in ids
    assert ids.isdisjoint({"opencode.tool.read", "opencode.tool.grep", "opencode.tool.glob"})
    for plugin in plugins:
        assert plugin["state"]["status"] == "active", plugin["id"]
        source = plugin["source"]
        if plugin["id"] == PLUGIN:
            assert source["type"] == "local" and source["path"] == "/opt/v9"
        else:
            assert source["type"] == "builtin", plugin["id"]
    wait_for(lambda: server.request("GET", "/api/mcp" + query)["data"],
             lambda rows: len(rows) == 1 and rows[0]["status"]["status"] == "connected", "fast MCP")


def history(server, sid):
    return server.request("GET", f"/api/session/{sid}/message?order=asc&limit=100")["data"]


def run_case(server, index, wire):
    session = server.request("POST", "/api/session", {
        "location": {"directory": str(WORK)}, "title": f"V9 synthetic {index}",
        "agent": "rust_tools", "model": MODEL,
    })["data"]
    sid = session["id"]
    path = f"/api/session/{sid}"
    server.request("POST", path + "/prompt", {"text": "Offline synthetic shell control."})
    final = wait_for(lambda: server.request("GET", path)["data"],
                     lambda s: s["time"].get("idle") and s.get("outcome"), "session completion")
    assert final["outcome"] == "succeeded", (final["outcome"], len(wire))
    assert len(wire) == 2 * (index + 1), len(wire)
    return sid, history(server, sid)


def verify(index, messages, requests, source):
    for body in requests:
        assert body["model"] == MODEL["id"]
        names = {t["name"] for t in body["tools"] if t["type"] == "function"}
        assert "shell" in names and not names.intersection({"read", "grep", "glob"})
        assert {n for n in names if n.startswith("cami_code_")} == {"cami_code_code_get"}
    (message, part), = [(m, p) for m in messages if m["type"] == "assistant"
                        for p in m["content"] if p["type"] == "tool"]
    assert message["model"] == MODEL and message["agent"] == "rust_tools" and message["finish"] == "tool-calls"
    call_id = f"call_v9_{index}"
    assert part["name"] == "shell" and part["id"] == call_id and part["executed"] is False
    assert part["native"]["itemId"] == f"fc_v9_{index}"
    assert part["time"]["ran"] <= part["time"]["completed"]
    state = part["state"]
    assert state["status"] == "completed" and state["input"] == {"command": CASES[index]}
    assert state["metadata"] == {"status": "completed", "truncated": False, "exit": 1}
    output, status = state["content"]
    assert output["type"] == "text" and status == {"type": "text", "text": "Exited with code 1"}
    raw = output["text"]
    assert raw.startswith("FFFF ") and re.search(r"\n4 failed in [0-9.]+s\n\Z", raw)
    # Derive the only allowed substitution from the fixture, independently of frames.js.
    listing = "".join("    " + line for line in source[source.index("@pytest"):source.index("    assert")].splitlines(True))
    assert raw.count(listing) == 4 and "[[same as lines " not in raw
    for value, actual, expected_total in [(1, 9, 8), (2, 13, 11), (3, 17, 14), (4, 21, 17)]:
        assert f"FAILED failure.py::test_total[{value}] - assert {actual} == {expected_total}\n" in raw
    first = raw.index(listing)
    start = raw[:first].count("\n") + 1
    last = start + listing.count("\n") - 1
    marker = f"[[same as lines {start}-{last} of this output]]\n"
    end = first + len(listing)
    expected = raw[:end] + raw[end:].replace(listing, marker) if index == 0 else raw
    inputs = requests[1]["input"]
    call, = [v for v in inputs if v.get("type") == "function_call"]
    result, = [v for v in inputs if v.get("type") == "function_call_output"]
    assert call["name"] == "shell" and call["call_id"] == result["call_id"] == call_id
    assert call["id"] == part["native"]["itemId"]
    assert json.loads(call["arguments"]) == state["input"]
    text, exit_text = result["output"]
    assert exit_text == {"type": "input_text", "text": status["text"]}
    assert text == {"type": "input_text", "text": expected}, (index, "unchanged" if text["text"] == raw else "unexpected edit")
    assert text["text"].replace(marker, listing).encode() == raw.encode()


def main():
    if not __debug__ or os.getuid() != 65534 or os.listdir("/sys/class/net") != ["lo"] or not Path("/.dockerenv").exists():
        raise SystemExit("Use check.py with the isolated Docker environment")
    signal.alarm(120)
    os.environ.clear()
    sys.path.insert(0, str(OPT))
    import prove_composition as support
    from container_common import BINARY, EXPECTED_BINARY_SHA, PrivateServer, sha

    assert sha(BINARY) == EXPECTED_BINARY_SHA
    WORK.mkdir()
    private = Path("/tmp/private")
    private.mkdir()
    shutil.copyfile(OPT / "failure.py", WORK / "failure.py")
    with http.server.HTTPServer(("127.0.0.1", 0), handler(support)) as stub:
        env = environment(stub.server_port)
        subprocess.run(["git", "init", "-q"], env=env, cwd=WORK, check=True)
        subprocess.run(["python", "-Bc", "import pytest; assert pytest.__version__ == '8.4.2'"], env=env, check=True)
        threading.Thread(target=stub.serve_forever, daemon=True).start()
        try:
            server = PrivateServer(env, WORK, private)
            try:
                server.wait_ready(20)
                activate(server)
                cases = [run_case(server, i, support.requests) for i in range(len(CASES))]
            finally:
                server.stop()
        finally:
            stub.shutdown()
    # Read the persisted projection via the stock API in a new process.
    server = PrivateServer(env, WORK, private)
    try:
        server.wait_ready(20)
        for index, (sid, before) in enumerate(cases):
            saved = history(server, sid)
            assert saved == before, "history changed across restart"
            verify(index, saved, support.requests[2 * index:2 * index + 2], (OPT / "failure.py").read_text())
    finally:
        server.stop()
    print("PASS: native shell, fast MCP, 3 exact references, filtered control unchanged, raw history after restart")


if __name__ == "__main__":
    main()
