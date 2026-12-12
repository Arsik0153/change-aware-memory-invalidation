"""One offline V8B inventory. Run with python3 -I -B. No archive imports."""
from datetime import datetime, timezone
from hashlib import sha1, sha256
from itertools import combinations
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "runs/dec12-behavior-v8b-eligibility"
V5 = ROOT / "runs/dec12-behavior-v5-admission"
V8 = ROOT / "runs/dec12-behavior-v8-admission"
EARLY = ROOT / "experiments/real-code-development-20261209-v1"
LATE = ROOT / "experiments/rust-tools-diverse-hour-20261211"
RELEASE = "5d722632a58aa46941d531059e0150909b935d0266812a1198dfc808c44567d3"
RULE = "d552c7fb0ba562dc2d04aacdd42b2a90699bdb98daa36eb726dd8d7817333b56"
LIMIT = 64 * 1024**2
FORBIDDEN = {"agents.md", "claude.md", ".opencode", "opencode.json", "opencode.jsonc",
             ".git", ".hg", ".svn", ".bzr"}
CONFIG = {"pytest.ini", ".pytest.ini", "setup.cfg", "tox.ini", "pyproject.toml", "conftest.py"}


def resources():
    free = int(next(s.split()[1] for s in Path("/proc/meminfo").read_text().splitlines()
                    if s.startswith("MemAvailable:"))) * 1024
    disk = shutil.disk_usage(OUT).free
    if free < 768 * 1024**2 or disk < 5 * 1024**3:
        raise RuntimeError("resource floor")
    return [free, disk]


def pinned(path, digest):
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError("metadata drift")
    return data


def population(provenance):
    pins = {ROOT / name: digest for name, digest in provenance["inputs"].items()}
    for path, digest in pins.items():
        pinned(path, digest)

    def metadata(path):
        return json.loads(pinned(path, pins[path]))

    rows = []
    for repo, item in metadata(EARLY / "manifest.json")["repositories"].items():
        pin = item["source_inventory"]
        path = Path(pin["path"])
        export = metadata(path)
        assert pins[path] == pin["sha256"]
        for field in ("fixture", "base_tree", "symlinks"):
            assert export[field] == item[field]
        assert export["base_commit"] == item["commit"] and export["repository"] == item["path"]
        rows.append(("09", repo, export, item["source_prefix"], item["runtime_image"]))

    image = metadata(LATE / "runtime-images.json")["image"]
    for folder in (LATE / "author-a", LATE / "author-b"):
        tasks = metadata(folder / "tasks.json")
        if folder.name == "author-a":
            exports = metadata(folder / "exports.json")
        else:
            exports = {p.name.removesuffix("-export.json"): metadata(p)
                       for p in folder.glob("*-export.json")}
        assert set(exports) == {t["repository"] for t in tasks}
        for repo, export in exports.items():
            same = [t for t in tasks if t["repository"] == repo]
            assert all(t["export"] == export for t in same)
            prefix, = {t["source_prefix"] for t in same}
            rows.append(("11", repo, export, prefix, image))
    return rows


def git_tree(export):
    repo = Path(export["repository"])
    commit = export["base_commit"]
    assert re.fullmatch("[a-f0-9]{40}", commit) and repo.resolve(strict=True) == repo
    env = dict(PATH="/usr/bin:/bin", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
               GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0",
               GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1")

    def git(*args):
        return subprocess.check_output(["git", "--no-pager", "-C", repo, *args], env=env, timeout=30)

    tree = git("rev-parse", "--verify", commit + "^{tree}").decode().strip()
    blobs = {}
    for entry in git("ls-tree", "-rz", "--full-tree", tree).split(b"\0"):
        if entry:
            header, name = entry.split(b"\t", 1)
            mode, kind, oid = header.decode().split()
            blobs[os.fsdecode(name)] = [mode, kind, oid]
    return tree, blobs


def inventory(folder):
    assert folder.resolve(strict=True) == folder and folder.is_dir()
    files, blobs, unsafe, links = {}, {}, [], {}
    directories = set()

    def fail(error):
        raise error

    for base, dirs, names in os.walk(folder, onerror=fail, followlinks=False):
        for part in sorted(dirs + names):
            path = Path(base) / part
            rel = path.relative_to(folder).as_posix()
            info = path.lstat()
            if part.lower() in FORBIDDEN or "\\" in part:
                unsafe.append(rel)
            if stat.S_ISDIR(info.st_mode):
                directories.add(rel)
                continue
            if stat.S_ISLNK(info.st_mode):
                target = links[rel] = os.readlink(path)
                data = os.fsencode(target)
                files[rel] = dict(mode="120000", target=target, sha256=sha256(data).hexdigest())
                digest = sha1(b"blob %d\0" % len(data) + data)
            elif stat.S_ISREG(info.st_mode):
                if info.st_nlink != 1:
                    unsafe.append(rel)
                digest, checksum = sha1(b"blob %d\0" % info.st_size), sha256()
                with path.open("rb") as stream:
                    for block in iter(lambda: stream.read(131072), b""):
                        digest.update(block)
                        checksum.update(block)
                mode = "100755" if info.st_mode & 0o111 else "100644"
                files[rel] = dict(mode=mode, bytes=info.st_size, sha256=checksum.hexdigest())
            else:
                unsafe.append(rel)
                continue
            blobs[rel] = [files[rel]["mode"], "blob", digest.hexdigest()]
    return files, blobs, directories, links, sorted(unsafe)


def test_module(path):
    name = path.name
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def inspect_row(row, previous, stopped):
    batch, repo, export, prefix, image = row
    key = [batch, repo, export["base_commit"], export["fixture"]]
    tree, expected = git_tree(export)
    files, actual, dirs, links, unsafe = inventory(Path(export["fixture"]))
    assert re.fullmatch("sha256:[a-f0-9]{64}", image)
    proc = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", image],
                          env={"PATH": "/usr/bin:/bin", "DOCKER_HOST": "unix:///var/run/docker.sock",
                               "DOCKER_CONFIG": "/dev/null"}, capture_output=True, timeout=30)
    observed = proc.stdout.decode().strip()
    package = Path(prefix)
    inside = [Path(n) for n in files if Path(n).is_relative_to(package)]
    sources = [str(p) for p in inside if p.suffix == ".py" and files[str(p)].get("bytes")]
    protected = [n for n in files if Path(n).name in CONFIG or test_module(Path(n))
                 or {"tests", "test", "fixtures", "fixture"}.intersection(Path(n).parts)]
    tests = [n for n in protected if n.startswith("tests/") and test_module(Path(n))
             and files[n].get("bytes")]
    configs = [n for n in protected if Path(n).name in CONFIG]
    overlap = [n for n in protected if Path(n).is_relative_to(package)]
    poison = "tests/conftest.py"
    size = sum(f.get("bytes", 0) for f in files.values())
    checks = dict(tree=tree == export["base_tree"], git_files_and_modes=actual == expected,
                  inventory=files == export["inventory"] and links == export["symlinks"],
                  image=proc.returncode == 0 and observed == image, no_links=not links,
                  safe_paths=not unsafe, source=prefix in dirs and bool(sources),
                  tests=bool(tests), protected_outside_package=not overlap,
                  poison="tests" in dirs and poison not in dirs and poison not in links
                  and not Path(poison).is_relative_to(package),
                  size=size <= LIMIT, independent=repo not in stopped)
    return dict(key=key, git=export["repository"], tree=tree, source_prefix=prefix,
                sha256_inventory=files, git_blobs=actual, links=links, unsafe=unsafe,
                sources=sorted(sources), tests=sorted(tests), configs=sorted(configs),
                protected=sorted(protected), overlap=sorted(overlap), bytes=size,
                image=image, image_inspect=dict(status=proc.returncode, id=observed),
                previous=repo in previous, checks=checks, eligible=all(checks.values()))


