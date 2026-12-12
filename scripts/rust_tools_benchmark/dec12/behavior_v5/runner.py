"""One sealed, serial, four-session OpenCode study. No synthetic prompts."""

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import threading

import admission
from integrity import PHASES, INVALID, check_phases, evidence, load, require, same, sha
from owned import Resources, succeeded
from summary import summarize, report

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import recovery_v2 as v2  # noqa: E402

base = v2.base
live = base.live
run = live.run
save = v2.save
ROOT = run.ROOT
README = ROOT / "reports/rust-tools-2x-dec12/live/behavior-v5/README.md"
NATIVE = ROOT / "runs/dec12-fast-image-a-r2/native-parallel-read/wire.json"
ADAPTER = ROOT / "runs/dec12-wire-runtime-r2"
NATIVE_SCHEMA = "420e4c6b7ad942c729155a81139c91716c7e641c551e90015e546c8622f71bbd"
ADAPTER_MANIFEST = "9c7bdaa7bb21c020310ab8e3db057e6400c965345dc499468b3ce6d59e22c50e"


def schedule(tasks):
    ids = sorted(t["id"] for t in tasks)
    require(
        len(ids) == len(set(ids)) == 2
        and all(re.fullmatch(r"[a-zA-Z0-9_.-]+", k) and k not in (".", "..") for k in ids),
        "two distinct safe task IDs required",
    )
    return [
        {"id": f"{i + 1:02d}-{key}-{arm}", "task_id": key, "arm": arm, "repetition": 1}
        for i, key in enumerate(ids)
        for arm in (("rust", "native"), ("native", "rust"))[i]
    ]


def inventory(tools):
    names = sorted(t["name"] for t in tools)
    require(len(names) == len(set(names)) > 0, "missing or duplicate tool")
    data = live.canonical(sorted(tools, key=lambda t: t["name"]))
    return {"tool_names": names, "schema_sha256": hashlib.sha256(data.encode()).hexdigest()}


def catalogs(binary, directory, profile, reviewed):
    empty = directory / "empty-root"
    empty.mkdir()
    messages = [
        {
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "catalog", "version": "1"},
            },
        },
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list", "params": {}},
    ]
    reply = subprocess.run(
        [binary, "--root", empty, "--profile", profile],
        check=True,
        cwd=empty,
        env={"PATH": "/usr/bin:/bin"},
        timeout=15,
        capture_output=True,
        text=True,
        input="".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in messages),
    )
    responses = [json.loads(line) for line in reply.stdout.splitlines()]
    require(
        [r.get("id") for r in responses] == [1, 2]
        and all("result" in r for r in responses)
        and not responses[1]["result"].get("nextCursor"),
        "incomplete MCP catalog",
    )
    tools = responses[1]["result"]["tools"]
    require(same(tools, reviewed), "MCP release catalog drift")
    save(directory / "tools-list.json", tools)
    return serialized(tools)


def serialized(tools):
    native = load(NATIVE)[0]["tools"]
    require(inventory(native)["schema_sha256"] == NATIVE_SCHEMA, "native catalog drift")
    require([t["name"] for t in tools] == ["code_get"], "unexpected fast tools")
    rust = [t for t in native if t["name"] not in ("read", "grep", "glob")]
    rust.extend(
        {
            "type": "function",
            "name": "cami_code_" + t["name"],
            "description": t["description"],
            "parameters": t["inputSchema"],
            "strict": False,
        }
        for t in tools
    )
    return {
        arm: {**inventory(definitions), "definitions": sorted(definitions, key=lambda t: t["name"])}
        for arm, definitions in (("native", native), ("rust", rust))
    }


