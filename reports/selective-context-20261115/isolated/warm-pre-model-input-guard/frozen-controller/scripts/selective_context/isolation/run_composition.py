"""Run a credential-free native composition proof in an offline owned container."""

import argparse
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[3]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--warm", action="store_true")
parser.add_argument("--out", type=Path, required=True)
args = parser.parse_args()
out = args.out.resolve()
assert out.is_relative_to(ROOT / "runs/selective-isolated")
out.mkdir()
out.chmod(0o777)
image = json.loads(
    (ROOT / "reports/selective-context-20261115/isolated/native-runtime.json").read_text()
)["image"]
mounts = [
    (out, "/proof"),
    (ROOT / "scripts/opencode_benchmark/harness", "/harness"),
    (Path("/root/.opencode/bin/opencode"), "/opt/opencode"),
]
cmd = [
    "docker",
    "run",
    "--rm",
    "--network=none",
    "--user",
    "65534:65534",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--env",
    "CAMI_AUTHORED_NATIVE=1",
]
if args.warm:
    (out / "workspace").mkdir()
    (out / "workspace").chmod(0o777)
    os.chown(out / "workspace", 65534, 65534)
    mounts += [
        (out / "workspace", "/workspace"),
        (
            ROOT / "scripts/selective_context/isolation/prove_composition.py",
            "/composition-source.py",
        ),
        (ROOT / "scripts/selective_context/isolation/prove_warm.py", "/prove.py"),
        (ROOT / "runs/selective-isolated/runtime/warm_worker.py", "/warm_worker.py"),
    ]
    cmd += ["--tmpfs", "/state:rw,mode=777"]
else:
    mounts += [(ROOT / "scripts/selective_context/isolation/prove_composition.py", "/prove.py")]
for source, dest in mounts:
    cmd += [
        "--mount",
        f"type=bind,src={source},dst={dest}"
        + (",readonly" if dest not in ["/workspace", "/proof"] else ""),
    ]
cmd += ["--entrypoint", "python", image, "/prove.py"]
(out / "command.json").write_text(json.dumps(cmd, indent=2))
with (out / "host.log").open("x") as log:
    result = subprocess.run(cmd, stdout=log, stderr=log)
print("native composition proof", result.returncode)
raise SystemExit(result.returncode)
