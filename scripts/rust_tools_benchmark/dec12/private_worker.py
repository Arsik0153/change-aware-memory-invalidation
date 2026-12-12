"""Use the pinned existing worker, omitting private reasoning from exported evidence."""
import importlib.util
from pathlib import Path
import time


def omit_reasoning(value):
    if isinstance(value, dict):
        if value.get("type") in ("reasoning", "thinking", "redacted_thinking", "reasoning_text"):
            return {"type": value["type"], "content_omitted": True}
        return {key: omit_reasoning(item) for key, item in value.items()}
    if isinstance(value, list):
        return [omit_reasoning(item) for item in value]
    return value


def main():
    loader = importlib.util.spec_from_file_location("base_worker", Path("/opt/dec12-worker/base_worker.py"))
    base = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(base)
    original = base.existing.public
    base.existing.public = lambda value: original(omit_reasoning(value))
    original_wait = base.wait_plugins
    def wait_plugins(*args, **kwargs):
        result = original_wait(*args, **kwargs)
        grace = 1 if args[1] == "rust" else 0
        if grace:
            time.sleep(grace)
        result["serialization_registration_grace_seconds"] = grace
        return result
    base.wait_plugins = wait_plugins
    raise SystemExit(0 if base.main() else 1)


if __name__ == "__main__":
    main()
