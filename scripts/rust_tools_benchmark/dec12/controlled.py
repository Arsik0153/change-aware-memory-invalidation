"""Credential-free actual OpenCode tool replay; synthetic provider, never inference."""
import argparse
import hashlib
import http.server
import importlib.metadata
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2] if len(HERE.parents) > 2 else Path("/")
SCENARIOS = ("parallel-read", "repeat-read", "mixed-missing", "all-missing", "search-source")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resources(folder):
    mem = {line.split(":")[0]: int(line.split()[1]) * 1024
           for line in Path("/proc/meminfo").read_text().splitlines() if line.startswith(("MemAvailable:", "SwapFree:"))}
    swap = {line.split()[0]: int(line.split()[1]) for line in Path("/proc/vmstat").read_text().splitlines() if line.startswith(("pswpin ", "pswpout "))}
    mem.update(free_disk_bytes=shutil.disk_usage(folder).free, monotonic_ns=time.monotonic_ns(),
               swap_io_bytes=sum(swap.values()) * os.sysconf("SC_PAGE_SIZE"),
               evidence_bytes=sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()), loadavg=os.getloadavg())
    return mem


def admit(folder):
    value = resources(folder)
    if value["MemAvailable"] < 768 * 1024**2 or value["free_disk_bytes"] < 5 * 1024**3 or value["evidence_bytes"] >= 2 * 1024**3:
        raise RuntimeError("resource admission failed")
    return value


def active_resource_stop(readings):
    value = readings[-1]
    if value["MemAvailable"] < 512 * 1024**2 or value["free_disk_bytes"] < 5 * 1024**3 or value["evidence_bytes"] >= 2 * 1024**3:
        return True
    # Five consecutive seconds above 16MiB/s swap IO is the predeclared thrash
    # guard. Only this study's own active container may be stopped.
    if len(readings) >= 6:
        recent = readings[-6:]
        intervals = [(b["swap_io_bytes"] - a["swap_io_bytes"]) / max((b["monotonic_ns"] - a["monotonic_ns"]) / 1e9, .001)
                     for a, b in zip(recent, recent[1:])]
        if recent[-1]["monotonic_ns"] - recent[0]["monotonic_ns"] >= 4_000_000_000 and all(rate > 16 * 1024**2 for rate in intervals):
            return True
    return False


def events(items, number):
    response = {"id": f"resp_control_{number}", "object": "response", "created_at": int(time.time()),
                "status": "completed", "model": "gpt-6.1-sol", "output": items,
                "usage": {"input_tokens": 7, "output_tokens": 3, "input_tokens_details": {"cached_tokens": 0},
                          "output_tokens_details": {"reasoning_tokens": 0}}}
    yield {"type": "response.created", "response": {**response, "status": "in_progress", "output": []}}
    for index, item in enumerate(items):
        function = item["type"] == "function_call"
        yield {"type": "response.output_item.added", "output_index": index,
               "item": {**item, "status": "in_progress", **({"arguments": ""} if function else {"content": []})}}
        if function:
            for suffix in ("delta", "done"):
                yield {"type": "response.function_call_arguments." + suffix, "item_id": item["id"],
                       "output_index": index, "delta" if suffix == "delta" else "arguments": item["arguments"]}
        else:
            yield {"type": "response.content_part.added", "item_id": item["id"], "output_index": index,
                   "content_index": 0, "part": {"type": "output_text", "text": "", "annotations": []}}
            for suffix in ("delta", "done"):
                yield {"type": "response.output_text." + suffix, "item_id": item["id"], "output_index": index,
                       "content_index": 0, "delta" if suffix == "delta" else "text": "CONTROL_DONE"}
        yield {"type": "response.output_item.done", "output_index": index, "item": item}
    yield {"type": "response.completed", "response": response}


def function(name, arguments, number, index=0):
    return {"type": "function_call", "id": f"fc_{number}_{index}", "call_id": f"call_{number}_{index}",
            "name": name, "arguments": canonical(arguments), "status": "completed"}


def output_text(body):
    def flatten(value):
        if isinstance(value, str):
            try:
                nested = json.loads(value)
            except (ValueError, TypeError):
                return value
            return flatten(nested) if isinstance(nested, (dict, list)) else value
        if isinstance(value, list):
            return "\n".join(map(flatten, value))
        if isinstance(value, dict):
            return "\n".join(flatten(item) for item in value.values())
        return str(value)
    return "\n".join(flatten(item.get("output", "")) for item in body.get("input", [])
                     if item.get("type") == "function_call_output")


