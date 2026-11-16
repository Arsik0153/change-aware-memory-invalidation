"""Archive allowlisted source, published evidence and fixtures; never private runtime state."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[3]
REPORT = ROOT / "reports/selective-context-20261115"
SKIP = {".git", "__pycache__", ".pytest_cache", "node_modules", ".venv"}
TOP = {
    "start.json", "result.json", "timing.json", "command.json", "host.log",
    "context.jsonl", "wire.json", "cli.stdout.txt", "cli.stderr.txt",
    "service-readiness.json", "configuration-premise.json", "plugin-admission.json",
}


def files(folder):
    if not folder.is_dir() or folder.is_symlink():
        return
    for parent, dirs, names in os.walk(folder, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not (Path(parent) / d).is_symlink())
        for name in sorted(names):
            path = Path(parent) / name
            if path.is_file() and not path.is_symlink():
                yield path


def selected():
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    prefixes = ("src/", "integrations/", "scripts/selective_context/", "tests/",
                "scripts/opencode_benchmark/harness/")
    for name in tracked:
        if name.startswith(prefixes) or name in {"pyproject.toml", "uv.lock", "README.md", "AGENTS.md"}:
            path = ROOT / name
            if path.is_file() and not path.is_symlink():
                yield path
    yield from files(ROOT / "scripts/selective_context")
    yield from files(REPORT)
    run = ROOT / "runs/selective-isolated"
    for name in ["runtime", "admission", "warm-fixture", "warm-admission", "proxy-evidence"]:
        yield from files(run / name)
    yield run / "network-ownership.json"
    # Traverse only published session evidence and explicitly named products.
    # Private state, credential databases, caches and service homes are not selected.
    for parent, dirs, names in os.walk(run, followlinks=False):
        dirs[:] = [d for d in dirs if d not in SKIP and not (Path(parent) / d).is_symlink()]
        directory = Path(parent)
        for name in names:
            if name in TOP:
                yield directory / name
        if directory.name == "session":
            yield from files(directory / "evidence")
            dirs[:] = []
        elif directory.name in {"work", "workspace", "grade"}:
            yield from files(directory)
            dirs[:] = []
        elif directory.name in {"memory", "state", "profiles", "recorder", "task-memory", "journals"}:
            dirs[:] = []
    # Earlier journals use events.sqlite, a CAMI event log, not a credential DB.
    for name in ["selective-context-pilot", "selective-final"]:
        old = ROOT / "runs" / name
        for parent, dirs, names in os.walk(old, followlinks=False):
            dirs[:] = [d for d in dirs if d not in SKIP | {"memory", "testenv"}
                       and not (Path(parent) / d).is_symlink()]
            directory = Path(parent)
            for item in names:
                if item in TOP | {"events.sqlite", "events.sqlite-wal", "events.sqlite-shm",
                                  "context.txt", "summary.json", "task.txt"}:
                    yield directory / item
            if directory.name in {"work", "plain-work", "selective-work", "admission", "grade"}:
                yield from files(directory)
                dirs[:] = []


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def normalize(info):
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.mode = 0o644
    return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    assert out.parent == ROOT / "output" and not out.exists()
    paths = sorted({p for p in selected() if p.is_file() and not p.is_symlink()})
    # This receipt describes the artifact and cannot be included in its own hash.
    paths = [p for p in paths if p not in {
        REPORT / "isolated/delivery-archive.json", REPORT / "isolated/evidence-files.json"
    }]
    for path in paths:
        assert path.name not in {"auth.json", "service.json", "credentials.json", "opencode.db"}, path
        assert path.suffix not in {".db", ".sqlite", ".sqlite3"} or path.name == "events.sqlite", path
    index = [{"path": str(p.relative_to(ROOT)), "bytes": p.stat().st_size, "sha256": digest(p)}
             for p in paths]
    manifest = REPORT / "isolated/evidence-files.json"
    manifest.write_text(json.dumps({"schema": "cami-evidence-files/1", "files": index,
        "scope": "Regular allowlisted files only; symlinks not followed or archived. Private state and credential stores excluded."}, indent=2) + "\n")
    paths = sorted(set(paths) | {manifest})
    temporary = out.with_suffix(out.suffix + ".partial")
    with tarfile.open(temporary, "w:gz", compresslevel=6, dereference=False) as archive:
        for path in paths:
            assert not path.is_symlink()
            archive.add(path, arcname=str(path.relative_to(ROOT)), recursive=False, filter=normalize)
    temporary.replace(out)
    receipt = {"archive": str(out.relative_to(ROOT)), "bytes": out.stat().st_size,
               "sha256": digest(out), "files": len(paths), "index": str(manifest.relative_to(ROOT)),
               "credential_state_included": False, "docker_images_embedded": False,
               "limits": "Images and pinned OpenCode binary remain on the originating host; identities, wheels, sources and Dockerfiles are included."}
    (REPORT / "isolated/delivery-archive.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
