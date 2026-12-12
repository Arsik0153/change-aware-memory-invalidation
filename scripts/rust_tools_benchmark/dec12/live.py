"""Freeze and run small disclosed development pairs using the existing isolated runner."""
import argparse
import copy
import datetime
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import run
from controlled import active_resource_stop, admit, canonical, resources, sha


def configurations(profile):
    result = {arm: run.configuration(arm, "replacement", 64, "context") for arm in ("native", "rust")}
    for config in result.values():
        config["compaction"] = {"auto": True}
    command = result["rust"]["mcp"]["servers"]["code_tools"]["command"]
    command[command.index("context")] = profile
    return result


def freeze(args):
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    admit(args.out)
    catalog = run.load(args.task_catalog)
    by_id = {task["id"]: task for task in catalog["tasks"]}
    selected = [copy.deepcopy(by_id[key]) for key in args.tasks]
    if len(set(args.tasks)) != len(args.tasks):
        raise ValueError("duplicate task")
    configs = configurations(args.rust_profile)
    readiness = {}
    inventory_expectations = {}
    for folder in args.inventory_proof:
        spec = run.load(folder / "specification.json")
        proof = run.load(folder / "analysis.json")
        if (spec["configurations"] != configs or spec["rust_sha256"] != sha(args.rust_binary)
                or spec["opencode_sha256"] != sha(args.opencode_binary) or proof["real_model_calls"] != 0
                or not all(row["tool_comparison_admitted"] and row["control_contract_passed"] for row in proof["rows"])
                or set(proof.get("capture_control", {})) != {"native", "rust"}
                or not all(row["digest_sequence_matches_actual_delivery"] and row["all_aggregate_only"]
                    and row["hook_invocations"] > 0 and row["hook_invocations"] == row["stub_received_requests"]
                    for row in proof["capture_control"].values())):
            raise ValueError("same binary/configuration actual delivery + aggregate capture proof required")
        adapter_pins = {str(p.relative_to(args.capture_adapter)): sha(p) for p in args.capture_adapter.rglob("*") if p.is_file()}
        if spec.get("task_env_pins") != adapter_pins:
            raise ValueError("capture adapter differs from actual offline proof")
        readiness[spec["image"]] = {"path": str((folder / "analysis.json").resolve()), "sha256": sha(folder / "analysis.json")}
        expected = {}
        for arm in ("native", "rust"):
            records = [json.loads(line) for line in (folder / (arm + "-capture-counts.jsonl")).read_text().splitlines()]
            digests = {record["tool_schema_sha256"] for record in records}
            if len(digests) != 1:
                raise ValueError("unstable serialized schema inventory in offline proof")
            expected[arm] = {"schema_sha256": digests.pop(), "tool_names": records[0]["tool_names"]}
        inventory_expectations[spec["image"]] = expected
    images = {task["runtime_image"] for task in selected}
    if not images <= readiness.keys():
        raise ValueError("every selected actual runtime image needs matching proof")
    tasks = []
    for task in selected:
        if task.get("kind") != "repository":
            raise ValueError("this adapter requires pre-admitted normalized real repository tasks")
        for path, digest in task["asset_hashes"].items():
            if sha(Path(path)) != digest:
                raise ValueError("task/evaluator asset changed")
        fixture = args.out / "fixtures" / task["id"]
        shutil.copytree(task["fixture"], fixture, symlinks=True)
        if run.real_cases.inventory(fixture, task["symlinks"]) != task["fixture_inventory"]:
            raise ValueError("fixture changed")
        task["fixture"] = str(fixture)
        task["timeout_seconds"] = 300
        task["observed_token_budget"] = 150000
        tasks.append(task)
    runtime = args.out / "runtime"
    runtime.mkdir()
    for source, name in [(args.rust_binary, "code-tools"), (args.opencode_binary, "opencode")]:
        shutil.copyfile(source, runtime / name)
        (runtime / name).chmod(0o555)
    shutil.copytree(args.capture_adapter, runtime / "task-env-plugin")
    worker = runtime / "worker"
    worker.mkdir()
    shutil.copyfile(HERE / "private_worker.py", worker / "worker.py")
    shutil.copyfile(HERE.parent / "worker.py", worker / "base_worker.py")
    pins = {str(p.resolve()): sha(p) for p in runtime.rglob("*") if p.is_file()}
    attempts = []
    for index, task in enumerate(tasks):
        arms = ("native", "rust") if index % 2 == 0 else ("rust", "native")
        attempts.extend({"id": f'{index + 1:02d}-{task["id"]}-{arm}', "arm": arm, "task_id": task["id"], "repetition": 1} for arm in arms)
    protocol = {"schema": "cami-dec12-live-development/1", "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "scope": "Prospectively selected disclosed development tasks; no heldout or general efficacy claim",
                "model": {"providerID": "openai", "id": "gpt-6.1-sol", "variant": "high"},
                "model_pin_limit": "Installed alias/effort, no immutable remote weights attestation", "image": tasks[0]["runtime_image"],
                "opencode_binary": str(runtime / "opencode"), "opencode_sha256": sha(runtime / "opencode"),
                "rust_binary": str(runtime / "code-tools"), "rust_sha256": sha(runtime / "code-tools"),
                "source_pins": run.source_pins(), "dec12_source_pins": {str(p.resolve()): sha(p) for p in HERE.glob("*") if p.is_file()},
                "tasks": tasks, "attempts": attempts, "repetitions": 1, "timeout_seconds": 300, "observed_token_budget": 150000,
                "limits": {"scheduled_model_sessions": len(attempts), "agent_steps_per_session": 64,
                    "timeout_seconds_per_session": 300, "observed_token_budget_per_session": 150000,
                    "observed_budget_limit": "Threshold checked after messages, may overshoot; hidden provider usage/billing unknown",
                    "memory_bytes": 1200 * 1024**2, "cpus": 1, "pids": 128,
                    "admission_mem_available_bytes": 768 * 1024**2, "active_stop_mem_available_bytes": 512 * 1024**2,
                    "min_free_disk_bytes": 5 * 1024**3, "max_evidence_bytes": 2 * 1024**3,
                    "sustained_swap_stop": "More than16MiB/s host swap IO over5 consecutive one-second intervals; stop only own model container"},
                "candidate_profile": "replacement", "rust_profile": args.rust_profile, "configurations": configs,
                "inventory_readiness_by_image": readiness, "runtime_pins": pins,
                "inventory_expectations": inventory_expectations,
                "runtime": {"capture_adapter": str(runtime / "task-env-plugin"), "worker": str(worker)},
                "task_catalog": {"path": str(args.task_catalog.resolve()), "sha256": sha(args.task_catalog)},
                "primary": {"time_field": "phases.agent_interval_seconds", "tokens_field": "observed_tokens",
                    "description": "Complete client-observed task including all model/tool/test/recovery rounds, anchored to full workflow; complete normalized session usage including caches. No provider billing attestation."},
                "secondary": {"full_workflow": "timing.seconds", "wire_tokens": "o200k_base proxy over actual per-send serialized bodies and fixed tool fields, schemas/calls/outputs repeated every send",
                    "tool_attributable_provider_tokens": None, "generated_call_provider_tokens": None},
                "limitations": ["One repeat and disclosed task group cannot establish a 2x general speed/token claim.",
                    "http.request counts pre-delivery hook invocations; real delivery, SDK/provider hidden retries, billing and true per-tool provider token attribution remain unknown.",
                    "Tokenizer is o200k_base; counts are exact for the declared representation, only a proxy for this model.",
                    "Both arms pay same capture helper startup and hook work; per-request overhead retained, not subtracted.",
                    "No retention plugin or recovery schema in context/fast. All native baseline tools and batching retained."],
                "paid_execution_authorized": False}
    run.save(args.out / "protocol.json", protocol)
    run.save(args.out / "seal.json", {"sha256": sha(args.out / "protocol.json")})
    verify(args.out / "protocol.json")
    print(json.dumps({"protocol": str(args.out / "protocol.json"), "sha256": sha(args.out / "protocol.json"),
                      "schedule": attempts, "real_model_calls": 0}))