def main():
    if not __debug__:
        raise RuntimeError("assertions required")
    start = datetime.now(timezone.utc)
    clock = time.monotonic()
    os.umask(0o077)
    assert OUT.resolve() == OUT and stat.S_IMODE(OUT.stat().st_mode) == 0o700
    assert not os.path.lexists(OUT.with_name("dec12-behavior-v8b-admission"))
    assert not os.path.lexists(OUT / "decision.json")
    samples = [resources()]
    pinned(HERE / "selection.md", RULE)
    provenance = json.loads(pinned(V8 / "provenance.json",
        "283e6d698df3596c4a67f120c0b70e39b978b5656a5fd38fd4d00624158aa818"))
    assert provenance["product_index_as_supplied"] == RELEASE
    seal = json.loads(pinned(V5 / "seal.json",
        "441f2fb3b72a4c59387823dd68fbed7a9b0e9f2fce16d97afdd2940d8aa2f403"))["files"]
    tasks = json.loads(pinned(V5 / "frozen/tasks.json", seal["tasks.json"]["sha256"]))
    previous = {t["repository"] for t in tasks}
    assert sorted(previous) == sorted(provenance["excluded"])
    stopped = {v[0] for v in provenance["first_remaining"].values()}
    assert len(stopped) == 2
    rows = []
    for row in population(provenance):
        samples.append(resources())
        rows.append(inspect_row(row, previous, stopped))
    rows.sort(key=lambda r: tuple(s.encode() for s in r["key"]))
    assert {d: [r["key"][1:] for r in rows if r["key"][0] == d]
            for d in ("09", "11")} == provenance["order"]
    # Future controls do not yet exist. Use the complete sealed V5 overhead as a sizing
    # reference, and record the absolute cap for ALL non-source files of each pair.
    reserve = sum(v["bytes"] for n, v in seal.items() if "/source/" not in n)
    pairs = []
    for a, b in combinations(rows, 2):
        x, y = a["key"], b["key"]
        if x[1] == y[1]:
            continue
        remaining = LIMIT - a["bytes"] - b["bytes"]
        rank = [int(a["previous"]) + int(b["previous"]), a["image"] == b["image"],
                x[0] == y[0], x, y]
        pairs.append(dict(rank=rank, non_source_cap=remaining,
                          eligible=a["eligible"] and b["eligible"] and remaining >= reserve))
    pairs.sort(key=lambda p: p["rank"])  # Unicode scalar order equals UTF-8 byte order here.
    eligible = [p for p in pairs if p["eligible"]]
    selected = eligible[0]["rank"][3:] if eligible else []
    samples.append(resources())
    result = dict(utc=start.isoformat(), rule=RULE, release_supplied=RELEASE,
                  program=sha256(Path(__file__).read_bytes()).hexdigest(),
                  previous=sorted(previous), stopped=sorted(stopped), candidates=rows,
                  pairs=pairs, selected=selected, v5_overhead=reserve, limit=LIMIT,
                  resources_available_bytes=samples, elapsed_seconds=time.monotonic()-clock,
                  cpu_seconds=sum(os.times()[:4]), docker_inspections=len(rows))
    with (OUT / "decision.json").open("x") as stream:
        json.dump(result, stream, sort_keys=True, indent=2)
        stream.write("\n")
    (OUT / "decision.json").chmod(0o400)
    print("inventoried", len(rows), "eligible pairs", len(eligible), "selected", len(selected))


if __name__ == "__main__":
    main()
