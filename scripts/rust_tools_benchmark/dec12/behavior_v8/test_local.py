"""Small invented metadata only. Never invoke a worker, grader or phase."""

from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from behavior_v8.runner import ROOT, engine, handoff  # noqa: E402
from integrity import load, sha  # noqa: E402

cases = engine.run.real_cases
ROLES = handoff.admission.ROLES
COUNTS = dict(collected=2, executed=2, passed=2, failed=0, skipped=0, xfailed=0, xpassed=0, error=0)
NODES = ["alpha", "beta"]
EXTRA = [
    dict(
        item="v8." + name,
        phase=name,
        scope="rust" if name == "release" else "shared",
        seconds=None,
        observed_tokens=None,
    )
    for name in ("release", "task_preparation", "admission", "prior_stops")
]


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, sort_keys=True))
    return dict(path=str(path), sha256=sha(path))


def synthetic_control(folder, task, role, policy, regression_failure=False):
    passed = role == "reference"
    counts = dict(COUNTS, failed=1, passed=1) if regression_failure else COUNTS
    failures = {
        "base": [[4, "mismatch"], [3, "mismatch"]],
        "wrong": [[3, "mismatch"]],
        "reference": [],
    }[role]
    grade = dict(
        task_id=task["id"],
        failures=failures,
        acceptance=passed,
        quality=passed,
        acceptance_checks_executed=4,
        imported_sources=dict(pkg="/workspace/pkg/a", b="/workspace/pkg/b"),
        regression=dict(counts=counts, nodeids=NODES, returncode=int(regression_failure)),
    )
    argv = [
        "docker",
        "run",
        "--pull=never",
        "--network=none",
        f"type=bind,src={task['grader']},dst=/grader/grade.py,readonly",
        "--entrypoint",
        "python",
        task["runtime_image"],
        "-I",
        "/grader/grade.py",
        task["id"],
    ]
    process = dict(argv=argv, returncode=int(not passed), stdout=json.dumps(grade))
    verdict = dict(
        quality=passed,
        regression_counts=counts,
        regression_nodes_match=True,
        source_policy_pass=True,
        candidate_test_changes=policy["candidate_test_changes"],
        outside_source_changes=[],
        acceptance_checks_executed=4,
    )
    for name, value in (
        ("grade-result", grade),
        ("grade-process", process),
        ("submission-inventory", policy),
        ("answers", []),
    ):
        write(folder / (name + ".json"), value)
    return grade, verdict