def verify(path):
    protocol = run.verify(path)
    for field in ("runtime_pins", "dec12_source_pins"):
        for name, digest in protocol[field].items():
            if sha(Path(name)) != digest:
                raise ValueError("frozen runtime/controller changed")
    if sha(Path(protocol["task_catalog"]["path"])) != protocol["task_catalog"]["sha256"]:
        raise ValueError("selected task catalog changed")
    return protocol


def execute(args, *, preflight=False):
    if not preflight and not args.run_model:
        raise ValueError("explicit --run-model required; prepare/freeze never calls real models")
    protocol = verify(args.protocol.resolve())
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    if (args.out / "STOPPED.json").exists():
        raise ValueError("explicitly stopped execution cannot resume")
    binding = {"protocol_sha256": sha(args.protocol)}
    path = args.out / "protocol-binding.json"
    if path.exists() and run.load(path) != binding:
        raise ValueError("execution protocol binding changed")
    run.save(path, binding)
    original_call = run.call
    active = set()
    current_attempt = {}
    stop = threading.Event()
    readings = []
    def call(argv, **kwargs):
        argv = list(map(str, argv))
        if argv[:2] == ["docker", "run"] and "cami.rust.dev.owned=true" in argv:
            # Narrow declared adapter: same worker and common task plugin mount
            # substitutions in both arms. Every other original runner action stays.
            old_plugin = f"type=bind,src={run.HERE / 'task_env_plugin'},dst=/opt/task-env-plugin,readonly"
            new_plugin = f"type=bind,src={protocol['runtime']['capture_adapter']},dst=/opt/task-env-plugin,readonly"
            old_worker = f"type=bind,src={run.HERE / 'worker.py'},dst=/opt/worker.py,readonly"
            new_worker = f"type=bind,src={protocol['runtime']['worker']}/worker.py,dst=/opt/worker.py,readonly"
            if old_plugin not in argv or old_worker not in argv:
                raise ValueError("original worker mount contract changed")
            argv = [new_plugin if item == old_plugin else new_worker if item == old_worker else item for item in argv]
            index = argv.index("--entrypoint")
            argv[index:index] = ["--mount", f"type=bind,src={protocol['runtime']['worker']},dst=/opt/dec12-worker,readonly"]
            index = argv.index("--entrypoint")
            expectation = protocol["inventory_expectations"][current_attempt["image"]][current_attempt["arm"]]
            argv[index:index] = ["--env", "CAMI_WIRE_EXPECTED_TOOL_SCHEMA_SHA256=" + expectation["schema_sha256"]]
            active.add(argv[argv.index("--name") + 1])
        return original_call(argv, **kwargs)
    def monitor():
        while not stop.wait(1):
            reading = resources(args.out)
            readings.append(reading)
            if active_resource_stop(readings):
                run.save(args.out / "STOPPED.json", {"reason": "active resource floor", "resources": reading})
                for name in tuple(active):
                    original_call(["docker", "rm", "--force", name])
                return
    run.call = call
    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    network = run.network_module(args.out / ("network-" + uuid.uuid4().hex), protocol["image"])
    began = time.monotonic()
    try:
        admit(args.out)
        network.start()
        run.save(network.RUN / "setup-time.json", {"seconds": time.monotonic() - began})
        name = run.load(network.RUN / "network-ownership.json")["network"]
        tasks = {task["id"]: task for task in protocol["tasks"]}
        count = 0
        for attempt in protocol["attempts"]:
            verify(args.protocol.resolve())
            folder = args.out / attempt["id"]
            if (folder / "timing.json").exists():
                previous = run.load(folder / "result.json")
                previous_okay = previous.get("operational") and previous.get("container_cleanup_proven") and previous.get("state_removed")
                previous_okay &= previous.get("no_model_verified") if preflight else previous.get("usage_complete") and (folder / "request-inventory-verification.json").exists() and run.load(folder / "request-inventory-verification.json")["passed"]
                if not previous_okay:
                    raise ValueError("a prior operational/usage/inventory failure cannot be skipped on re-entry")
                continue
            if folder.exists():
                raise ValueError("partial attempt retained; never silently rerun")
            admit(args.out)
            if (args.out / "STOPPED.json").exists():
                raise ValueError("resource monitor stopped this run")
            task = copy.deepcopy(tasks[attempt["task_id"]])
            current_attempt.update(image=task["runtime_image"], arm=attempt["arm"])
            if preflight:
                task["turns"] = []
            attempt_started_ns = time.time_ns()
            attempt_started = time.monotonic()
            result = run.execute(protocol, task, attempt, folder, name, run_model=not preflight)
            if not preflight:
                capture_path = folder / "evidence/provider-request-counts.jsonl"
                captures = [json.loads(line) for line in capture_path.read_text().splitlines()] if capture_path.exists() else []
                inventory_valid = bool(captures) and all(record.get("tool_inventory_matches_expected") is True for record in captures)
                run.save(folder / "request-inventory-verification.json", {"passed": inventory_valid, "requests": len(captures),
                    "expectation": protocol["inventory_expectations"][task["runtime_image"]][attempt["arm"]],
                    "observed_schema_sha256": [record.get("tool_schema_sha256") for record in captures],
                    "delivery_attestation": False})
                if not inventory_valid:
                    raise RuntimeError("actual model-facing inventory invariant failed; retain attempt and stop before another model session")
            first_request = captures[0].get("hook_entered_unix_ms") if not preflight and captures else None
            run.save(folder / "extended-timing.json", {"full_elapsed_including_inventory_verification_seconds": time.monotonic() - attempt_started,
                "first_request_hook_to_graded_result_seconds": (time.time_ns() / 1e6 - first_request) / 1000 if first_request is not None else None,
                "start_ns": attempt_started_ns, "finished_ns": time.time_ns(),
                "scope": "Before source copy through original full workflow/grading/cleanup and aggregate inventory validation; final extended-timing receipt write excluded"})
            print(json.dumps({"id": attempt["id"], "operational": result["operational"], "quality": result["quality"],
                              "observed_tokens": result["observed_tokens"], "preflight": preflight}), flush=True)
            count += 1
            okay = result.get("container_cleanup_proven") and result.get("state_removed") and result.get("operational")
            okay &= result.get("no_model_verified") if preflight else result.get("usage_complete")
            if not okay:
                raise RuntimeError("operational/usage/preflight failure; no later model session admitted")
            if count >= args.max_attempts:
                break
        verify(args.protocol.resolve())
    except BaseException as error:
        run.save(args.out / "STOPPED.json", {"reason": type(error).__name__, "paid_attempts_are_immutable": True,
                                           "preflight": preflight})
        raise
    finally:
        if (network.RUN / "network-ownership.json").exists():
            run.stop_network(network)
        stop.set()
        thread.join(timeout=3)
        run.call = original_call
        run.save(args.out / "resource-monitor.json", readings)
        run.save(args.out / "invocation-workflow.json", {"seconds": time.monotonic() - began,
                 "preflight": preflight, "scope": "whole invocation incl network setup/cleanup/all attempts; per-attempt full and client clocks retained"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    freeze_parser = sub.add_parser("freeze")
    freeze_parser.add_argument("--task-catalog", type=Path, required=True)
    freeze_parser.add_argument("--tasks", nargs="+", required=True)
    freeze_parser.add_argument("--rust-binary", type=Path, required=True)
    freeze_parser.add_argument("--opencode-binary", type=Path, default=Path("/root/.opencode/bin/opencode"))
    freeze_parser.add_argument("--capture-adapter", type=Path, required=True)
    freeze_parser.add_argument("--rust-profile", choices=["context", "fast"], default="fast")
    freeze_parser.add_argument("--inventory-proof", type=Path, action="append", required=True)
    freeze_parser.add_argument("--out", type=Path, required=True)
    for name in ("run", "preflight"):
        p = sub.add_parser(name)
        p.add_argument("--protocol", type=Path, required=True)
        p.add_argument("--out", type=Path, required=True)
        p.add_argument("--max-attempts", type=int, default=4)
        p.add_argument("--run-model", action="store_true")
    args = parser.parse_args()
    if args.operation == "freeze":
        freeze(args)
    else:
        execute(args, preflight=args.operation == "preflight")


if __name__ == "__main__":
    main()