def configurations(template):
    configs = live.configurations("fast")
    servers = configs["rust"]["mcp"]["servers"]
    bound = servers["cami_code"] = servers.pop("code_tools")
    server = template["mcp"]["servers"]["cami_code"]
    require(
        bound
        == {
            **server,
            "command": ["/opt/code-tools", "--root", "/workspace", "--profile", "fast"],
            "cwd": "/workspace",
        }
        and configs["rust"]
        == {
            **configs["native"],
            "plugins": configs["native"]["plugins"] + template["plugins"],
            "mcp": {"servers": servers},
        }
        and configs["native"]["permissions"]
        == [
            {"action": "*", "resource": "*", "effect": "allow"},
            {"action": "external_directory", "resource": "*", "effect": "deny"},
        ],
        "workspace, permissions or replacement profile drift",
    )
    return configs


def staged_worker():
    source = (run.HERE / "worker.py").read_text()
    old = "catalog[0]['name'] == 'code_tools'"
    require(source.count(old) == 1, "worker readiness contract changed")
    return source.replace(old, "catalog[0]['name'] == 'cami_code'")


def pins(directory):
    result = {}
    for p in directory.rglob("*"):
        require(not p.is_symlink(), "linked runtime asset")
        if p.is_file():
            result[str(p)] = sha(p)
    return result


def controller():
    files = [
        README,
        *HERE.glob("*.py"),
        *(
            HERE.parent / name
            for name in ("live.py", "controlled.py", "private_worker.py", "recovery.py", "recovery_v2.py")
        ),
    ]
    return {**run.source_pins(), **{str(p): sha(p) for p in files}}


def controller_sha():
    return run.json_sha(controller())


def admitted(task):
    turns = task["turns"]
    require(
        task["kind"] == "repository"
        and task["require_source_unchanged"] is False
        and re.fullmatch("sha256:[a-f0-9]{64}", task["runtime_image"])
        and len(turns) == 1
        and set(turns[0]) == {"prompt"}
        and re.search("[А-Яа-яЁё]", turns[0]["prompt"])
        and task["expected_acceptance_checks"] > 0
        and task["expected_regression_nodeids"]
        and task["expected_regression_counts"]["collected"] == len(task["expected_regression_nodeids"]),
        "expected one independently admitted Russian repository bug prompt and fixed checks",
    )
    run.real_cases.relative_name(task["source_prefix"])
    for key in ("public_spec", "grader") if "public_spec" in task else ("grader",):
        path = Path(task[key])
        require(
            path.is_absolute()
            and not path.is_symlink()
            and task["asset_hashes"][str(path.resolve())] == task[key + "_sha256"] == sha(path),
            "unbound grading or prompt asset",
        )
    if "public_spec" in task:
        spec = load(task["public_spec"])
        require(
            spec["id"] == task["id"]
            and spec["base_commit"] == task["base_commit"]
            and spec["prompt"] == turns[0]["prompt"],
            "prompt or task changed",
        )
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
    save(directory / "prior-costs.json", admission.ledger(load(args.inputs)["costs"]))
    paths, assets, costs, tasks, reviewed = admission.inputs(args.inputs, args.sha256, run.real_cases)
    attempts = schedule(tasks)
    for task in tasks:
        admitted(task)
        task.update(timeout_seconds=300, observed_token_budget=150000)
    configs = configurations(load(paths["template"]))
    profile = "fast"
    runtime = directory / "runtime"
    worker = runtime / "worker"
    worker.mkdir(parents=True)
    for task in tasks:
        stage_task(directory, task)
    adapter = runtime / "task-env-plugin"
    require(sha(ADAPTER / "runtime-manifest.json") == ADAPTER_MANIFEST, "adapter manifest drift")
    shutil.copytree(ADAPTER, adapter, symlinks=True)
    files = load(adapter / "runtime-manifest.json")["files"]
    require(
        pins(adapter)
        == {str(adapter / k): v for k, v in {**files, "runtime-manifest.json": ADAPTER_MANIFEST}.items()},
        "unexpected adapter contents",
    )
    (adapter / "wire_counter.py").rename(adapter / "base_counter.py")
    shutil.copyfile(HERE / "wire.py", adapter / "wire_counter.py")
    shutil.copyfile(HERE.parent / "private_worker.py", worker / "worker.py")
    (worker / "base_worker.py").write_text(staged_worker())
    catalog_start = time.monotonic()
    binary = runtime / "code-tools"
    shutil.copyfile(paths["binary"], binary)
    binary.chmod(0o555)
    require(sha(binary) == assets[str(paths["binary"])], "binary changed during copy")
    expected = catalogs(binary, runtime, profile, reviewed)
    save(directory / "rust-setup.json", {"seconds": time.monotonic() - catalog_start})
    opencode = run.lifecycle.BINARY
    protocol = {
        "schema": "cami-dec12-behavior-v5/2",
        "created_ns": time.time_ns(),
        "model": {"providerID": "openai", "id": "gpt-6.1-sol", "variant": "high"},
        "tasks": tasks,
        "attempts": attempts,
        "image": tasks[0]["runtime_image"],
        "timeout_seconds": 300,
        "observed_token_budget": 150000,
        "repetitions": 1,
        "workers": 1,
        "rust_binary": str(binary),
        "rust_sha256": sha(binary),
        "opencode_binary": str(opencode),
        "opencode_sha256": run.lifecycle.EXPECTED_BINARY_SHA,
        "configurations": configs,
        "candidate_profile": "replacement",
        "rust_profile": profile,
        "inventory_expectations": {t["runtime_image"]: expected for t in tasks},
        "runtime": {"capture_adapter": str(adapter), "worker": str(worker)},
        "source_pins": run.source_pins(),
        "controller": controller(),
        "runtime_pins": pins(runtime),
        "inputs": str(args.inputs),
        "inputs_sha256": args.sha256,
        "assets": assets,
        "prior_costs": costs,
        "protocol_rules_sha256": sha(README),
        "paid_execution_authorized": False,
    }
    save(directory / "protocol.json", protocol)
    digest = sha(directory / "protocol.json")
    save(directory / "seal.json", {"sha256": digest})
    verify(directory / "protocol.json", digest)
    return digest


