"""One sealed, serial, four-session OpenCode study. No synthetic prompts."""
import argparse
import contextlib
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import threading

from summary import summarize, report

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import recovery_v2 as v2  # noqa: E402

base = v2.base
live = base.live
run = live.run
load, save = run.load, v2.save
ROOT = run.ROOT
README = ROOT / "reports/rust-tools-2x-dec12/live/behavior-v5/README.md"
NATIVE = ROOT / "runs/dec12-fast-image-a-r2/native-parallel-read/wire.json"
ADAPTER = ROOT / "runs/dec12-wire-runtime-r2"
NATIVE_SCHEMA = "420e4c6b7ad942c729155a81139c91716c7e641c551e90015e546c8622f71bbd"
ADAPTER_MANIFEST = "9c7bdaa7bb21c020310ab8e3db057e6400c965345dc499468b3ce6d59e22c50e"


def sha(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def schedule(tasks):
    ids = sorted(t["id"] for t in tasks)
    require(len(ids) == len(set(ids)) == 2 and all(re.fullmatch(r"[a-zA-Z0-9_.-]+", k)
            and k not in (".", "..") for k in ids), "two distinct safe task IDs required")
    return [{"id": f"{i+1:02d}-{key}-{arm}", "task_id": key, "arm": arm, "repetition": 1}
            for i, key in enumerate(ids) for arm in (("rust", "native"), ("native", "rust"))[i]]


def inventory(tools):
    names = sorted(t["name"] for t in tools)
    require(len(names) == len(set(names)) > 0, "missing or duplicate tool")
    data = live.canonical(sorted(tools, key=lambda t: t["name"]))
    return {"tool_names": names, "schema_sha256": hashlib.sha256(data.encode()).hexdigest()}


def catalogs(binary, directory, profile):
    native = load(NATIVE)[0]["tools"]
    require(inventory(native)["schema_sha256"] == NATIVE_SCHEMA, "native catalog drift")
    empty = directory / "empty-root"
    empty.mkdir()
    messages = [
        {"id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05",
         "capabilities": {}, "clientInfo": {"name": "catalog", "version": "1"}}},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list", "params": {}},
    ]
    reply = subprocess.run([binary, "--root", empty, "--profile", profile], check=True,
        cwd=empty, env={"PATH": "/usr/bin:/bin"}, timeout=15, capture_output=True, text=True,
        input="".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in messages))
    responses = [json.loads(line) for line in reply.stdout.splitlines()]
    require([r.get("id") for r in responses] == [1, 2] and all("result" in r for r in responses)
            and not responses[1]["result"].get("nextCursor"), "incomplete MCP catalog")
    tools = responses[1]["result"]["tools"]
    inventory(tools)
    save(directory / "tools-list.json", tools)
    rust = [t for t in native if t["name"] not in ("read", "grep", "glob")]
    rust.extend({"type": "function", "name": "code_tools_" + t["name"], "description": t["description"],
                 "parameters": t["inputSchema"], "strict": False} for t in tools)
    return {"native": inventory(native), "rust": inventory(rust)}


def pins(directory):
    result = {}
    for p in directory.rglob("*"):
        require(not p.is_symlink(), "linked runtime asset")
        if p.is_file():
            result[str(p)] = sha(p)
    return result


def controller():
    files = [README, *HERE.glob("*.py"), *(HERE.parent / name for name in
             ("live.py", "controlled.py", "private_worker.py", "recovery.py", "recovery_v2.py"))]
    return {str(p): sha(p) for p in files}


def admitted(task):
    turns = task["turns"]
    require(task["kind"] == "repository" and task["require_source_unchanged"] is False
            and re.fullmatch("sha256:[a-f0-9]{64}", task["runtime_image"])
            and len(turns) == 1 and set(turns[0]) == {"prompt"} and re.search("[А-Яа-яЁё]", turns[0]["prompt"])
            and task["expected_acceptance_checks"] > 0 and task["expected_regression_nodeids"]
            and task["expected_regression_counts"]["collected"] == len(task["expected_regression_nodeids"]),
            "expected one independently admitted Russian repository bug prompt and fixed checks")
    run.real_cases.relative_name(task["source_prefix"])
    for key in (("public_spec", "grader") if "public_spec" in task else ("grader",)):
        path = Path(task[key])
        require(path.is_absolute() and not path.is_symlink()
                and task["asset_hashes"][str(path.resolve())] == task[key + "_sha256"] == sha(path),
                "unbound grading or prompt asset")
    if "public_spec" in task:
        spec = load(task["public_spec"])
        require(spec["id"] == task["id"] and spec["base_commit"] == task["base_commit"]
                and spec["prompt"] == turns[0]["prompt"], "prompt or task changed")
    require(not os.path.lexists(Path(task["fixture"]) / ".git"), "unexpected repository history")