def missing_diagnosed(body):
    text = output_text(body)
    return "missing.py" in text and bool(re.search(r"status=not_found|no such file|not found|does not exist|ENOENT", text, re.I))


def content_check(body, sources):
    text = output_text(body)
    # Match exact complete nonempty source lines, independent of presentation metadata.
    return all(line in text for source in sources.values() for line in source.splitlines() if line)


def inside():
    sys.path.insert(0, "/opt/harness")
    from container_common import PrivateServer, EXPECTED_BINARY_SHA
    sys.path.insert(0, "/opt/benchmark")
    from worker import messages, summarize, wait_plugins
    specification = json.loads(Path("/spec.json").read_text())
    out, work = Path("/proof"), Path("/workspace")
    assert sha(Path("/opt/opencode")) == EXPECTED_BINARY_SHA
    sources = {f"module_{index}.py": "\n".join(
        f"VALUE_{index}_{line} = {index * 10000 + line}" for line in range(specification["lines"])) + "\n"
               for index in range(specification["files"])}
    for name, source in sources.items():
        (work / name).write_text(source)
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    save(out / "fixture.json", sources)
    all_results = []
    for arm in specification["order"]:
        arm_started = time.monotonic()
        local = Path("/tmp") / ("control-" + arm)
        local.mkdir()
        plugin = local / "recorder"
        plugin.mkdir()
        (plugin / "package.json").write_text('{"type":"module","exports":"./index.js"}')
        active = {}

        class Stub(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                received = time.monotonic_ns()
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                body = json.loads(raw)
                index = len(active["wire"]) + 1
                active["wire"].append(body)
                active["raw"].append(raw.decode())
                turn_index = index - active["turn_start"]
                search = specification.get("search") if active["scenario"] == "search-source" else None
                required = {} if active["scenario"] == "all-missing" else search["expected"] if search else sources
                paths = ["missing.py"] if active["scenario"] == "all-missing" else list(sources) + (["missing.py"] if active["scenario"] == "mixed-missing" else [])
                fallback = turn_index == 2 and not content_check(body, required)
                names = {tool.get("name") for tool in body.get("tools", [])}
                expected = {"read", "grep", "glob", "shell", "patch", "execute", "skill"} if arm == "native" else {
                    "code_tools_code_read", "code_tools_code_context", "code_tools_code_apply", "shell", "patch", "execute", "skill"}
                if specification["rust_profile"] == "fast" and arm == "rust":
                    expected = {"code_tools_code_get", "shell", "patch", "execute", "skill"}
                if specification["rust_profile"] == "working-set" and arm == "rust":
                    expected.add("code_tools_code_history")
                if names != expected:
                    active["inventory_errors"].append({"request": index, "actual": sorted(names), "expected": sorted(expected)})
                if turn_index == 1:
                    if search and arm == "native" and specification["native_strategy"] == "shell":
                        command = "rg --fixed-strings --line-number --context 2 -- " + shlex.quote(search["query"]) + " " + shlex.quote(search["scope"])
                        items = [function("shell", {"command": command, "workdir": "/workspace"}, index)]
                    elif search and arm == "native":
                        items = [function("grep", {"pattern": re.escape(search["query"]), "path": search["scope"]}, index)]
                    elif search:
                        items = [function("code_tools_code_get", {"queries": [search["query"]], "paths": [search["scope"]], "max_bytes": 131072}, index)]
                    elif arm == "native" and specification["native_strategy"] == "shell":
                        command = "for p in " + " ".join(shlex.quote(path) for path in paths) + '; do printf "\\nFILE %s\\n" "$p"; cat -- "$p"; done'
                        items = [function("shell", {"command": command, "workdir": "/workspace"}, index)]
                    elif arm == "native":
                        items = [function("read", {"path": path}, index, n) for n, path in enumerate(paths)]
                    else:
                        name = "code_tools_code_get" if specification["rust_profile"] == "fast" else "code_tools_code_read"
                        items = [function(name, {"files": [{"path": path} for path in paths],
                                                                   "max_bytes": 131072}, index)]
                elif search and arm == "native" and specification["native_strategy"] == "direct" and turn_index == 2:
                    items = [function("read", {"path": search["path"], "offset": search["start"], "limit": search["end"] - search["start"] + 1}, index)]
                elif fallback:
                    # Predeclared identical recovery when any complete requested source is absent.
                    items = [function("shell", {"command": "cat " + " ".join(sources) + "; test ! -f missing.py",
                                                "workdir": "/workspace"}, index)]
                    active["fallbacks"] += 1
                else:
                    items = [{"type": "message", "id": f"msg_{index}", "role": "assistant", "status": "completed",
                              "content": [{"type": "output_text", "text": "CONTROL_DONE", "annotations": []}]}]
                if index > 8:
                    raise RuntimeError("unexpected replay request/retry")
                active["generated_calls"].extend(item for item in items if item["type"] == "function_call")
                payload = "".join("data: " + json.dumps(event) + "\n\n" for event in events(items, index)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(payload)
                self.wfile.flush()
                active["timeline"].append({"request_received_ns": received, "response_finished_ns": time.monotonic_ns(), "user_turn": active["turn_number"],
                                           "raw_request_bytes": len(raw), "synthetic_response_bytes": len(payload)})

        stub = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=stub.serve_forever, daemon=True).start()
        address = f"http://127.0.0.1:{stub.server_port}/authored"
        (plugin / "index.js").write_text("export default {id:'cami.dec12_control',setup:async(api)=>{"
            "await api.session.hook('http.request',event=>{event.request=new Request(" + json.dumps(address) + ",event.request);});}};")
        config = specification["configurations"][arm]
        config["plugins"].append(str(plugin))
        model = {"modelID": "gpt-6.1-sol", "package": "@opencode/ai/providers/openai/responses",
                 "variants": [{"id": "high", "settings": {"reasoningEffort": "high"}}],
                 "capabilities": {"tools": True, "input": ["text"], "output": ["text"],
                                  "reasoning": {"supported": True, "effort": ["high"]}}}
        config["providers"]["openai"]["models"] = {"gpt-6.1-sol": model}
        environment = {"PATH": "/usr/local/bin:/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
        for key, suffix in [("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data"), ("XDG_CACHE_HOME", "cache"),
                            ("XDG_STATE_HOME", "state"), ("OPENCODE_TEST_HOME", "home"), ("HOME", "home")]:
            path = local / suffix
            path.mkdir(exist_ok=True)
            environment[key] = str(path)
        config_path = local / "config/opencode/opencode.json"
        config_path.parent.mkdir()
        save(config_path, config)
        overlay = local / "task-proxy-env.json"
        save(overlay, {})
        adapters = []
        for directory in (plugin, Path("/opt/task-env-plugin")):
            adapters.append({"source": str(directory), "entry": str(directory / "index.js"),
                             "files": [{"path": str(p), "sha256": sha(p)} for p in sorted(directory.iterdir()) if p.is_file()],
                             "contract": "identity-preserving-permissions/1", "closure_complete": True,
                             "operator_attestation": "Static reviewed credential-free HTTP routing or task proxy environment closure; no permission hooks."})
        trust = local / "trust.json"
        save(trust, {"version": 1, "adapters": adapters})
        environment.update(OPENCODE_DB=str(local / "synthetic.sqlite3"), OPENCODE_CONFIG=str(config_path),
                           OPENCODE_CONFIG_DIR=str(config_path.parent), OPENCODE_CONFIG_PROJECT_DISABLE="1",
                           OPENCODE_DISABLE_MODELS_FETCH="1", OPENCODE_DISABLE_CLAUDE_CODE="1", OPENCODE_DISABLE_AUTOUPDATE="1",
                           CAMI_TASK_PROXY_ENV_FILE=str(overlay), CAMI_TASK_PROXY_AUDIT_FILE=str(local / "task-proxy.jsonl"),
                           CAMI_RETENTION_BINARY="/opt/code-tools", CAMI_RETENTION_ROOT="/workspace",
                           CAMI_RETENTION_ARCHIVE="/tmp/retention-archive", CAMI_RETENTION_TOOL_PREFIX="code_tools_",
                           CAMI_RETENTION_TRUST_MANIFEST=str(trust), CAMI_RETENTION_AUDIT=str(out / "retention-audit.jsonl"))
        environment["CAMI_WIRE_COUNTS_FILE"] = str(out / (arm + "-capture-counts.jsonl"))
        if specification.get("expected_schema_override"):
            environment["CAMI_WIRE_EXPECTED_TOOL_SCHEMA_SHA256"] = specification["expected_schema_override"]
        private = local / "private"
        private.mkdir()
        server = PrivateServer(environment, work, private)
        try:
            server.wait_ready()
            server.request("POST", "/api/credential", {"integrationID": "openai", "value": {"type": "oauth",
                           "methodID": "chatgpt-headless", "refresh": "SYNTHETIC_REFRESH_NOT_A_CREDENTIAL",
                           "access": "SYNTHETIC_ACCESS_NOT_A_CREDENTIAL", "expires": 4102444800000}, "activate": True})
            readiness = wait_plugins(server, arm, "replacement", retention=arm == "rust" and specification["rust_profile"] == "working-set")
            if arm == "rust":
                deadline = time.monotonic() + 20
                while True:
                    catalog = server.request("GET", "/api/mcp?location%5Bdirectory%5D=%2Fworkspace")["data"]
                    if catalog and all(row["status"]["status"] == "connected" for row in catalog):
                        break
                    if time.monotonic() > deadline:
                        raise TimeoutError("MCP readiness")
                    time.sleep(.05)
            # Registry connection can precede serialized MCP exposure in v2.2.5.
            # Candidate MCP registration grace is charged to its startup. Native
            # builtins have no such delay. Actual first inventory still checked.
            if arm == "rust":
                time.sleep(1)
            startup = time.monotonic() - arm_started
            for scenario in specification["scenarios"]:
                active.update(scenario=scenario, wire=[], raw=[], timeline=[], fallbacks=0, turn_start=0, inventory_errors=[], generated_calls=[])
                folder = out / (arm + "-" + scenario)
                folder.mkdir()
                began = time.monotonic()
                session = server.request("POST", "/api/session", {"location": {"directory": "/workspace"},
                    "title": "Authored controlled tools", "agent": "research", "model": specification["model"]})["data"]
                for turn in range(2 if scenario == "repeat-read" else 1):
                    active["turn_number"] = turn + 1
                    active["turn_start"] = len(active["wire"])
                    previous_idle = server.request("GET", f'/api/session/{session["id"]}')["data"].get("time", {}).get("idle")
                    server.request("POST", f'/api/session/{session["id"]}/prompt',
                                   {"text": f"Inspection {turn + 1}: inspect all requested source files completely and diagnose any missing path, then finish."})
                    deadline = time.monotonic() + 30
                    while time.monotonic() < deadline:
                        final = server.request("GET", f'/api/session/{session["id"]}')["data"]
                        if final.get("outcome") in ("succeeded", "failed", "interrupted") and final.get("time", {}).get("idle") != previous_idle:
                            break
                        time.sleep(.05)
                    else:
                        raise TimeoutError("controlled actual OpenCode turn deadline")
                entries, pages = messages(server, session["id"])
                summary = summarize(final, entries, True)
                last_body = active["wire"][-1] if active["wire"] else {}
                missing_signaled = missing_diagnosed(last_body) if scenario in ("mixed-missing", "all-missing") else None
                required = specification["search"]["expected"] if scenario == "search-source" else sources
                acquired = scenario != "all-missing" and content_check(last_body, required)
                contract = final.get("outcome") == "succeeded" and (acquired or scenario == "all-missing") and missing_signaled is not False
                texts = [str(p.get("state", {}).get("content", "")) for m in entries for p in m.get("content", []) if p.get("type") == "tool"]
                missing_items = sum(len(re.findall(r'''status=not_found|["']status["']\s*:\s*["']not_found["']''', text)) for text in texts)
                row = {"arm": arm, "scenario": scenario, "equivalent_source_check": bool(acquired and missing_signaled is not False),
                       "control_contract_passed": bool(contract), "missing_signaled": missing_signaled,
                       "source_retrieval_success": bool(acquired), "fatal_tool_errors": summary["failed_tool_calls"],
                       "missing_item_errors": missing_items,
                       "client_seconds": time.monotonic() - began, "shared_arm_startup_seconds": startup,
                       "readiness": readiness, "summary": summary, "requests": len(active["wire"]),
                       "shell_fallbacks": active["fallbacks"], "timeline": active["timeline"],
                       "inventory_errors": active["inventory_errors"], "tool_comparison_admitted": bool(active["wire"]) and not active["inventory_errors"]}
                for name, value in [("wire.json", active["wire"]), ("raw-wire.json", active["raw"]), ("messages.json", entries),
                                    ("generated-calls.json", active["generated_calls"]),
                                    ("session.json", final), ("message-pages.json", pages), ("result.json", row)]:
                    save(folder / name, value)
                all_results.append(row)
        finally:
            server.stop()
            stub.shutdown()
    save(out / "inside-results.json", all_results)


def tokenize_requests(bodies, raw_bodies=None):
    import tiktoken
    encoding = tiktoken.get_encoding("o200k_base")
    count = lambda value: len(encoding.encode(canonical(value), disallowed_special=()))
    rows = []
    for index, body in enumerate(bodies):
        tool_items = [item for item in body.get("input", []) if item.get("type") in ("function_call", "function_call_output")]
        rows.append({"canonical_total_tokens_proxy": count(body),
                     "actual_raw_body_tokens_proxy": len(encoding.encode(raw_bodies[index], disallowed_special=())) if raw_bodies else None,
                     "repeated_tool_fields_tokens_proxy": count({"tools": body.get("tools", []), "input": tool_items}),
                     "tool_outputs_tokens_proxy": count([item for item in tool_items if item["type"] == "function_call_output"]),
                     "instructions_tokens_proxy": count(body.get("instructions", "")),
                     "canonical_total_bytes": len(canonical(body).encode())})
    return {"encoding": "o200k_base", "tiktoken_version": importlib.metadata.version("tiktoken"), "requests": rows,
            "interpretation": "Exact tokenizer counts of these fixed JSON/text representations; proxy for model tokens, never gpt-6.1 provider usage or billing. Each transmitted occurrence counted; component tokenizations are not additive."}


def analyze(out):
    rows = json.loads((out / "inside-results.json").read_text())
    for row in rows:
        folder = out / (row["arm"] + "-" + row["scenario"])
        row["wire_counts"] = tokenize_requests(json.loads((folder / "wire.json").read_text()), json.loads((folder / "raw-wire.json").read_text()))
        import tiktoken
        row["generated_function_calls_once_tokens_proxy"] = len(tiktoken.get_encoding("o200k_base").encode(
            canonical(json.loads((folder / "generated-calls.json").read_text())), disallowed_special=()))
        intervals = sorted((p["time"]["ran"], p["time"]["completed"]) for m in json.loads((folder / "messages.json").read_text())
                           for p in m.get("content", []) if p.get("type") == "tool" and all(k in p.get("time", {}) for k in ("ran", "completed")))
        merged = []
        for begin, end in intervals:
            if merged and begin <= merged[-1][1]:
                merged[-1][1] = max(end, merged[-1][1])
            else:
                merged.append([begin, end])
        row["tool_execution_union_seconds"] = sum(end - begin for begin, end in merged) / 1000
        row["tool_execution_sum_seconds"] = sum(end - begin for begin, end in intervals) / 1000
        timeline = row["timeline"]
        row["round_intervals_seconds"] = [(b["request_received_ns"] - a["request_received_ns"]) / 1e9 for a, b in zip(timeline, timeline[1:]) if a.get("user_turn") == b.get("user_turn")]
        row["post_response_to_next_request_seconds"] = [(b["request_received_ns"] - a["response_finished_ns"]) / 1e9 for a, b in zip(timeline, timeline[1:]) if a.get("user_turn") == b.get("user_turn")]
        row["between_user_turns_seconds"] = [(b["request_received_ns"] - a["request_received_ns"]) / 1e9 for a, b in zip(timeline, timeline[1:]) if a.get("user_turn") != b.get("user_turn")]
    result = {"schema": "cami-dec12-controlled/1", "scope": "Authored deterministic provider replay through real installed OpenCode; no inference or live efficacy observation",
              "real_model_calls": 0, "real_credentials_read": False, "network": "none", "auto_compaction_enabled_both": True,
              "rows": rows, "efficacy_claim_allowed": False, "billed_tokens": None,
              "synthetic_usage_is_not_a_metric": True, "fixture_validation": "Exact full nonempty source lines must occur in actual next model-facing tool outputs; missing path diagnosis required.",
              "latency_contract": "Round intervals include synthetic SSE/SDK/framework/tool/retention work, exclude genuine inference (absent); execution union derives actual tool timestamps. Client and startup retained separately; outer Docker workflow includes setup/tokenization/export/cleanup."}
    save(out / "analysis.json", result)
    captures = {}
    for arm in sorted({row["arm"] for row in rows}):
        path = out / (arm + "-capture-counts.jsonl")
        if not path.exists():
            continue
        records = [json.loads(line) for line in path.read_text().splitlines()]
        raw = [body for row in rows if row["arm"] == arm for body in json.loads((out / (arm + "-" + row["scenario"]) / "raw-wire.json").read_text())]
        captures[arm] = {"hook_invocations": len(records), "stub_received_requests": len(raw),
                         "digest_sequence_matches_actual_delivery": [record.get("raw_body_sha256") for record in records] == [hashlib.sha256(body.encode()).hexdigest() for body in raw],
                         "all_aggregate_only": all(not record.get("capture_failed") and record.get("content_exported") is False for record in records),
                         "hook_pre_record_seconds_sum": sum(record.get("hook_pre_record_seconds", record.get("hook_seconds", 0)) for record in records),
                         "overhead_limit": "Excludes aggregate log append IO and helper startup; full/client clocks include both. Never subtracted."}
    if captures:
        result["capture_control"] = captures
        save(out / "analysis.json", result)
    return result


def host(args):
    workflow_began = time.monotonic()
    sys.path.insert(0, str(HERE.parent))
    import run
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    args.out.chmod(0o777)
    work = args.out / "workspace"
    work.mkdir(mode=0o777)
    work.chmod(0o777)
    image = subprocess.check_output(["docker", "image", "inspect", args.image, "--format", "{{.Id}}"], text=True).strip()
    configurations = {arm: run.configuration(arm, "replacement", args.agent_steps, "context") for arm in ("native", "rust")}
    for config in configurations.values():
        config["compaction"] = {"auto": True}
    candidate = configurations["rust"]
    command = candidate["mcp"]["servers"]["code_tools"]["command"]
    if args.rust_profile == "working-set":
        candidate["plugins"].append("/opt/working-set-plugin")
        command[command.index("context")] = "working-set"
        command.extend(["--history-root", "/tmp/retention-archive"])
    elif args.rust_profile == "fast":
        command[command.index("context")] = "fast"
    search = None
    if "search-source" in args.scenarios:
        if not args.real_fixture or not args.search_query or not args.search_file:
            raise ValueError("search-source needs --real-fixture --search-query --search-file")
        shutil.copytree(args.real_fixture, work, dirs_exist_ok=True, symlinks=True)
        # copytree preserves source-root mode, overriding the writable bind root.
        work.chmod(0o777)
        target = args.real_fixture / args.search_file
        lines = target.read_text().splitlines()
        hits = [index for index, line in enumerate(lines) if args.search_query in line]
        if len(hits) != 1:
            raise ValueError("controlled expected file must have exactly one query occurrence")
        start, end = max(0, hits[0] - 2), min(len(lines), hits[0] + 3)
        search = {"query": args.search_query, "scope": args.search_scope, "path": args.search_file,
                  "start": start + 1, "end": end, "expected": {args.search_file: "\n".join(lines[start:end])},
                  "actual_source_sha256": sha(target), "source_fixture": str(args.real_fixture.resolve()),
                  "interpretation": "Authored provider knows the acquisition plan; shell rg context baseline gets same literal query and discovers location. Direct grep/read baseline is separately labeled; no blinded-model efficiency claim."}
    spec = {"image": image, "configurations": configurations, "files": args.files, "lines": args.lines,
            "scenarios": args.scenarios, "order": args.order, "rust_profile": args.rust_profile,
            "native_strategy": args.native_strategy, "search": search,
            "expected_schema_override": args.expected_schema,
            "native_batching": "One synthetic response emits all independent native read calls concurrently",
            "fallback_rule": "After first tool batch, if any requested source line absent, same single shell cat recovery; all costs included",
            "model": {"providerID": "openai", "id": "gpt-6.1-sol", "variant": "high"},
            "rust_sha256": sha(args.rust_binary), "opencode_sha256": sha(args.opencode_binary),
            "plugin_pins": {p.name: sha(p) for p in args.plugin.iterdir() if p.is_file()},
            "task_env_pins": {str(p.relative_to(args.task_env_plugin)): sha(p) for p in args.task_env_plugin.rglob("*") if p.is_file()},
            "runner_sha256": sha(Path(__file__)), "resource_before": admit(args.out)}
    save(args.out / "specification.json", spec)
    name = "cami-dec12-control-" + uuid.uuid4().hex
    argv = ["docker", "run", "--name", name, "--rm", "--pull=never", "--network=none", "--user=65534:65534",
            "--cap-drop=ALL", "--security-opt=no-new-privileges", "--read-only", "--memory=1200m", "--cpus=1",
            "--pids-limit=128", "--tmpfs", "/tmp:rw,nosuid,nodev,size=256m", "--workdir", "/workspace"]
    for source, target, readonly in [(args.out, "/proof", False), (work, "/workspace", False), (HERE, "/opt/dec12", True),
            (run.HARNESS, "/opt/harness", True), (HERE.parent, "/opt/benchmark", True),
            (args.opencode_binary.resolve(), "/opt/opencode", True), (args.rust_binary.resolve(), "/opt/code-tools", True),
            (args.plugin.resolve(), "/opt/working-set-plugin", True), (args.task_env_plugin.resolve(), "/opt/task-env-plugin", True),
            (args.out / "specification.json", "/spec.json", True)]:
        argv += ["--mount", f"type=bind,src={source},dst={target}" + (",readonly" if readonly else "")]
    argv += ["--entrypoint", "python", image, "/opt/dec12/controlled.py", "--inside"]
    save(args.out / "command.json", argv)
    began = time.monotonic()
    readings = []
    with (args.out / "process.log").open("w") as stream:
        process = subprocess.Popen(argv, stdout=stream, stderr=subprocess.STDOUT)
        try:
            while process.poll() is None:
                reading = resources(args.out)
                readings.append(reading)
                if active_resource_stop(readings):
                    raise RuntimeError("active resource floor: stopping own container")
                if time.monotonic() - began > 180:
                    raise TimeoutError("controlled proof deadline")
                time.sleep(1)
        finally:
            if process.poll() is None:
                subprocess.run(["docker", "rm", "--force", name], capture_output=True)
                process.wait(timeout=10)
            save(args.out / "process.json", {"returncode": process.returncode, "docker_seconds": time.monotonic() - began,
                                           "resources": readings})
    if process.returncode:
        raise RuntimeError("offline replay failed; inspect retained process.log")
    result = analyze(args.out)
    save(args.out / "workflow.json", {"seconds": time.monotonic() - workflow_began,
        "docker_through_analysis_seconds": time.monotonic() - began, "resource_after": resources(args.out),
        "scope": "Before output/source/spec preparation through Docker startup/all tool turns/stop/export/tokenization; final timing receipt write excluded"})
    print(json.dumps({"analysis": str(args.out / "analysis.json"), "real_model_calls": 0,
                      "validated": [r["equivalent_source_check"] for r in result["rows"]]}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inside", action="store_true")
    parser.add_argument("--image", default="cami-rust-tools-dev:20261209")
    parser.add_argument("--rust-binary", type=Path)
    parser.add_argument("--rust-profile", choices=["context", "working-set", "fast"], default="context")
    parser.add_argument("--opencode-binary", type=Path, default=Path("/root/.opencode/bin/opencode"))
    parser.add_argument("--plugin", type=Path, default=ROOT / "integrations/opencode/working_set_plugin")
    parser.add_argument("--task-env-plugin", type=Path, default=HERE.parent / "task_env_plugin")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--scenarios", nargs="+", choices=SCENARIOS, default=list(SCENARIOS[:-1]))
    parser.add_argument("--native-strategy", choices=["direct", "shell"], default="direct")
    parser.add_argument("--real-fixture", type=Path)
    parser.add_argument("--search-query")
    parser.add_argument("--search-file")
    parser.add_argument("--search-scope", default="src")
    parser.add_argument("--expected-schema", help="Intentional local guard test only; never used for comparative admission")
    parser.add_argument("--order", nargs=2, default=["native", "rust"])
    parser.add_argument("--files", type=int, default=4)
    parser.add_argument("--lines", type=int, default=24)
    parser.add_argument("--agent-steps", type=int, default=64)
    args = parser.parse_args()
    if args.inside:
        inside()
    else:
        if not args.rust_binary or not args.out or sorted(args.order) != ["native", "rust"] or not 1 <= args.files <= 16 or not 1 <= args.lines <= 256:
            parser.error("--rust-binary and --out required; order must contain both arms; files 1..16 and lines 1..256")
        host(args)


if __name__ == "__main__":
    main()
