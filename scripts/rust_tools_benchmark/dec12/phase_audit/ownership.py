"""Read-only V8B grader ownership check against independently retained pins."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import stat

CONTROLLER = "9dd788cc0ad192dd48cb08b072b6cb6ce2c9b08c8d0a6ce26d8a72524279d719"
TASKS = ("behavior-v8b-01", "behavior-v8b-02")
PLAN = {
    "freeze": {f"controls/{t}/{r}": t for t in TASKS for r in ("base", "reference", "wrong")},
    "launch": {
        f"{i:02}-{t}-{arm}": t
        for i, t in enumerate(TASKS, 1)
        for arm in (("rust", "native") if i == 1 else ("native", "rust"))
    },
}
INVALID = (
    OSError,
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    AttributeError,
    OverflowError,
    RecursionError,
)


def require(ok):
    if not ok:
        raise ValueError("invalid ownership evidence")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def decode(raw):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs))
        return obj

    def finite(value):
        require(math.isfinite(float(value)))
        return float(value)

    return json.loads(
        raw.decode("utf-8"), object_pairs_hook=unique, parse_float=finite, parse_constant=finite
    )


def ordinary(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)


def snapshot(root):
    # Mirror integrity.evidence without following links or reading live workspaces.
    hashes, records = {}, {}
    for folder, dirs, files in root.walk(on_error=raise_error):
        if root.name == "launch" and folder.parent == root:
            require(folder.name in PLAN["launch"] or "workspace" not in dirs)
            require("private-state" not in dirs + files and "workspace" not in files)
            if "workspace" in dirs:
                dirs.remove("workspace")
        for filename in files:
            path = folder / filename
            key = path.relative_to(root).as_posix()
            if key == "phase.json":
                continue
            ordinary(path)
            if key == "cleanup.json" or filename in ("grade-process.json", "grade-stage.json"):
                records[key] = path.read_bytes()
                hashes[key] = sha(records[key])
            else:
                with path.open("rb") as stream:
                    hashes[key] = hashlib.file_digest(stream, "sha256").hexdigest()
    return hashes, records


def raise_error(error):
    raise error


def registry(raw, phase):
    cleanup = decode(raw)
    resources, events = cleanup["resources"], cleanup["events"]
    require(isinstance(events, list))
    nonces, ids, graders = set(), set(), {}
    seen = {name: [] for name in resources}
    for name, resource in resources.items():
        role, nonce = resource["role"], resource["nonce"]
        require(role == "grader" or (phase == "launch" and role in ("worker", "network", "proxy")))
        require(name and resource["kind"] == ("network" if role == "network" else "container"))
        require(re.fullmatch("[0-9a-f]{32}", nonce) and nonce not in nonces)
        nonces.add(nonce)
        if "id" in resource or role != "grader":
            identifier = resource["id"]
            require(re.fullmatch("[0-9a-f]{64}", identifier) and identifier not in ids)
            ids.add(identifier)
        if role == "grader":
            require(
                re.fullmatch("cami-v5-grade-[0-9a-f]{32}", name) and resource["finished"] is True
            )
            graders[name] = nonce
        else:
            require(not name.startswith("cami-v5-grade-"))
    order = []
    for event in events:
        name = event["name"]
        require(event["kind"] == resources[name]["kind"] and "error" not in event)
        require(
            event["absent"] is True and event["kill"] is False and type(event["automatic"]) is bool
        )
        if event["automatic"]:
            require(name in graders)
            order.append(name)
        if "removal" in event:
            result = event["removal"]
            require(
                name not in graders
                and type(result["returncode"]) is int
                and result["returncode"] == 0
            )
            require(result.get("timed_out", False) is False)
        seen[name].append(event["automatic"])
    expected = {"grader": [True, False], "worker": [False, False]}
    for name, flags in seen.items():
        require(flags == expected.get(resources[name]["role"], [False]))
    require([e["name"] for e in events if e["name"] in graders] == order + order[::-1])
    return graders, order, [r["role"] for r in resources.values()]


def identity(records, slot, task, graders):
    process = decode(records[slot + "/grade-process.json"])
    stage = decode(records[slot + "/grade-stage.json"])
    canonical = json.dumps(process, sort_keys=True, separators=(",", ":")).encode()
    require(stage["process_sha256"] == sha(canonical) and stage["timeout"] == 120)
    require(type(process["returncode"]) is int and process["returncode"] in (0, 1))
    require(process.get("timed_out", False) is False)
    argv = process["argv"]
    require(isinstance(argv, list) and len(argv) == 40 and all(isinstance(s, str) for s in argv))
    require(argv[:3] == ["docker", "run", "--label"] and argv[4] == "--name")
    name = argv[5]
    require(argv[3] == "cami.behavior.v5=" + graders[name])
    require(argv[6:9] == ["--rm", "--pull=never", "--network=none"])
    require(not any(s.startswith(("--name", "--label", "-l")) for s in argv[6:]))
    require(
        argv[-8:]
        == [
            "/grader/grade.py",
            task,
            "--workspace",
            "/workspace",
            "--answers",
            "/answers.json",
            "--reference-dir",
            "/references",
        ]
    )
    require(argv[-12:-10] == ["--entrypoint", "python"] and argv[-9] == "-I")
    require(argv[24] == "--mount" and argv[25].startswith("type=bind,src=/"))
    require(argv[25].endswith(f"/{slot}/answers.json,dst=/answers.json,readonly"))
    return name


def audit(phase, phase_pin, protocol, prior, read_phase, scan):
    slots = dict.fromkeys(PLAN[phase], "unknown")
    result = {"phase": phase, "ownership_verified": False, "slots": slots, "issue": "phase or pins"}
    try:
        require(set(prior) == ({"freeze", "preflight"} if phase == "launch" else set()))
        require(
            all(re.fullmatch("[0-9a-f]{64}", pin) for pin in (phase_pin, protocol, *prior.values()))
        )
        raw = read_phase()
        require(sha(raw) == phase_pin)
        receipt = decode(raw)
        require(receipt["phase"] == phase and receipt["controller_sha256"] == CONTROLLER)
        require(receipt["protocol_sha256"] == protocol and receipt["prior_phase_sha256"] == prior)
        result["issue"] = "evidence inventory"
        hashes, records = scan()
        require(hashes == receipt["evidence"])
        for slot in slots:
            if slot + "/grade-process.json" not in hashes:
                started = any(k.startswith((slot + "/", slot + "-")) for k in hashes)
                slots[slot] = "failed" if started else "unrun"
        result["issue"] = "cleanup"
        graders, order, roles = registry(records["cleanup.json"], phase)
        names = []
        for slot, task in PLAN[phase].items():
            if slots[slot] != "unknown":
                continue
            try:
                name = identity(records, slot, task, graders)
                require(name not in names)
                names.append(name)
                slots[slot] = "matched"
            except INVALID:
                slots[slot] = "failed"
        result["issue"] = "incomplete or inconsistent ownership"
        require(all(state == "matched" for state in slots.values()))
        require(set(names) == set(graders))
        if phase == "launch":
            require(roles.count("worker") == 4 and "network" in roles and "proxy" in roles)
        require(order == names or (phase == "freeze" and order == names[3:] + names[:3]))
        for filename in ("grade-process.json", "grade-stage.json"):
            require(
                {k for k in hashes if Path(k).name == filename}
                == {f"{s}/{filename}" for s in slots}
            )
        result["issue"] = "phase incomplete or stopped"
        require(receipt["passed"] is True and "STOPPED.json" not in hashes)
        require(type(receipt["seconds"]) in (int, float) and receipt["seconds"] >= 0)
        require({"started.json", "resource-monitor.json", "resources.json"} <= hashes.keys())
        if phase == "freeze":
            require(hashes["protocol.json"] == protocol)
        result.update(ownership_verified=True, issue=None)
    except INVALID:
        pass
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("phase", choices=PLAN)
    parser.add_argument("--root", required=True, type=Path)
    for pin in ("phase", "protocol", "freeze", "preflight"):
        parser.add_argument(f"--{pin}-sha256", required=pin in ("phase", "protocol"))
    args = parser.parse_args()
    root = args.root / args.phase
    prior = {
        p: v for p in ("freeze", "preflight") if (v := getattr(args, p + "_sha256")) is not None
    }

    def read_phase():
        require(root.is_absolute() and root.resolve(strict=True) == root)
        path = root / "phase.json"
        ordinary(path)
        return path.read_bytes()

    result = audit(
        args.phase,
        args.phase_sha256,
        args.protocol_sha256,
        prior,
        read_phase,
        lambda: snapshot(root),
    )
    print(json.dumps(result))
    return 0 if result["ownership_verified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
