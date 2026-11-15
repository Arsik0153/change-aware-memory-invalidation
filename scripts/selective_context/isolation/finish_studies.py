"""Continue sealed studies in order; never tune, replace failures or overlap model runs."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = Path(__file__).resolve().parent
REPORT = ROOT / "reports/selective-context-20261115/isolated"
RUN = ROOT / "runs/selective-isolated"


def execute(name, *arguments):
    subprocess.run([sys.executable, str(SCRIPTS / name), *arguments], check=True, cwd=ROOT)


def prepare_final():
    protocol = json.loads((REPORT / "development-v2/protocol.json").read_text())
    while True:
        count = sum(
            (RUN / "development-v2/attempts" / a["id"] / "timing.json").exists()
            for a in protocol["attempts"]
        )
        print(
            json.dumps(
                {
                    "phase": "development-v2",
                    "completed": count,
                    "scheduled": len(protocol["attempts"]),
                }
            ),
            flush=True,
        )
        if count == len(protocol["attempts"]):
            break
        assert not (REPORT / "development-v2/STOP_AFTER_ATTEMPT").exists(), (
            "Explicit development stop marker"
        )
        time.sleep(30)
    execute("analyze.py", "--phase", "development-v2")
    execute("audit_native.py", "--phase", "development-v2")
    decision = json.loads((REPORT / "development-v2/decision.json").read_text())
    execute("reclaim_owned_build_cache.py")
    execute(
        "study.py",
        "freeze",
        "--phase",
        "final",
        "--manifest",
        str(REPORT / "task-manifest.json"),
        "--runtime-identity",
        str(RUN / "native-admission/preflight-v10/runtime-identity.json"),
        "--image",
        protocol["image"],
        "--candidate",
        decision["candidate"],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--controller-amendment", type=Path)
    args = parser.parse_args()
    if args.controller_amendment is None:
        prepare_final()
    extra = (
        ["--controller-amendment", str(args.controller_amendment)]
        if args.controller_amendment
        else []
    )
    execute("study.py", "run", "--phase", "final", *extra)
    execute("analyze.py", "--phase", "final")
    execute("audit_native.py", "--phase", "final")
    execute("warm_study.py", "run")
    execute("warm_study.py", "analyze")
    execute("audit_native.py", "--phase", "warm")
    execute("accounting.py")
    print("ALL_SEALED_STUDIES_COMPLETED", flush=True)


if __name__ == "__main__":
    main()