def stage_task(directory, task):
    # A sealed 0400 artifact is unreadable to the grader uid. Restore Git modes
    # only in our copy, keeping both originals and staged bytes under verification.
    source = Path(task["fixture"])
    require(run.real_cases.inventory(source, task["symlinks"]) == task["fixture_inventory"], "fixture drift")
    fixture = directory / "fixtures" / task["id"]
    shutil.copytree(source, fixture, symlinks=True)
    for path in [fixture, *fixture.rglob("*")]:
        if not path.is_symlink():
            path.chmod(0o755 if path.is_dir() or path.stat().st_mode & 0o111 else 0o644)
    grader = directory / "runtime" / (task["id"] + "-grader.py")
    shutil.copyfile(task["grader"], grader)
    grader.chmod(0o444)
    task.update(admitted_fixture=str(source), fixture=str(fixture), grader=str(grader))
    task["asset_hashes"][str(grader)] = task["grader_sha256"]


def freeze(directory, args):
    require(sha(args.inputs) == args.sha256, "input receipt changed")
    inputs = load(args.inputs)
    require(inputs["admitted_behavior_only"] is True and inputs["costs"], "independent admission required")
    require({"task_preparation", "admission", "release", "prior_stops"} <= {c["phase"] for c in inputs["costs"]},
            "complete prior cost ledger required")
    for row in inputs["costs"]:
        require(row["scope"] in ("shared", "native", "rust") and row["phase"] and all(
            v is None or type(v) in (float, int) and math.isfinite(v) and v >= 0
            for v in (row["seconds"], row["observed_tokens"])), "invalid prior costs")
    save(directory / "prior-costs.json", inputs["costs"])
    assets = {str(args.inputs.resolve()): args.sha256}
    for ref in inputs["assets"].values():
        path = Path(ref["path"])
        require(path.is_absolute() and not path.is_symlink() and sha(path) == ref["sha256"], "asset drift")
        assets[str(path)] = ref["sha256"]
    paths = {k: Path(inputs["assets"][k]["path"]) for k in ("catalog", "admission", "release", "binary", "template")}
    admission = load(paths["admission"])
    require(admission["catalog_sha256"] == assets[str(paths["catalog"])]
            and admission["docker"] is True and admission["real_model_calls"] == 0,
            "admission does not bind this catalog")
    tasks = sorted(load(paths["catalog"])["tasks"], key=lambda t: t["id"])
    attempts = schedule(tasks)
    for task in tasks:
        task.setdefault("require_source_unchanged", False)
        admitted(task)
        task.update(timeout_seconds=300, observed_token_budget=150000)
    template = load(paths["template"])
    server, = template["mcp"]["servers"].values()
    profile = server["command"][-1]
    require(server["command"][1:] == ["--root", server["cwd"], "--profile", profile]
            and re.fullmatch("[a-z0-9-]+", profile)
            and sorted(template["plugins"]) == sorted("-opencode.tool." + k for k in ("grep", "glob", "read")),
            "release needs a matching replacement profile")
    configs = live.configurations(profile)
    bound = configs["rust"]["mcp"]["servers"]["code_tools"]
    require(bound == {**server, "command": bound["command"], "cwd": "/workspace"}, "MCP settings drift")
    runtime = directory / "runtime"
    worker = runtime / "worker"
    worker.mkdir(parents=True)
    for task in tasks:
        stage_task(directory, task)
    adapter = runtime / "task-env-plugin"
    require(sha(ADAPTER / "runtime-manifest.json") == ADAPTER_MANIFEST, "adapter manifest drift")
    shutil.copytree(ADAPTER, adapter, symlinks=True)
    files = load(adapter / "runtime-manifest.json")["files"]
    require(pins(adapter) == {str(adapter / k): v for k, v in {**files, "runtime-manifest.json": ADAPTER_MANIFEST}.items()},
            "unexpected adapter contents")
    (adapter / "wire_counter.py").rename(adapter / "base_counter.py")
    shutil.copyfile(HERE / "wire.py", adapter / "wire_counter.py")
    shutil.copyfile(HERE.parent / "private_worker.py", worker / "worker.py")
    shutil.copyfile(run.HERE / "worker.py", worker / "base_worker.py")
    catalog_start = time.monotonic()
    binary = runtime / "code-tools"
    shutil.copyfile(paths["binary"], binary)
    binary.chmod(0o555)
    require(sha(binary) == assets[str(paths["binary"])], "binary changed during copy")
    expected = catalogs(binary, runtime, profile)
    save(directory / "rust-setup.json", {"seconds": time.monotonic() - catalog_start})
    opencode = run.lifecycle.BINARY
    protocol = {"schema": "cami-dec12-behavior-v5/1", "created_ns": time.time_ns(),
        "model": {"providerID": "openai", "id": "gpt-6.1-sol", "variant": "high"},
        "tasks": tasks, "attempts": attempts, "image": tasks[0]["runtime_image"],
        "timeout_seconds": 300, "observed_token_budget": 150000, "repetitions": 1, "workers": 1,
        "rust_binary": str(binary), "rust_sha256": sha(binary), "opencode_binary": str(opencode),
        "opencode_sha256": run.lifecycle.EXPECTED_BINARY_SHA, "configurations": configs,
        "candidate_profile": "replacement", "rust_profile": profile, "inventory_expectations": {
            t["runtime_image"]: expected for t in tasks},
        "runtime": {"capture_adapter": str(adapter), "worker": str(worker)},
        "source_pins": run.source_pins(), "controller": controller(), "runtime_pins": pins(runtime),
        "assets": assets, "prior_costs": inputs["costs"], "protocol_rules_sha256": sha(README),
        "paid_execution_authorized": False}
    save(directory / "protocol.json", protocol)
    digest = sha(directory / "protocol.json")
    save(directory / "seal.json", {"sha256": digest})
    verify(directory / "protocol.json", digest)
    return digest


