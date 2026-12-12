"""One prospective four-session V8B pilot, using the sealed V6.1 executor."""

import importlib.util
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
LEGACY = HERE.parent / "behavior_v61"
sys.path[:0] = [str(HERE.parent), str(LEGACY)]


# Private instance only. Keep the legacy module's own filenames for pinning and
# staging. Install the V8B entry points below without changing any source text.
def private(name, path):
    spec = importlib.util.spec_from_file_location("_v8_" + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


engine = private("engine", LEGACY / "runner.py")

from behavior_v8 import handoff, isolation  # noqa: E402
from integrity import INVALID, check_phases, load, require, same, sha  # noqa: E402

ROOT = engine.run.ROOT / "runs/dec12-behavior-v8b-runner"
LEGACY_REPORTS = engine.README.parent
README = LEGACY_REPORTS.parent / "behavior-v8/README.md"
legacy_controller = engine.controller
legacy_protocol = engine.protocol
legacy_freeze = engine.freeze


def controller():
    pins = legacy_controller()
    require(
        engine.run.json_sha(pins)
        == "35e824bd594d017756ce6639f0a97d2b3658ea2b180e7b7c56a22264042aafa0",
        "V6.1 dependencies changed",
    )
    for name, digest in handoff.HISTORY.items():
        path = LEGACY_REPORTS / name
        require(sha(path) == digest, "historical clocks changed")
        pins[str(path)] = digest
    for path in [README, LEGACY_REPORTS / "runner-review.md", *HERE.glob("*.py")]:
        pins[str(path)] = sha(path)
    sources = {engine.run.ROOT / name for name in pins}
    for module in list(sys.modules.values()):
        origin = getattr(module, "__file__", None)
        if origin and Path(origin).is_relative_to(engine.run.ROOT / "scripts"):
            require(Path(origin) in sources, "unsealed imported benchmark dependency")
    return pins


def protocol(directory, inputs, digest, created_ns, *, stage=False):
    p = legacy_protocol(directory, inputs, digest, created_ns, stage=stage)
    p.update(schema="cami-dec12-behavior-v8b/1", protocol_rules_sha256=sha(README))
    # Verify the staged entry points against sources even on the first seal.
    runtime = directory / "runtime"
    worker = runtime / "worker"
    adapter = runtime / "task-env-plugin"
    manifest = adapter / "runtime-manifest.json"
    require(sha(manifest) == engine.v5.ADAPTER_MANIFEST, "adapter manifest drift")
    files = load(manifest)["files"]
    files["base_counter.py"] = files.pop("wire_counter.py")
    files["wire_counter.py"] = sha(LEGACY / "wire.py")
    files[manifest.name] = engine.v5.ADAPTER_MANIFEST
    require(
        engine.v5.pins(adapter) == {str(adapter / name): pin for name, pin in files.items()}
        and engine.v5.pins(worker)
        == {
            str(worker / "worker.py"): sha(HERE.parent / "private_worker.py"),
            str(worker / "base_worker.py"): engine.run.real_cases.sha_bytes(
                engine.staged_worker().encode()
            ),
        },
        "unbound staged source",
    )
    return p


def freeze(directory, args, resources):
    require(
        not any(os.path.lexists(directory.parent / name) for name in ("preflight", "launch")),
        "series already attempted",
    )
    return legacy_freeze(directory, args, resources)


def close_report(root, args, expected):
    # Preserve the four V8B slots even after an incomplete or damaged freeze.
    planned = engine.v5.schedule([{"id": key} for key in handoff.IDS])
    p = {"attempts": planned}
    issues = []
    current = None
    try:
        current = engine.controller_sha()
        require(current == args.controller_sha256, "controller digest mismatch")
    except INVALID:
        issues.append("controller")
    path = root / "freeze/protocol.json"
    try:
        require(sha(path) == args.sha256, "protocol digest mismatch")
        candidate = load(path)
        require(same(candidate["attempts"], planned), "invalid schedule")
        p = candidate
        engine.verify(path, args.sha256)
    except INVALID:
        issues.append("protocol or inputs")
    phases = check_phases(root, args.sha256, current, expected)
    for name, phase in phases.items():
        if phase["verified"]:
            try:
                if name == "freeze":
                    for task in p["tasks"]:
                        for role, field in engine.v5.admission.ROLES.items():
                            case = Path(task[field]["path"]).parent
                            engine.check_control(
                                root / "freeze/controls" / task["id"] / role, task, role, case
                            )
                else:
                    engine.receipts.four(root / name, p, name == "launch")
            except INVALID:
                phase["verified"] = False
                phase["issues"].append("individual controls or session receipts")
    engine.report(root, p, args.sha256, phases, issues, current, args.controller_sha256)


# Keep V8B checks on the live callbacks, four-receipt replay and final report.
# No mutations of the shared historical intake, grading or summary modules.
engine.intake = private("intake", LEGACY / "intake.py")
engine.intake.same = isolation.intake_same
engine.intake.grade = isolation.guarded_grade(engine.intake.grade)
summary = private("summary", HERE.parent / "behavior_v5/summary.py")
summary.outcome = isolation.outcome
engine.receipts = private("receipts", LEGACY / "receipts.py")
engine.receipts.summarize = engine.summarize = summary.summarize
engine.report = summary.report
engine.__doc__ = __doc__
engine.ROOT = ROOT
engine.contract = handoff
engine.controller = controller
engine.protocol = protocol
engine.freeze = freeze
engine.check_control = handoff.check_control
engine.close_report = close_report

if __name__ == "__main__":
    engine.main()
