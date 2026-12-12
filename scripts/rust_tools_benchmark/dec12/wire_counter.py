"""Private pipe worker. Source/requests remain in memory; stdout contains counts only."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time

TRUSTED_ROOT = Path(__file__).resolve().parent
if (TRUSTED_ROOT / "tokenizer").is_dir():
    # Production launches -I -S from /: only stdlib + this frozen dependency tree.
    sys.path.insert(0, str(TRUSTED_ROOT / "tokenizer"))
    os.environ["TIKTOKEN_CACHE_DIR"] = str(TRUSTED_ROOT / "tokenizer-cache")
import tiktoken

ENCODING = tiktoken.get_encoding("o200k_base")
MAX_BODY = 16 * 1024 * 1024
SEEN_CALLS = set()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def measure(raw):
    started = time.monotonic()
    body = json.loads(raw)
    count = lambda value: len(ENCODING.encode(canonical(value), disallowed_special=()))
    tool_items = [item for item in body.get("input", []) if item.get("type") in ("function_call", "function_call_output")]
    fields = {"tools": body.get("tools", []), "input": tool_items}
    definitions = sorted(body.get("tools", []), key=lambda item: (item.get("name", ""), canonical(item)))
    schema_digest = hashlib.sha256(canonical(definitions).encode()).hexdigest()
    expected_digest = os.environ.get("CAMI_WIRE_EXPECTED_TOOL_SCHEMA_SHA256")
    first_calls = []
    namespace = str(body.get("prompt_cache_key", ""))
    for item in tool_items:
        if item.get("type") != "function_call":
            continue
        key = (hashlib.sha256(namespace.encode()).hexdigest(), hashlib.sha256(canonical(item).encode()).hexdigest())
        if key not in SEEN_CALLS:
            SEEN_CALLS.add(key)
            first_calls.append(item)
    if len(SEEN_CALLS) > 10000:
        raise ValueError("counter identity bound")
    categories = {
        "instructions": body.get("instructions", ""),
        "tool_definitions": body.get("tools", []),
        "function_calls": [item for item in tool_items if item["type"] == "function_call"],
        "function_outputs": [item for item in tool_items if item["type"] == "function_call_output"],
        "remaining_input": [item for item in body.get("input", []) if item.get("type") not in ("function_call", "function_call_output")],
    }
    return {"schema": "cami-wire-counts/1", "encoding": "o200k_base", "tiktoken_version": tiktoken.__version__,
            "raw_body_sha256": hashlib.sha256(raw.encode()).hexdigest(), "raw_body_bytes": len(raw.encode()),
            "raw_body_tokens_proxy": len(ENCODING.encode(raw, disallowed_special=())),
            "canonical_body_sha256": hashlib.sha256(canonical(body).encode()).hexdigest(),
            "canonical_body_tokens_proxy": count(body), "repeated_tool_fields_tokens_proxy": count(fields),
            "tool_names": sorted(item.get("name", item.get("type", "unknown")) for item in definitions),
            "tool_schema_sha256": schema_digest,
            "tool_inventory_expected_sha256": expected_digest,
            "tool_inventory_matches_expected": schema_digest == expected_digest if expected_digest else None,
            "categories": {key: {"canonical_bytes": len(canonical(value).encode()), "tokens_proxy": count(value)}
                           for key, value in categories.items()},
            "serialized_function_calls": len(categories["function_calls"]),
            "serialized_function_outputs": len(categories["function_outputs"]),
            "first_seen_transmitted_function_calls": len(first_calls),
            "first_seen_transmitted_function_calls_tokens_proxy": count(first_calls),
            "generated_call_provider_tokens": None,
            "counter_seconds": time.monotonic() - started,
            "content_exported": False, "provider_billed_tokens": None,
            "delivery_attested": False}


def main():
    print(json.dumps({"ready": True, "encoding": "o200k_base", "version": tiktoken.__version__}), flush=True)
    for line in sys.stdin:
        try:
            if len(line) > MAX_BODY * 2:
                raise ValueError("request body bound")
            raw = json.loads(line)
            if not isinstance(raw, str) or len(raw.encode()) > MAX_BODY:
                raise ValueError("request body bound")
            result = measure(raw)
        except Exception:
            # Never include exception text: a malformed request may contain secrets.
            result = {"schema": "cami-wire-counts/1", "capture_failed": True, "content_exported": False}
        print(json.dumps(result, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