def verify(path, digest):
    require(sha(path) == digest and __debug__, "external seal mismatch or Python assertions off")
    p = run.verify(path)
    require(p["controller"] == controller() and p["runtime_pins"] == pins(path.parent / "runtime")
            and p["attempts"] == schedule(p["tasks"]), "frozen controller/runtime drift")
    for name, value in p["assets"].items():
        require(sha(name) == value, "input changed")
    for task in p["tasks"]:
        admitted(task)
        require(run.real_cases.inventory(task["admitted_fixture"], task["symlinks"]) == task["fixture_inventory"],
                "admission source drift")
    return p


@contextlib.contextmanager
def guarded(directory):
    stop = threading.Event()
    readings, active = [], set()
    original = run.call

    def monitor():
        while not stop.wait(1):
            readings.append(base.resources(directory.parent))
            if v2.guard(readings[-6:]):
                try:
                    save(directory / "STOPPED.json", {"reason": "resource guard", "resources": readings[-1]})
                finally:
                    for name in tuple(active):
                        original(["docker", "kill", name])
                return

    def call(argv, **kwargs):
        argv = list(map(str, argv))
        if argv[:2] == ["docker", "run"]:
            require(not (directory / "STOPPED.json").exists(), "resource stop")
            if "cami.rust.dev.owned=true" in argv:
                for old, new in replacements.items():
                    argv[argv.index(old)] = new
                i = argv.index("--entrypoint")
                argv[i:i] = ["--mount", worker_mount, "--env", "CAMI_WIRE_EXPECTED_TOOL_SCHEMA_SHA256=" + schema["digest"]]
            else:
                require("--network=none" in argv and "/grader/grade.py" in argv, "unexpected container")
                argv[2:2] = ["--name", "cami-v5-grade-" + os.urandom(16).hex()]
            name = argv[argv.index("--name") + 1]
            active.add(name)
            result = original(argv, **kwargs)
            if "--rm" in argv:
                if result.get("timed_out"):
                    original(["docker", "rm", "--force", name])
                active.discard(name)
            return result
        if argv[:2] == ["docker", "exec"]:
            require(not (directory / "STOPPED.json").exists(), "resource stop before worker")
        result = original(argv, **kwargs)
        if argv[:3] == ["docker", "rm", "--force"]:
            active.discard(argv[-1])
        return result

    runtime = directory.parent / "freeze/runtime"
    replacements = {
        f"type=bind,src={run.HERE / old},dst=/opt/{guest},readonly":
        f"type=bind,src={runtime / new},dst=/opt/{guest},readonly"
        for old, new, guest in [("worker.py", "worker/worker.py", "worker.py"),
                                 ("task_env_plugin", "task-env-plugin", "task-env-plugin")]}
    worker_mount = f"type=bind,src={runtime / 'worker'},dst=/opt/dec12-worker,readonly"
    schema = {}
    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    run.call = call
    try:
        yield schema
    finally:
        stop.set()
        thread.join()
        run.call = original
        save(directory / "resource-monitor.json", readings)
    require(not (directory / "STOPPED.json").exists(), "resource guard stopped execution")


