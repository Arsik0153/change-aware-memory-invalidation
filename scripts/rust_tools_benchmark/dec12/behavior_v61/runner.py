"""One prospective V6.1 development pilot. No retries or historical execution."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "behavior_v5")]
from behavior_v5 import runner as v5  # noqa: E402
from grading import check_grade  # noqa: E402
from integrity import INVALID, PHASES, check_phases, evidence, load, require, same, sha  # noqa: E402
from summary import report, summarize  # noqa: E402

import contract  # noqa: E402
import intake  # noqa: E402
import receipts  # noqa: E402

run, base, save = v5.run, v5.base, v5.save
ROOT = run.ROOT / "runs/dec12-behavior-v61-runner"
README = v5.README.parent.parent / "behavior-v61/README.md"
MODEL = dict(providerID="openai", id="gpt-6.1-sol", variant="high")
CONFIGS = dict(
    native="bce4e7fafa1b9683102ecec8e823ce039ce5b2cbae20b80c816db2385d74cfe0",
    rust="9d49befa0e4d9b571c8890387d9f257098e692bb274b95826c7c4d1973b2440e",
)


def controller():
    original = v5.controller()
    require(
        run.json_sha(original) == "015b51593f598638f9a51240ae8600f5d516631b694f3cce455e88845904f0ba",
        "historical dependencies changed",
    )
    files = [
        README,
        run.ROOT / "docs/rust_tools_v61_release_2026-12-12_ru.md",
        *HERE.glob("*.py"),
        *(v5.README.parent / name for name in ("execution.md", "preflight.md")),
    ]
    return {**original, **{str(p): sha(p) for p in files}}


def controller_sha():
    return run.json_sha(controller())


def staged_worker():
    source = v5.staged_worker()
    marker = "        write('binding.json', existing.public(created))"
    require(source.count(marker) == 1, "worker startup boundary changed")
    return source.replace(
        marker,
        marker
        + """
        try:
            os.lstat('/workspace/.pytest-tmp')
        except FileNotFoundError:
            write('scratch-start.json', {'absent': True})
        else:
            raise ValueError('scratch already present')""",
    )


def stage_runtime(directory, binary_source, expected_digest, reviewed):
    runtime = directory / "runtime"
    worker = runtime / "worker"
    worker.mkdir(parents=True)
    adapter = runtime / "task-env-plugin"
    require(sha(v5.ADAPTER / "runtime-manifest.json") == v5.ADAPTER_MANIFEST, "adapter manifest drift")
    shutil.copytree(v5.ADAPTER, adapter, symlinks=True)
    files = load(adapter / "runtime-manifest.json")["files"]
    require(
        v5.pins(adapter)
        == {str(adapter / k): v for k, v in {**files, "runtime-manifest.json": v5.ADAPTER_MANIFEST}.items()},
        "unexpected adapter contents",
    )
    (adapter / "wire_counter.py").rename(adapter / "base_counter.py")
    shutil.copyfile(HERE / "wire.py", adapter / "wire_counter.py")
    shutil.copyfile(HERE.parent / "private_worker.py", worker / "worker.py")
    (worker / "base_worker.py").write_text(staged_worker())
    start = time.monotonic()
    binary = runtime / "code-tools"
    shutil.copyfile(binary_source, binary)
    binary.chmod(0o555)
    require(sha(binary) == expected_digest, "binary changed during copy")
    v5.catalogs(binary, runtime, "fast", reviewed)
    save(directory / "rust-setup.json", {"seconds": time.monotonic() - start})


def protocol(directory, inputs, digest, created_ns, *, stage=False):
    def retain_costs(rows):
        save(directory / "prior-costs.json", rows)

    paths, assets, costs, tasks, reviewed = contract.inputs(
        inputs, digest, run.real_cases, controller_sha(), ROOT, retain_costs=retain_costs if stage else None
    )
    configs = v5.configurations(load(paths["template"]))
    require({k: run.json_sha(v) for k, v in configs.items()} == CONFIGS, "configuration drift")
    expected = v5.serialized(reviewed)
    runtime = directory / "runtime"
    binary = runtime / "code-tools"
    if stage:
        stage_runtime(directory, paths["binary"], assets[str(paths["binary"])], reviewed)
    require(
        same(costs, load(directory / "prior-costs.json"))
        and sha(binary) == assets[str(paths["binary"])]
        and (runtime / "worker/base_worker.py").read_text() == staged_worker()
        and sha(runtime / "task-env-plugin/wire_counter.py") == sha(HERE / "wire.py")
        and same(load(runtime / "tools-list.json"), reviewed),
        "runtime or costs drift",
    )
    for task in tasks:
        v5.admitted(task)
        require(not task["symlinks"], "unexpected source links")
        task.update(timeout_seconds=300, observed_token_budget=150000)
        if stage:
            v5.stage_task(directory, task)
        else:
            grader = str(runtime / (task["id"] + "-grader.py"))
            task["asset_hashes"][grader] = task["grader_sha256"]
            task.update(
                admitted_fixture=task["fixture"], fixture=str(directory / "fixtures" / task["id"]), grader=grader
            )
    return dict(
        schema="cami-dec12-behavior-v61/1",
        created_ns=created_ns,
        model=MODEL,
        tasks=tasks,
        attempts=v5.schedule(tasks),
        image=tasks[0]["runtime_image"],
        timeout_seconds=300,
        observed_token_budget=150000,
        repetitions=1,
        workers=1,
        rust_binary=str(binary),
        rust_sha256=sha(binary),
        opencode_binary=str(run.lifecycle.BINARY),
        opencode_sha256=run.lifecycle.EXPECTED_BINARY_SHA,
        configurations=configs,
        candidate_profile="replacement",
        rust_profile="fast",
        inventory_expectations={t["runtime_image"]: expected for t in tasks},
        runtime=dict(capture_adapter=str(runtime / "task-env-plugin"), worker=str(runtime / "worker")),
        source_pins=run.source_pins(),
        controller=controller(),
        runtime_pins=v5.pins(runtime),
        inputs=str(inputs),
        inputs_sha256=digest,
        assets=assets,
        prior_costs=costs,
        protocol_rules_sha256=sha(README),
        paid_execution_authorized=False,
    )


def verify(path, digest):
    require(sha(path) == digest and __debug__, "external seal mismatch or assertions off")
    p = run.verify(path)
    require(
        same(p, protocol(path.parent, Path(p["inputs"]), p["inputs_sha256"], p["created_ns"])),
        "frozen protocol changed",
    )
    return p


def freeze(directory, args, resources):
    p = protocol(directory, args.inputs, args.sha256, time.time_ns(), stage=True)
    path = directory / "protocol.json"
    save(path, p)
    digest = sha(path)
    save(directory / "seal.json", {"sha256": digest})
    verify(path, digest)
    # Independent offline intake admission. No submitted V5 workspace or answer.
    v5.images(resources, directory / "control-images.json", p["tasks"])
    for task in p["tasks"]:
        resources.binding = dict(image=task["runtime_image"])
        for role, field in v5.admission.ROLES.items():
            resources.check()
            folder = directory / "controls" / task["id"] / role
            folder.mkdir(parents=True)
            save(folder / "resources.json", base.admit(directory.parent))
            case = Path(task[field]["path"]).parent
            source = Path(task["fixture"]) if role == "base" else case / "source"
            inventory = load(case / "submission-inventory.json")["inventory"]
            save(folder / "startup.json", intake.startup(task, source, inventory))
            verdict = intake.grade(
                run.real_cases,
                task,
                source,
                load(case / "answers.json"),
                folder,
                resources.call,
                save,
                control=inventory,
            )
            save(folder / "verdict.json", verdict)
            check_control(folder, task, role, case)
    verify(path, digest)
    return digest


def check_control(folder, task, role, case):
    verdict = load(folder / "verdict.json")
    require(
        check_grade(folder, task, verdict) is (role == "reference")
        and load(folder / "intake.json")["accepted"] is True
        and same(load(folder / "submission-inventory.json"), load(case / "submission-inventory.json"))
        and same(load(folder / "grade-result.json")["failures"], load(case / "grade-result.json")["failures"])
        and same(
            verdict["candidate_test_changes"], load(case / "receipt.json")["verdict"]["candidate_test_changes"]
        ),
        "offline intake control changed",
    )


def attempt_run(p, task, attempt, folder, network, paid):
    # Scoped callbacks for the legacy serial executor. Only the stopped-writer
    # grading path may enter intake. Neither callback changes a mounted file.
    original_call, original_grade = run.call, run.grade

    def call(argv, **kwargs):
        if argv[:2] == ["docker", "run"] and "cami.rust.dev.owned=true" in argv:
            save(folder / "startup.json", intake.startup(task, folder / "workspace", task["fixture_inventory"]))
        return original_call(argv, **kwargs)

    def grade(protocol, candidate, workspace, answers, directory):
        require(candidate is task and directory == folder and workspace == folder / "workspace", "wrong intake")
        return intake.grade(run.real_cases, task, workspace, answers, folder, original_call, save)

    run.call, run.grade = call, grade
    try:
        result = run.execute(p, task, attempt, folder, network, run_model=paid)
        if paid and result["container_cleanup_proven"] and not (folder / "intake.json").exists():
            intake.retain(folder / "workspace", folder, save)
        return result
    finally:
        run.call, run.grade = original_call, original_grade


def execute(directory, digest, paid, resources):
    path = directory.parent / "freeze/protocol.json"
    p = verify(path, digest)
    tasks = {t["id"]: t for t in p["tasks"]}
    name = "none"
    if paid:
        v5.images(resources, directory / "network-images.json", p["tasks"])
        network = run.network_module(directory / "network", p["image"])
        network.docker = resources.network
        network.start()
        name = load(network.RUN / "network-ownership.json")["network"]
        require(resources.owned[name]["role"] == "network", "network ownership mismatch")
    sessions, contexts = set(), {}
    for attempt in p["attempts"]:
        task = tasks[attempt["task_id"]]
        expected = p["inventory_expectations"][task["runtime_image"]][attempt["arm"]]
        folder = directory / attempt["id"]
        start = time.monotonic()
        try:
            resources.check()
            verify(path, digest)
            save(directory / (attempt["id"] + "-admit.json"), base.admit(directory.parent))
            v5.images(resources, directory / (attempt["id"] + "-images-before.json"), p["tasks"])
            resources.check()
            resources.binding = dict(
                source=run.HERE, image=task["runtime_image"], digest=expected["schema_sha256"]
            )
            attempt_run(p, task, attempt, folder, name, paid)
            metrics = summarize(folder, expected, task, attempt)
            save(folder / "metrics.json", metrics)
            resources.check()
            receipts.validate(folder, attempt, task, metrics, MODEL, paid, sessions, contexts)
        finally:
            try:
                v5.images(resources, directory / (attempt["id"] + "-images-after.json"), p["tasks"])
            finally:
                try:
                    verify(path, digest)
                finally:
                    save(directory / (attempt["id"] + "-clock.json"), {"seconds": time.monotonic() - start})
    verify(path, digest)


def prior(root, digest, current, previous):
    v5.prior(root, digest, current, previous)
    if "freeze" in previous:
        p = verify(root / "freeze/protocol.json", digest)
        for task in p["tasks"]:
            for role, field in v5.admission.ROLES.items():
                check_control(
                    root / "freeze/controls" / task["id"] / role, task, role, Path(task[field]["path"]).parent
                )
        if "preflight" in previous:
            receipts.four(root / "preflight", p, False)


def close_report(root, args, expected):
    path = root / "freeze/protocol.json"
    issues = []
    p = {"attempts": v5.schedule([{"id": "behavior-v5-01"}, {"id": "behavior-v5-02"}])}
    current = None
    try:
        current = controller_sha()
        require(current == args.controller_sha256, "controller digest mismatch")
    except INVALID:
        issues.append("controller")
    try:
        require(sha(path) == args.sha256, "protocol digest mismatch")
        candidate = load(path)
        require(candidate["attempts"] == v5.schedule(candidate["tasks"]), "invalid schedule")
        p = candidate
        verify(path, args.sha256)
    except INVALID:
        issues.append("protocol or inputs")
    phases = check_phases(root, args.sha256, current, expected)
    for name in ("preflight", "launch"):
        if phases[name]["verified"]:
            try:
                receipts.four(root / name, p, name == "launch")
            except INVALID:
                phases[name]["verified"] = False
                phases[name]["issues"].append("individual session receipts")
    report(root, p, args.sha256, phases, issues, current, args.controller_sha256)


def resources(folder):
    # controlled.resources uses is_file/stat on mutable candidate paths.
    # Preserve all its telemetry but count links by lstat, never by target.
    def size(fd):
        total = 0
        with os.scandir(fd) as entries:
            for entry in entries:
                try:
                    info = entry.stat(follow_symlinks=False)
                    if entry.is_dir(follow_symlinks=False):
                        child = os.open(entry.name, intake.DIRECTORY, dir_fd=fd)
                        try:
                            total += size(child)
                        finally:
                            os.close(child)
                    else:
                        total += info.st_size
                except FileNotFoundError:
                    continue  # transient files during checkout, Git, tests and cleanup
        return total

    mem = {
        line.split(":")[0]: int(line.split()[1]) * 1024
        for line in Path("/proc/meminfo").read_text().splitlines()
        if line.startswith(("MemAvailable:", "SwapFree:"))
    }
    swap = sum(
        int(line.split()[1])
        for line in Path("/proc/vmstat").read_text().splitlines()
        if line.startswith(("pswpin ", "pswpout "))
    )
    fd = os.open(folder, intake.DIRECTORY)
    try:
        return dict(
            mem,
            free_disk_bytes=shutil.disk_usage(folder).free,
            monotonic_ns=time.monotonic_ns(),
            swap_io_bytes=swap * os.sysconf("SC_PAGE_SIZE"),
            evidence_bytes=size(fd),
            loadavg=os.getloadavg(),
        )
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=(*PHASES, "report", "controller"))
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--controller-sha256")
    for phase in PHASES:
        parser.add_argument(f"--{phase}-sha256")
    parser.add_argument("--run-model", action="store_true")
    args = parser.parse_args()
    require(__debug__ and args.run_model == (args.phase == "launch"), "only approved launch requires --run-model")
    require(args.phase in ("report", "controller") or args.sha256, "external digest required")
    if args.phase == "controller":
        print(controller_sha())
        return
    run.sha = sha
    base.BASE_RESOURCES = resources
    root = args.root.resolve()
    require(root == args.root == ROOT, "private run root")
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
            with v5.guarded(directory) as owned:
                if args.phase == "freeze":
                    digest = freeze(directory, args, owned)
                else:
                    require(args.controller_sha256 == current, "controller digest mismatch")
                    prior(root, digest, current, previous)
                    execute(directory, digest, args.run_model, owned)
                    receipts.four(directory, load(root / "freeze/protocol.json"), args.run_model)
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
