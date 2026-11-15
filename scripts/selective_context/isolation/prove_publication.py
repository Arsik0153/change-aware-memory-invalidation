"""Prove source checkpoints survive the real fail-closed lifecycle publication guard."""

import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
RUN = ROOT / "runs/selective-isolated"
REPORT = ROOT / "reports/selective-context-20261115/isolated"
SPEC = importlib.util.spec_from_file_location(
    "publication_cold_study", Path(__file__).with_name("study.py")
)
study = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(study)


def main():
    target = RUN / "warm-publication-proof"
    target.mkdir()
    work = target / "work"
    work.mkdir()
    fixture = b"def add(a, b):\n    return a + b\n"
    (work / "fixture.py").write_bytes(fixture)
    study.git_initial(work)
    memory = target / "memory"
    memory.mkdir()
    text = (RUN / "runtime/native_worker.py").read_text()
    marker = (
        '        pages, entries = messages_all(server, session["id"], args.message_page_size,\n'
    )
    assert text.count(marker) == 1
    insertion = """        checkpoint = OUT / 'turns/1/querykit.source.txt'
        checkpoint.parent.mkdir(parents=True)
        checkpoint.write_bytes(Path('/workspace/fixture.py').read_bytes())
"""
    worker = RUN / "runtime/publication_worker.py"
    worker.write_text(text.replace(marker, insertion + marker))
    image = study.load(REPORT / "native-runtime.json")["image"]
    command = [
        sys.executable,
        str(ROOT / "scripts/selective_context/isolation/container_session.py"),
        "--isolated-network",
        study.load(RUN / "network-ownership.json")["network"],
        "--native-mode",
        "plain",
        "--native-worker",
        str(worker),
        "--arm",
        "plain",
        "--workspace",
        str(work),
        "--memory-dir",
        str(memory),
        "--state-dir",
        str(target / "state"),
        "--out",
        str(target / "session"),
        "--image",
        image,
        "--cami-source",
        str(RUN / "runtime/source"),
        "--adapter-dir",
        str(RUN / "runtime/adapter"),
        "--runtime-manifest",
        str(RUN / "native-admission/preflight-v10/runtime-identity.json"),
        "--no-model",
        "--timeout-seconds",
        "120",
    ]
    study.save(target / "command.json", command)
    with (target / "host.log").open("x") as log:
        process = subprocess.run(command, stdout=log, stderr=log)
    evidence = target / "session/evidence"
    checkpoint = evidence / "turns/1/querykit.source.txt"
    guard = study.load(target / "session/publication-guard.json")
    usage = study.load(evidence / "usage.json")
    observed = usage["session_tokens"]
    passed = (
        process.returncode == 0
        and guard["status"] == "passed"
        and checkpoint.read_bytes() == fixture
        and not any(observed[k] for k in ["input", "output", "reasoning"])
        and not any(observed["cache"].values())
    )
    result = {
        "passed": passed,
        "real_model_calls": 0,
        "real_credentials_read": False,
        "returncode": process.returncode,
        "source_sha256": hashlib.sha256(fixture).hexdigest(),
        "checkpoint_sha256": study.sha(checkpoint),
        "publication_status": guard["status"],
        "secret_bodies_exported": guard["secret_bodies_exported"],
        "scope": "Actual isolated native lifecycle and its fail-closed publication guard, source bytes preserved as .source.txt.",
    }
    study.save(target / "result.json", result)
    print(json.dumps(result))
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