def execute(directory, digest, paid, wire_schema):
    path = directory.parent / "freeze/protocol.json"
    protocol = verify(path, digest)
    require(path.parent / "runtime/worker" == Path(protocol["runtime"]["worker"]), "wrong series location")
    network = run.network_module(directory / "network", protocol["image"]) if paid else None
    tasks = {t["id"]: t for t in protocol["tasks"]}
    try:
        name = "none"
        if network:
            network.start()
            name = load(network.RUN / "network-ownership.json")["network"]
        for attempt in protocol["attempts"]:
            task = tasks[attempt["task_id"]]
            expected = protocol["inventory_expectations"][task["runtime_image"]][attempt["arm"]]
            folder = directory / attempt["id"]
            start = time.monotonic()
            try:
                verify(path, digest)
                save(directory / (attempt["id"] + "-admit.json"), base.admit(directory.parent))
                require(not (directory / "STOPPED.json").exists(), "resource stop")
                wire_schema["digest"] = expected["schema_sha256"]
                result = run.execute(protocol, task, attempt, folder, name, run_model=paid)
                metrics = summarize(folder, expected)
                save(folder / "metrics.json", metrics)
                require(all(result.get(k) is True for k in ("container_cleanup_proven", "state_removed", "operational"))
                        and not (folder / "private-state").exists(), "worker or cleanup failure")
                if paid:
                    require(metrics["complete"], "missing grade, usage, wire or interval evidence")
                else:
                    require(result["no_model_verified"] and metrics["hook_invocations"] == 0
                            and not (folder / "evidence/admission-0.json").exists(), "unexpected preflight activity")
            finally:
                try:
                    verify(path, digest)
                finally:
                    save(directory / (attempt["id"] + "-clock.json"), {"seconds": time.monotonic() - start})
    finally:
        if network and (network.RUN / "network-ownership.json").exists():
            run.stop_network(network)
    verify(path, digest)


def evidence(directory):
    # Include graded and scrubbed receipts only. Never traverse the model checkout or private state.
    files = [*directory.glob("*.json"), *directory.glob("*/*.json"), *directory.glob("*/evidence/*.json*")]
    return {str(p.relative_to(directory)): sha(p) for p in files if p.name != "phase.json"}


def prior(root, phase, digest):
    folder = root / phase
    receipt = load(folder / "phase.json")
    require(receipt["passed"] and receipt["protocol_sha256"] == digest
            and not (folder / "STOPPED.json").exists() and receipt["evidence"] == evidence(folder),
            "missing, stopped, or changed prerequisite")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("freeze", "preflight", "launch", "report"))
    parser.add_argument("--root", type=Path, default=ROOT / "runs/dec12-behavior-v5-runner")
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--preflight-sha256")
    parser.add_argument("--run-model", action="store_true")
    args = parser.parse_args()
    require(__debug__ and args.run_model == (args.phase == "launch"), "only approved launch requires --run-model")
    run.sha = sha
    root = args.root.resolve()
    require(root.parent == ROOT / "runs" and root.name.startswith("dec12-behavior-v5-runner"), "private run root")
    if args.phase == "freeze":
        require(args.inputs, "--inputs required")
        root.mkdir(mode=0o700, exist_ok=True)
    require(root.stat().st_mode & 0o077 == 0, "private 0700 run root required")
    # Keep bind-mounted files readable to the isolated uid beneath the private parent.
    os.umask(0o022)
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        digest = args.sha256
        if args.phase == "report":
            path = root / "freeze/protocol.json"
            if path.exists():
                require(sha(path) == digest, "wrong protocol")
            report(root, load(path) if path.exists() else None, digest, evidence)
            return
        require(not (root / "report.json").exists(), "reported series is closed")
        directory = root / args.phase
        directory.mkdir(mode=0o700)
        start = time.monotonic()
        passed = False
        try:
            save(directory / "started.json", {"time_ns": time.time_ns(), "input_sha256": digest})
            save(directory / "resources.json", base.admit(root))
            with guarded(directory) as wire_schema:
                if args.phase == "freeze":
                    digest = freeze(directory, args)
                else:
                    prior(root, "freeze", digest)
                    if args.phase == "launch":
                        prior(root, "preflight", digest)
                        require(sha(root / "preflight/phase.json") == args.preflight_sha256, "preflight seal changed")
                    execute(directory, digest, args.run_model, wire_schema)
            passed = True
        except BaseException as error:
            save(directory / "STOPPED.json", {"reason": type(error).__name__})
            raise
        finally:
            hashes = evidence(directory)
            save(directory / "phase.json", {"protocol_sha256": digest, "passed": passed, "evidence": hashes,
                 "seconds": time.monotonic() - start})
        print(json.dumps({"phase": args.phase, "protocol_sha256": digest, "phase_sha256": sha(directory / "phase.json")}))


if __name__ == "__main__":
    main()
