"""Staged with the unmodified counter. No request text leaves this process."""

import hashlib
import importlib.util
import json
from pathlib import Path


def metadata(body):
    instructions = body.get("instructions")
    blocks = [item for item in body.get("input", []) if item.get("role") in ("system", "developer")]
    skill = [tool for tool in body["tools"] if tool.get("name") == "skill"]

    def pin(value):
        raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        return dict(sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))

    if not (instructions or blocks) or len(skill) != 1:
        raise ValueError("missing common instructions or skill")
    return dict(instructions=pin(instructions), blocks=pin(blocks), block_count=len(blocks), skill=pin(skill))


def checked(measure, raw, first):
    body = json.loads(raw)
    result = measure(raw)
    match = body.get("model") == "gpt-6.1-sol" and (body.get("reasoning") or {}).get("effort") == "high"
    result["model_and_effort_match"] = match
    if not match or result.get("tool_inventory_matches_expected") is not True:
        result["capture_failed"] = True
    if first:
        result["common_context"] = metadata(body)
    return result


if __name__ == "__main__":
    spec = importlib.util.spec_from_file_location("counter", Path(__file__).with_name("base_counter.py"))
    counter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(counter)
    measure = counter.measure
    first = True

    def capture(raw):
        global first
        result = checked(measure, raw, first)
        first = False
        return result

    counter.measure = capture
    counter.main()
