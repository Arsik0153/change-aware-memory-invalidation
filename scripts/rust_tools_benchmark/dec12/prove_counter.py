"""Small privacy/import-isolation proof for the frozen aggregate counter, no providers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.runtime = args.runtime.resolve()
    raw = json.dumps({"instructions": "PRIVATE_REASONING_SENTINEL", "input": [
        {"type": "function_call", "name": "read", "call_id": "opaque", "arguments": '{"path":"secret.py"}'},
        {"type": "function_call_output", "call_id": "opaque", "output": "PRIVATE_SOURCE_SENTINEL"}],
        "tools": [{"type": "function", "name": "read", "parameters": {"type": "object"}}]})
    with tempfile.TemporaryDirectory(prefix="dec12-import-shadow-") as temporary:
        directory = Path(temporary)
        for name in ("tiktoken.py", "sitecustomize.py", "json.py"):
            (directory / name).write_text("raise RuntimeError('WORKSPACE_IMPORT_EXECUTED')\n")
        environment = dict(os.environ, PYTHONPATH=str(directory), PYTHONHOME=str(directory))
        process = subprocess.run([sys.executable, "-B", "-I", "-S", str(args.runtime / "wire_counter.py")],
            cwd=directory, env=environment, input=json.dumps(raw) + "\n" + json.dumps(raw) + "\n" + json.dumps("INVALID PRIVATE_FAILURE_SENTINEL") + "\n",
            capture_output=True, text=True, timeout=15)
    assert process.returncode == 0 and not process.stderr
    assert all(sentinel not in process.stdout for sentinel in ("PRIVATE_REASONING_SENTINEL", "PRIVATE_SOURCE_SENTINEL", "PRIVATE_FAILURE_SENTINEL", "WORKSPACE_IMPORT_EXECUTED"))
    ready, first, second, malformed = map(json.loads, process.stdout.splitlines())
    assert ready["ready"] and first["raw_body_sha256"] == hashlib.sha256(raw.encode()).hexdigest()
    assert first["first_seen_transmitted_function_calls"] == 1 and second["first_seen_transmitted_function_calls"] == 0
    assert malformed["capture_failed"] is True and malformed["content_exported"] is False
    assert first["tool_names"] == ["read"] and first["provider_billed_tokens"] is None
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"passed": True, "real_model_calls": 0, "real_credentials_read": False,
        "workspace_shadow_imports_ignored": True, "request_and_reasoning_text_not_emitted": True,
        "duplicate_function_call_retransmission_not_counted_as_new": True,
        "malformed_request_error_content_not_emitted": True, "known_input_sha256_verified": True,
        "counter_sha256": hashlib.sha256((args.runtime / "wire_counter.py").read_bytes()).hexdigest()}, indent=2) + "\n")
    print(args.out)


if __name__ == "__main__":
    main()
