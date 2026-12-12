"""Synthetic byte records only. No runner imports, subprocesses or test directories."""

import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ownership as audit  # noqa: E402


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def example(phase):
    resources, events = {}, []
    docs = {
        "started.json": {},
        "resources.json": {},
        "resource-monitor.json": [],
        "protocol.json": {},
    }

    def event(name, automatic=False, remove=False):
        item = resources[name]
        entry = dict(name=name, kind=item["kind"], automatic=automatic, kill=False, absent=True)
        if remove:
            entry["removal"] = dict(returncode=0, stdout=item["id"], wall_seconds=0.11)
        events.append(entry)

    def register(name, role):
        i = len(resources) + 1
        kind = "network" if role == "network" else "container"
        item = resources[name] = dict(nonce=f"{i:032x}", role=role, kind=kind)
        if role != "grader":
            item["id"] = f"{i:064x}"
        if role in ("worker", "grader"):
            item["finished"] = True
            event(name, role == "grader", role == "worker")
        return "cami.behavior.v5=" + item["nonce"]

    if phase == "launch":
        del docs["protocol.json"]
        register("test-net", "network")
        register("test-proxy", "proxy")
    for i, (slot, task) in enumerate(audit.PLAN[phase].items(), 1):
        if phase == "launch":
            register(f"worker-{i}", "worker")
        name = f"cami-v5-grade-{i + 100:032x}"
        label = register(name, "grader")
        folder = f"/example/{phase}/{slot}"
        argv = [
            "docker",
            "run",
            "--label",
            label,
            "--name",
            name,
            "--rm",
            "--pull=never",
            "--network=none",
            "--user=65534:65534",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--read-only",
            "--memory=512m",
            "--cpus=1",
            "--pids-limit=128",
            "--tmpfs",
            "/tmp:rw,nosuid,nodev,size=128m",
            "--workdir",
            "/",
            "--mount",
            f"type=bind,src={folder}/canonical-grade-abcd1234/workspace,dst=/workspace,readonly",
            "--mount",
            f"type=bind,src=/example/freeze/runtime/{task}-grader.py,dst=/grader/grade.py,readonly",
            "--mount",
            f"type=bind,src={folder}/answers.json,dst=/answers.json,readonly",
            "--mount",
            f"type=bind,src={folder}/empty-reference-facts,dst=/references,readonly",
            "--entrypoint",
            "python",
            "sha256:" + "a" * 64,
            "-I",
            "/grader/grade.py",
            task,
            "--workspace",
            "/workspace",
            "--answers",
            "/answers.json",
            "--reference-dir",
            "/references",
        ]
        docs[slot + "/grade-process.json"] = dict(
            argv=argv, returncode=int(not slot.endswith("reference")), stdout="{}"
        )
    for name in reversed(resources):
        event(name, remove=resources[name]["role"] in ("network", "proxy"))
    docs["cleanup.json"] = dict(resources=resources, events=events)
    return docs


def check(phase, docs, *, passed=True, bad_pin=False, corrupt=False):
    # Re-seal altered examples so semantic failures cannot be masked by a stale hash.
    records = {key: encode(doc) for key, doc in docs.items()}
    for key, raw in list(records.items()):
        if key.endswith("/grade-process.json"):
            records[key.replace("process", "stage")] = encode(
                dict(timeout=120, process_sha256=audit.sha(raw))
            )
    hashes = {k: audit.sha(v) for k, v in records.items()}
    protocol = audit.sha(b"{}")
    prior = {} if phase == "freeze" else dict(freeze="b" * 64, preflight="c" * 64)
    raw = encode(
        dict(
            phase=phase,
            passed=passed,
            seconds=2.3,
            controller_sha256=audit.CONTROLLER,
            prior_phase_sha256=prior,
            protocol_sha256=protocol,
            evidence=hashes,
        )
    )

    def scan():
        if bad_pin:
            raise AssertionError("scanned untrusted tree")
        return ({**hashes, "unexpected": "d" * 64} if corrupt else hashes), records

    return audit.audit(
        phase, "0" * 64 if bad_pin else audit.sha(raw), protocol, prior, lambda: raw, scan
    )


class Ownership(unittest.TestCase):
    def test_both_phases(self):
        for phase in audit.PLAN:
            docs = example(phase)
            self.assertTrue(check(phase, docs)["ownership_verified"])
            self.assertFalse(check(phase, docs, bad_pin=True)["ownership_verified"])
            self.assertFalse(check(phase, docs, corrupt=True)["ownership_verified"])
            self.assertFalse(check(phase, docs, passed=False)["ownership_verified"])

    def test_resealed_mismatch(self):
        for change in (
            "name",
            "nonce",
            "role",
            "reuse",
            "extra",
            "absence",
            "missing",
            "finished",
            "order",
        ):
            with self.subTest(change=change):
                docs = example("freeze")
                cleanup = docs["cleanup.json"]
                events = cleanup["events"]
                first, second, *_ = [
                    r["argv"] for k, r in docs.items() if k.endswith("grade-process.json")
                ]
                item = cleanup["resources"][first[5]]
                if change == "name":
                    first[5] = "cami-v5-grade-" + "0" * 32
                if change == "nonce":
                    first[3] = "cami.behavior.v5=" + "f" * 32
                if change == "role":
                    item["role"] = "worker"
                if change == "reuse":
                    cleanup["resources"][second[5]]["nonce"] = item["nonce"]
                    second[3] = first[3]
                if change == "extra":
                    first.insert(10, "--name=another")
                if change == "absence":
                    events[-1]["absent"] = False
                if change == "missing":
                    events.pop()
                if change == "finished":
                    item["finished"] = 1
                if change == "order":
                    first[3:6], second[3:6] = second[3:6], first[3:6]
                self.assertFalse(check("freeze", docs)["ownership_verified"])

    def test_stopped_launch(self):
        docs = example("launch")
        one, two, three, four = audit.PLAN["launch"]
        for slot in (two, three, four):
            del docs[slot + "/grade-process.json"]
        docs[two + "-clock.json"] = {"seconds": 0.1}
        docs["STOPPED.json"] = {"reason": "ValueError"}
        result = check("launch", docs, passed=False)
        self.assertFalse(result["ownership_verified"])
        self.assertEqual(list(result["slots"].values()), ["matched", "failed", "unrun", "unrun"])

    def test_duplicate_json(self):
        with self.assertRaises(ValueError):
            audit.decode(b'{"absent":false,"absent":true}')


if __name__ == "__main__":
    unittest.main()