def verify(path, digest):
    require(sha(path) == digest and __debug__, "external seal mismatch or Python assertions off")
    p = run.verify(path)
    require(
        p["controller"] == controller()
        and p["runtime_pins"] == pins(path.parent / "runtime")
        and p["attempts"] == schedule(p["tasks"]),
        "frozen controller/runtime drift",
    )
    paths, assets, costs, tasks, reviewed = admission.inputs(Path(p["inputs"]), p["inputs_sha256"], run.real_cases)
    runtime = path.parent / "runtime"
    require(
        assets == p["assets"]
        and same(costs, p["prior_costs"])
        and same(costs, load(path.parent / "prior-costs.json"))
        and p["rust_sha256"] == sha(paths["binary"])
        and p["rust_binary"] == str(runtime / "code-tools")
        and p["opencode_sha256"] == run.lifecycle.EXPECTED_BINARY_SHA
        and p["configurations"] == configurations(load(paths["template"]))
        and (runtime / "worker/base_worker.py").read_text() == staged_worker()
        and same(load(runtime / "tools-list.json"), reviewed)
        and p["inventory_expectations"] == {t["runtime_image"]: serialized(reviewed) for t in tasks}
        and p["image"] == tasks[0]["runtime_image"],
        "input, release or image catalog drift",
    )
    for task, original in zip(p["tasks"], tasks, strict=True):
        admitted(task)
        grader = str(runtime / (original["id"] + "-grader.py"))
        original["asset_hashes"][grader] = original["grader_sha256"]
        require(
            same(
                task,
                dict(
                    original,
                    admitted_fixture=original["fixture"],
                    grader=grader,
                    fixture=str(path.parent / "fixtures" / original["id"]),
                    timeout_seconds=300,
                    observed_token_budget=150000,
                ),
            ),
            "unbound staged task",
        )
    return p