class Local(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_controller(self):
        pins = engine.controller()
        self.assertTrue(all(str(p) in pins for p in HERE.glob("*.py")))
        self.assertEqual(ROOT, engine.ROOT)
        self.assertEqual(ROOT.name, "dec12-behavior-v8-runner")
        self.assertEqual(handoff.ID_ROOT, ROOT.with_name("dec12-behavior-v8-admission"))
        self.assertIs(engine.check_control, handoff.check_control)
        self.assertIs(engine.contract, handoff)
        self.assertEqual(engine.controller_sha(), engine.run.json_sha(pins))

    def test_costs(self):
        old = [dict(EXTRA[i % 4], item=f"history.{i}") for i in range(46)]
        rows = handoff.ledger(deepcopy(old), EXTRA)
        self.assertEqual(rows[:46], old)
        historical = rows[46 : -len(EXTRA)]
        self.assertEqual(len(historical), 9)
        self.assertIsNone(historical[-1]["seconds"])
        self.assertIsNone(historical[-1]["observed_tokens"])
        for scope, seconds, tokens in [
            ("rust", 121477366, 115754),
            ("native", 126946981, 169976),
            ("shared", 15751411, 0),
        ]:
            selected = [c for c in historical[:-1] if c["scope"] == scope]
            self.assertEqual(sum(round(1e6 * c["seconds"]) for c in selected), seconds)
            self.assertEqual(sum(c["observed_tokens"] for c in selected), tokens)
        for additions in (
            EXTRA[1:],
            EXTRA + EXTRA,
            EXTRA + [historical[0]],
            EXTRA + [dict(EXTRA[0], item="v8.x", seconds=False)],
        ):
            with self.assertRaises(ValueError):
                handoff.ledger(old, additions)

    def task(self, key, digit):
        fixture = self.root / "admitted" / key / "fixture"
        source = self.root / "frozen" / key / "source"
        for root in (fixture, source):
            write(root / "pkg/a", "base")
            write(root / "tests/items", "base")
        grader = write(source.parent / "grade.py", "inert")
        return dict(
            id=key,
            kind="repository",
            turns=[{"prompt": "Пример"}],
            runtime_image="sha256:" + digit * 64,
            grader=grader["path"],
            grader_sha256=grader["sha256"],
            asset_hashes={grader["path"]: grader["sha256"]},
            fixture=str(fixture),
            fixture_inventory=cases.inventory(fixture, {}),
            subject_module="pkg",
            source_prefix="pkg",
            symlinks={},
            require_source_unchanged=False,
            expected_acceptance_checks=4,
            expected_regression_counts=COUNTS,
            expected_regression_nodeids=NODES,
            protected_test_nodeids=NODES,
        )

    def record(self, task, seal, role, regression_failure=False):
        case = self.root / "admitted" / task["id"] / role
        source = Path(task["fixture"])
        if role != "base":
            source = case / "source"
            for name in ("pkg/a", "tests/items"):
                write(source / name, role)
        policy = cases.submission_inventory(task, source)
        grade, verdict = synthetic_control(case, task, role, policy, regression_failure)
        files = {k.name: sha(k) for k in case.glob("*.json") if k.name != "receipt.json"}
        pin = write(
            case / "receipt.json",
            dict(
                task_id=task["id"],
                label=role,
                seal=seal,
                grade=grade,
                verdict=verdict,
                grader_sha256=task["grader_sha256"],
                source=str(source),
                image=task["runtime_image"],
                returncode=int(role != "reference"),
                files=files,
            ),
        )
        task[ROLES[role]] = pin
        task["asset_hashes"][pin["path"]] = pin["sha256"]
        changes = {k: policy["inventory"][k] for k in policy["tracked_input_changes"]}
        return dict(failures=grade["failures"], changes=changes)

    def test_controls_at_both_boundaries(self):
        from behavior_v61 import runner as legacy

        task = self.task(handoff.IDS[0], "1")
        task["reviewed_controls"] = {}
        for role in ROLES:
            task["reviewed_controls"][role] = self.record(task, "seal", role)
            record = Path(task[ROLES[role]]["path"])
            handoff.admitted_control(task, role, record, "seal", cases)
            policy = load(record.parent / "submission-inventory.json")
            folder = self.root / "offline" / role
            write(
                folder / "startup.json",
                dict(task_id=task["id"], scratch_absent=True, inventory=policy["inventory"]),
            )
            write(folder / "intake.json", dict(accepted=True))
            for failed in [False] if role == "reference" else [False, True]:
                _, verdict = synthetic_control(folder, task, role, policy, failed)
                write(folder / "verdict.json", verdict)
                if failed:
                    # Even a coherent failed-test count and exit with identical
                    # acceptance mismatches must fail both gates.
                    legacy.check_control(folder, task, role, record.parent)
                    self.assertIs(engine.check_grade(folder, task, verdict), False)
                    with self.assertRaisesRegex(ValueError, "control regression failed"):
                        engine.check_control(folder, task, role, record.parent)
                    self.record(task, "seal", role, True)
                    with self.assertRaisesRegex(ValueError, "control regression failed"):
                        handoff.admitted_control(task, role, record, "seal", cases)
                else:
                    engine.check_control(folder, task, role, record.parent)
                    for key, bad in (("changes", {"extra": None}), ("failures", [[2, "mismatch"]])):
                        with (
                            patch.dict(task["reviewed_controls"][role], {key: bad}),
                            self.assertRaises(ValueError),
                        ):
                            engine.check_control(folder, task, role, record.parent)
                    with (
                        patch.dict(task, protected_test_nodeids=NODES[::-1]),
                        self.assertRaises(ValueError),
                    ):
                        engine.check_control(folder, task, role, record.parent)

    def test_catalog(self):
        paths = {k: self.root / name for k, name in handoff.ADMISSION_FILES.items()}
        paths["admission_review"] = self.root / "review.json"
        frozen = self.root / "frozen"
        adapter = self.root / "real_cases.py"
        for path in (adapter, frozen / "real_cases.py"):
            write(path, "adapter")
        fake = SimpleNamespace(
            __file__=str(adapter),
            inventory=cases.inventory,
            submission_inventory=cases.submission_inventory,
        )
        tasks = [self.task(key, str(i)) for i, key in enumerate(handoff.IDS)]
        tasks_path = frozen / "tasks.json"
        write(tasks_path, tasks)
        for path in frozen.rglob("*"):
            path.chmod(0o500 if path.is_dir() else 0o400)
        self.addCleanup(lambda: [p.chmod(0o700) for p in frozen.rglob("*") if p.is_dir()])
        seal = write(paths["seal"], dict(files=cases.inventory(frozen, {})))["sha256"]
        controls = {}
        receipts = []
        for t in tasks:
            controls[t["id"]] = {role: self.record(t, seal, role) for role in ROLES}
            receipts.extend(t[field] for field in ROLES.values())
            t["asset_hashes"].update({str(k): sha(k) for k in (adapter, tasks_path, paths["seal"])})
        catalog = write(
            paths["catalog"],
            dict(schema="cami-dec12-development-selection/1", scope="development", tasks=tasks),
        )
        write(
            paths["admission"],
            dict(
                docker=True,
                real_model_calls=0,
                receipts=receipts,
                catalog_sha256=catalog["sha256"],
                seal=seal,
            ),
        )
        review = dict(
            schema="cami-v8-admission-review/1",
            controls=controls,
            fresh_real_behavior=True,
            autonomous_russian_no_hints=True,
            original_regressions_and_parity=True,
            sha256={k: sha(paths[k]) for k in handoff.ADMISSION_FILES},
        )
        write(paths["admission_review"], review)
        with patch.object(handoff, "ID_ROOT", self.root):
            verified = handoff.verify_tasks(paths, fake)
            for task in verified:
                engine.v5.admitted(task)
            self.assertEqual(
                [a["arm"] for a in engine.v5.schedule(verified)],
                ["rust", "native", "native", "rust"],
            )
            controls[handoff.IDS[1]]["wrong"]["failures"] = []
            write(paths["admission_review"], review)
            with self.assertRaisesRegex(ValueError, "semantic outcome"):
                handoff.verify_tasks(paths, fake)

    def test_handoff_bindings(self):
        prior = write(
            self.root / "prior.json", [dict(EXTRA[i % 4], item=f"history.{i}") for i in range(46)]
        )
        assets = dict(
            prior_costs=prior,
            review=write(self.root / "release.json", {}),
            admission_review=write(self.root / "admission.json", {}),
            release=write(self.root / "product/SHA256SUMS", {}),
        )
        path = self.root / "inputs.json"
        digest = write(
            path,
            dict(
                schema="cami-v8-inputs/1",
                controller_sha256="a" * 64,
                admitted_behavior_only=True,
                incremental_costs_only=True,
                assets=assets,
                new_costs=EXTRA,
            ),
        )["sha256"]
        args = path, digest, cases, "a" * 64, self.root / "run"
        with self.assertRaisesRegex(ValueError, "ledger"):
            handoff.inputs(*args)
        with (
            patch.object(handoff, "PRIOR", prior["sha256"]),
            patch.object(handoff, "verify_tasks", return_value=[]),
            patch.object(handoff, "release", return_value=[]),
        ):
            kept = []
            _, pins, costs, _, _ = handoff.inputs(*args, retain_costs=kept.extend)
            self.assertEqual(len(pins), 5)
            self.assertEqual(kept, costs)
            with self.assertRaisesRegex(ValueError, "handoff"):
                handoff.inputs(path, digest, cases, "b" * 64, args[-1])
            write(self.root / "release.json", {"changed": True})
            with self.assertRaisesRegex(ValueError, "asset drift"):
                handoff.inputs(*args)
        with self.assertRaisesRegex(ValueError, "closed handoff"):
            handoff.ordinary(self.root / "dec12-behavior-v61-runner" / "anything")

    def test_evidence_chain(self):
        from integrity import check_phases, evidence, PHASES

        pins = {}
        for phase in PHASES:
            folder = self.root / phase
            write(folder / "audit.json", {})
            row = dict(
                phase=phase,
                passed=True,
                seconds=1,
                protocol_sha256="a" * 64,
                controller_sha256="b" * 64,
                prior_phase_sha256=pins.copy(),
                evidence=evidence(folder),
            )
            pins[phase] = write(folder / "phase.json", row)["sha256"]

        def checks():
            return [
                r["verified"] for r in check_phases(self.root, "a" * 64, "b" * 64, pins).values()
            ]

        self.assertEqual(checks(), [True, True, True])
        write(self.root / "preflight/audit.json", {"changed": True})
        self.assertEqual(checks(), [True, False, False])

    def test_release(self):
        paths = {k: self.root / "product" / v for k, v in handoff.v61.RELEASE_FILES.items()}
        for p in paths.values():
            write(p, {"tools": [{"name": "code_get"}]})
        pins = {p.name: sha(p) for p in paths.values()}
        paths.update(release=self.root / "product/SHA256SUMS", review=self.root / "review.json")
        paths["release"].write_text("".join(f"{pin}  {name}\n" for name, pin in pins.items()))
        review = dict(
            schema="cami-v8-release-review/1",
            materially_new=True,
            profile="fast",
            server_alias="cami_code",
            pilot="conditional_go",
            checksum_index_sha256=sha(paths["release"]),
            release_files_sha256=pins,
        )
        write(paths["review"], review)
        self.assertEqual(handoff.release(paths), [{"name": "code_get"}])
        for owner, name in ((handoff, "BINARY_V61"), (handoff.v61, "BINARY_V5")):
            with (
                patch.object(owner, name, sha(paths["binary"])),
                self.assertRaisesRegex(ValueError, "historical binary"),
            ):
                handoff.release(paths)
        write(paths["review"], dict(review, materially_new=False))
        with self.assertRaises(ValueError):
            handoff.release(paths)
        write(paths["review"], review)
        paths["template"].write_text("drift")
        with self.assertRaises(ValueError):
            handoff.release(paths)


if __name__ == "__main__":
    unittest.main()
