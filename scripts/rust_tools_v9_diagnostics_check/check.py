"""Stage only the required files and run the offline V9 correctness check."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
COMMIT = "102d4db8da3ae78219e9443b1fe377b36c51807a"
IMAGE = "cami-rust-tools-dev:20261209"


def stage(dest):
    files = {
        "opencode": Path("/root/.opencode/bin/opencode"),
        "cami-code-tools": ROOT / "rust/code-tools/target/release/cami-code-tools",
        "container_common.py": ROOT / "scripts/opencode_benchmark/harness/container_common.py",
        "prove_composition.py": ROOT / "scripts/selective_context/isolation/prove_composition.py",
        "fast.json": ROOT / "integrations/opencode/rust-tools.fast.config.template.json",
        "inside.py": HERE / "inside.py",
        "failure.py": HERE / "failure.py",
    }
    for name, path in files.items():
        shutil.copyfile(path, dest / name)
        (dest / name).chmod(0o555 if "." not in name else 0o444)
    plugin = dest / "v9"
    plugin.mkdir()
    for name in ("package.json", "plugin.js", "frames.js"):
        source = f"{COMMIT}:integrations/opencode/diagnostic_frames_plugin/{name}"
        (plugin / name).write_bytes(subprocess.check_output(["git", "show", source], cwd=ROOT))

    # The clean Python 3.12 dev image has no pytest. Copy just pure Python dependencies.
    packages = ROOT / ".venv/lib/python3.12/site-packages"
    (dest / "python").mkdir()
    shutil.copyfile(packages / "py.py", dest / "python/py.py")
    for name in ("pytest", "_pytest", "pluggy", "iniconfig", "packaging", "pygments"):
        for path in (packages / name).rglob("*.py"):
            target = dest / "python" / path.relative_to(packages)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        if not (dest / "python" / name / "__init__.py").is_file():
            raise FileNotFoundError(packages / name)
    # The outer temporary directory stays private on the host.
    for path in [dest, *dest.rglob("*")]:
        if path.is_dir():
            path.chmod(0o755)
        elif not path.stat().st_mode & 0o111:
            path.chmod(0o444)


def main():
    if sys.argv[1:]:
        raise SystemExit("usage: python3 -IB scripts/rust_tools_v9_diagnostics_check/check.py")
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        dest = Path(tmp) / "opt"
        dest.mkdir()
        stage(dest)
        subprocess.run([
            "docker", "--host=unix:///var/run/docker.sock", "--config", tmp, "run",
            "--rm", "--pull=never", "--network=none", "--read-only",
            "--user=65534:65534", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--cpus=1", "--memory=1200m", "--pids-limit=128", "--workdir=/tmp",
            "--tmpfs=/tmp:rw,nosuid,nodev,size=256m,mode=1777",
            "--mount", f"type=bind,src={dest},dst=/opt,readonly",
            "--entrypoint=/usr/local/bin/python", IMAGE, "-IB", "/opt/inside.py",
        ], check=True, timeout=150, env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": tmp})


if __name__ == "__main__":
    main()