@contextlib.contextmanager
def guarded(directory):
    done = threading.Event()
    readings = []
    original = run.call
    resources = Resources(directory, original, save)

    def monitor():
        while not done.wait(0.5 if resources.halted.is_set() else 1):
            try:
                if not resources.halted.is_set():
                    readings.append(base.resources(directory.parent))
                    if v2.guard(readings[-6:]):
                        resources.stop("resource guard", resources=readings[-1])
                    resources.check()
            except Exception as error:
                if not resources.halted.is_set():
                    resources.stop("monitor failure", error=type(error).__name__)
            if resources.halted.is_set():
                resources.interrupt()

    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    run.call = resources.call
    try:
        yield resources
    finally:
        done.set()
        thread.join()
        run.call = original
        try:
            resources.cleanup()
        finally:
            save(directory / "resource-monitor.json", readings)


def images(resources, path, tasks):
    rows = []
    try:
        for task in tasks:
            image = task["runtime_image"]
            result = resources.command(["docker", "image", "inspect", "--format", "{{.Id}}", image])
            rows.append(
                dict(
                    task_id=task["id"],
                    expected=image,
                    actual=result["stdout"].strip(),
                    returncode=result["returncode"],
                    timed_out=result.get("timed_out", False),
                )
            )
    finally:
        save(path, rows)
    require(
        len(rows) == 2 and all(succeeded(r) and r["actual"] == r["expected"] for r in rows),
        "image identity mismatch",
    )


def execute(directory, digest, paid, resources):
    path = directory.parent / "freeze/protocol.json"
    protocol = verify(path, digest)
    require(path.parent / "runtime/worker" == Path(protocol["runtime"]["worker"]), "wrong series location")
    tasks = {t["id"]: t for t in protocol["tasks"]}
    name = "none"
    if paid:
        images(resources, directory / "network-images.json", protocol["tasks"])
        network = run.network_module(directory / "network", protocol["image"])
        network.docker = resources.network
        network.start()
        name = load(network.RUN / "network-ownership.json")["network"]
        require(resources.owned[name]["role"] == "network", "network ownership mismatch")
    for attempt in protocol["attempts"]:
        task = tasks[attempt["task_id"]]
        expected = protocol["inventory_expectations"][task["runtime_image"]][attempt["arm"]]
        folder = directory / attempt["id"]
        start = time.monotonic()
        try:
            resources.check()
            verify(path, digest)
            save(directory / (attempt["id"] + "-admit.json"), base.admit(directory.parent))
            images(resources, directory / (attempt["id"] + "-images-before.json"), protocol["tasks"])
            resources.check()
            resources.binding = dict(
                source=run.HERE, image=task["runtime_image"], digest=expected["schema_sha256"]
            )
            result = run.execute(protocol, task, attempt, folder, name, run_model=paid)
            metrics = summarize(folder, expected, task, attempt)
            save(folder / "metrics.json", metrics)
            resources.check()
            require(
                all(result.get(k) is True for k in ("container_cleanup_proven", "state_removed", "operational"))
                and not os.path.lexists(folder / "private-state"),
                "worker or cleanup failure",
            )
            if paid:
                require(metrics["complete"], "missing grade, usage, wire or interval evidence")
            else:
                require(
                    result["no_model_verified"]
                    and metrics["hook_invocations"] == 0
                    and not (folder / "evidence/admission-0.json").exists(),
                    "unexpected preflight activity",
                )
        finally:
            try:
                images(resources, directory / (attempt["id"] + "-images-after.json"), protocol["tasks"])
            finally:
                try:
                    verify(path, digest)
                finally:
                    save(directory / (attempt["id"] + "-clock.json"), {"seconds": time.monotonic() - start})
    verify(path, digest)


def prior(root, digest, controller_digest, expected):
    checks = check_phases(root, digest, controller_digest, expected, expected)
    require(all(row["verified"] for row in checks.values()), "missing, stopped, or changed prerequisite")


