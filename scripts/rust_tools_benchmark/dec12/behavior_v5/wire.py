"""Private -I -S entry point. Keep the existing counter and pre-delivery gate."""

import importlib.util
import json
from pathlib import Path


def checked(measure, raw):
    body = json.loads(raw)
    result = measure(raw)
    match = body.get("model") == "gpt-6.1-sol" and (body.get("reasoning") or {}).get("effort") == "high"
    result["model_and_effort_match"] = match
    if not match or result.get("tool_inventory_matches_expected") is not True:
        result["capture_failed"] = True
    return result


if __name__ == "__main__":
    spec = importlib.util.spec_from_file_location("counter", Path(__file__).with_name("base_counter.py"))
    counter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(counter)
    measure = counter.measure
    counter.measure = lambda raw: checked(measure, raw)
    counter.main()