def close_report(root, args, expected):
    path = root / "freeze/protocol.json"
    issues = []
    # A missing/damaged protocol must not erase the planned rows or observed costs.
    protocol = {"attempts": schedule([{"id": "behavior-v5-01"}, {"id": "behavior-v5-02"}])}
    current = None
    try:
        current = controller_sha()
        require(current == args.controller_sha256, "controller digest mismatch")
    except INVALID:
        issues.append("controller")
    try:
        require(sha(path) == args.sha256, "protocol digest mismatch")
        candidate = load(path)
        require(candidate["attempts"] == schedule(candidate["tasks"]), "invalid schedule")
        protocol = candidate
        verify(path, args.sha256)
    except INVALID:
        issues.append("protocol or inputs")
    phases = check_phases(root, args.sha256, current, expected)
    report(root, protocol, args.sha256, phases, issues, current, args.controller_sha256)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=(*PHASES, "report"))
    parser.add_argument("--root", type=Path, default=ROOT / "runs/dec12-behavior-v5-runner")
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--controller-sha256")
    for phase in PHASES:
        parser.add_argument(f"--{phase}-sha256")
    parser.add_argument("--run-model", action="store_true")
    args = parser.parse_args()
    require(__debug__ and args.run_model == (args.phase == "launch"), "only approved launch requires --run-model")
    require(args.phase == "report" or args.sha256, "external digest required")
    run.sha = sha
    root = args.root.resolve()
    require(root.parent == ROOT / "runs" and root.name.startswith("dec12-behavior-v5-runner"), "private run root")
    if args.phase == "freeze":
        require(args.inputs, "--inputs required")
        root.mkdir(mode=0o700, exist_ok=True)
    require(root.stat().st_mode & 0o077 == 0, "private 0700 run root required")
    os.umask(0o022)
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        digest = args.sha256
        expected = {p: getattr(args, p + "_sha256") for p in PHASES}
        require(not os.path.lexists(root / "report.json"), "reported series is closed")
        if args.phase == "report":
            close_report(root, args, expected)
            return
        previous = {p: expected[p] for p in PHASES[: PHASES.index(args.phase)]}
        directory = root / args.phase
        directory.mkdir(mode=0o700)
        start = time.monotonic()
        passed = False
        current = None
        try:
            current = controller_sha()
            save(directory / "started.json", {"time_ns": time.time_ns(), "input_sha256": digest})
            save(directory / "resources.json", base.admit(root))
            with guarded(directory) as resources:
                if args.phase == "freeze":
                    digest = freeze(directory, args)
                else:
                    require(args.controller_sha256 == current, "controller digest mismatch")
                    prior(root, digest, current, previous)
                    execute(directory, digest, args.run_model, resources)
            if args.phase == "launch":
                proxy = directory / "network/proxy-evidence/proxy.jsonl"
                require(proxy.is_file() and proxy.stat().st_size, "missing provider proxy evidence")
            prior(root, digest, current, previous)
            require(controller_sha() == current, "controller changed during phase")
            passed = True
        except BaseException as error:
            save(directory / "STOPPED.json", {"reason": type(error).__name__})
            raise
        finally:
            try:
                hashes = evidence(directory)
            except INVALID:
                hashes = None
                if passed:
                    passed = False
                    save(directory / "STOPPED.json", {"reason": "unreadable evidence"})
            receipt = {
                "phase": args.phase,
                "protocol_sha256": digest,
                "controller_sha256": current,
                "prior_phase_sha256": previous,
                "passed": passed,
                "evidence": hashes,
                "seconds": time.monotonic() - start,
            }
            save(directory / "phase.json", receipt)
            print(
                json.dumps(
                    {
                        **{k: receipt[k] for k in ("phase", "protocol_sha256", "controller_sha256", "passed")},
                        "phase_sha256": sha(directory / "phase.json"),
                    }
                ),
                flush=True,
            )
        require(passed, "phase not sealed")


if __name__ == "__main__":
    main()
