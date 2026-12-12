"""Pure local metadata/accounting checks. No executable, session, or task invoked."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import admission
import integrity
from owned import Resources
import runner
import summary
import wire


class Utilities(unittest.TestCase):
    def test_schedule(self):
        rows = runner.schedule([{"id": "z"}, {"id": "a"}])
        self.assertEqual(
            [(r["task_id"], r["arm"]) for r in rows],
            [("a", "rust"), ("a", "native"), ("z", "native"), ("z", "rust")],
        )
        for bad in ["a", "..", "a/b"]:
            with self.assertRaises(ValueError):
                runner.schedule([{"id": "a"}, {"id": bad}])

    def test_static_pins(self):
        self.assertEqual(runner.sha(runner.ADAPTER / "runtime-manifest.json"), runner.ADAPTER_MANIFEST)
        native = runner.load(runner.NATIVE)[0]["tools"]
        self.assertEqual(runner.inventory(native[::-1])["schema_sha256"], runner.NATIVE_SCHEMA)
        with self.assertRaises(ValueError):
            runner.inventory(native + native)

    def test_model_metadata(self):
        for effort in ("high", "low", None):
            raw = json.dumps({"model": "gpt-6.1-sol", "reasoning": {"effort": effort}})
            result = wire.checked(lambda _: {"tool_inventory_matches_expected": True}, raw)
            self.assertEqual(result.get("capture_failed", False), effort != "high")

        raw = json.dumps({"model": "gpt-6.1-sol", "reasoning": {"effort": "high"}})
        self.assertTrue(wire.checked(lambda _: {}, raw)["capture_failed"])
        self.assertTrue(wire.checked(lambda _: {"tool_inventory_matches_expected": False}, raw)["capture_failed"])

    def test_private_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "runtime").mkdir()
            source = root / "source"
            source.mkdir()
            asset = source / "data"
            asset.write_bytes(b"")
            asset.chmod(0o400)
            task = {
                "id": "test",
                "fixture": str(source),
                "symlinks": {},
                "fixture_inventory": runner.run.real_cases.inventory(source, {}),
                "grader": str(asset),
                "grader_sha256": runner.sha(asset),
                "asset_hashes": {},
            }
            runner.stage_task(root, task)
            self.assertEqual(asset.stat().st_mode & 0o777, 0o400)
            self.assertEqual(Path(task["grader"]).stat().st_mode & 0o777, 0o444)
            self.assertEqual((Path(task["fixture"]) / "data").stat().st_mode & 0o777, 0o644)
            self.assertEqual(task["fixture_inventory"], runner.run.real_cases.inventory(task["fixture"], {}))

    def test_intervals(self):
        def span(a, b):
            return {"time": {"ran": a, "completed": b}}

        self.assertEqual(summary.union([span(5, 9), span(1, 7), span(6, 6), span(11, 12)]), 0.009)
        self.assertEqual(summary.union([]), 0)
        self.assertIsNone(summary.union([span(4, 3)]))
        self.assertIsNone(summary.union([span(1, 2), {}]))
        self.assertIsNone(summary.known([2, None]))

    def test_pinned_inputs(self):
        root = runner.ROOT / "runs/dec12-behavior-v5-admission/admitted"
        product = runner.ROOT / "runs/dec12-product-v5"
        refs = dict(
            admission=root / "verification.json",
            catalog=root / "task-catalog.json",
            release=product / "SHA256SUMS",
            binary=product / "cami-code-tools",
            template=product / "rust-tools.fast.config.template.json",
        )
        tasks = admission.verify_tasks(refs, runner.run.real_cases)
        for task in tasks:
            runner.admitted(task)
        with self.assertRaises(ValueError):
            admission.control(tasks[0], "wrong", Path(tasks[0]["admission"]["path"]), runner.run.real_cases)
        with self.assertRaises(ValueError):
            admission.verify_tasks(dict(refs, catalog=refs["admission"]), runner.run.real_cases)
        for manifest in (
            refs["release"],
            runner.ROOT / "reports/rust-tools-2x-dec12/admission/behavior-v5/product-review.json",
        ):
            catalog = admission.release(dict(refs, release=manifest))
            expected = runner.serialized(runner.load(catalog)["tools"])
            self.assertEqual(
                expected["rust"]["tool_names"], ["cami_code_code_get", "execute", "patch", "shell", "skill"]
            )
            self.assertEqual(
                runner.inventory(expected["native"]["definitions"])["schema_sha256"], runner.NATIVE_SCHEMA
            )
        with self.assertRaises(ValueError):
            admission.release(dict(refs, binary=refs["template"]))
        self.assertIn("cami_code", runner.configurations(runner.load(refs["template"]))["rust"]["mcp"]["servers"])
        self.assertIn("== 'cami_code'", runner.staged_worker())

    def test_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = summary.summarize(Path(tmp), {}, {}, {})
            self.assertFalse(row["complete"])
            for key in ("quality", "tool_union_seconds", "observed_tokens", "repeated_tool_fields_tokens_proxy"):
                self.assertIsNone(row[key])


def task(key):
    counts = dict(collected=2, passed=2, executed=2, failed=0, xfailed=0, skipped=0, xpassed=0, error=0)
    return dict(
        id=key,
        expected_acceptance_checks=3,
        expected_regression_counts=counts,
        expected_regression_nodeids=["a", "b"],
        runtime_image="image-" + key,
        source_prefix="src",
        subject_module="pkg",
        grader="/mock/grade.py",
    )


def receipts(folder, attempt, spec, expected, *, failure=False, regression=False):
    evidence = folder / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    tokens = dict(input=2, output=1, reasoning=2, cache={"read": 2, "write": 1})
    runner.save(evidence / "messages.json", [dict(type="assistant", id="a", tokens=tokens, content=[])])
    hook = dict(
        hook_sequence=1,
        hook_before_delivery=True,
        model_and_effort_match=True,
        tool_inventory_matches_expected=True,
        tool_schema_sha256=expected["schema_sha256"],
        tool_inventory_expected_sha256=expected["schema_sha256"],
        tool_names=expected["tool_names"],
        content_exported=False,
        repeated_tool_fields_tokens_proxy=2,
        raw_body_tokens_proxy=5,
        first_seen_transmitted_function_calls=0,
    )
    (evidence / "provider-request-counts.jsonl").write_text(json.dumps(hook) + "\n")
    counts = dict(spec["expected_regression_counts"])
    if regression:
        counts.update(passed=1, failed=1)
    quality = not (failure or regression)
    grade = dict(
        task_id=spec["id"],
        quality=quality,
        failures=[[1, "mismatch"]] if failure else [],
        acceptance=not failure,
        acceptance_checks_executed=3,
        imported_sources={"pkg": "/workspace/src/pkg.py", "mod": "/workspace/src/mod.py"},
        regression=dict(counts=counts, nodeids=["a", "b"], returncode=int(regression)),
    )
    process = dict(
        argv=[
            "docker",
            "run",
            "--pull=never",
            "--network=none",
            "--mount",
            "type=bind,src=/mock/grade.py,dst=/grader/grade.py,readonly",
            "--entrypoint",
            "python",
            spec["runtime_image"],
            "-I",
            "/grader/grade.py",
            spec["id"],
        ],
        stdout=json.dumps(grade),
        returncode=int(not quality),
    )
    result = dict(
        attempt,
        quality=quality,
        source_policy_pass=True,
        acceptance_checks_executed=3,
        regression_counts=counts,
        regression_nodes_match=True,
        operational=True,
        state_removed=True,
        usage_complete=True,
        assistant_requests=1,
        tools=[],
        worker_returncode=0,
        container_cleanup_proven=True,
        session_tokens=tokens,
        observed_tokens=8,
        known_observed_tokens=8,
        phases={"agent_interval_seconds": 0.2},
    )
    runner.save(folder / "worker-process.json", {"returncode": 0})
    for name, value in (("grade-result", grade), ("grade-process", process), ("result", result)):
        runner.save(folder / (name + ".json"), value)
    return grade, process, result


class Evidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tasks = [task("behavior-v5-01"), task("behavior-v5-02")]
        self.attempts = runner.schedule(self.tasks)
        self.expected = {
            t["runtime_image"]: {
                arm: dict(schema_sha256=t["id"] + arm, tool_names=[arm]) for arm in ("native", "rust")
            }
            for t in self.tasks
        }

    def test_grading(self):
        folder = self.root
        spec, attempt = self.tasks[0], self.attempts[0]
        expected = self.expected[spec["runtime_image"]]["rust"]
        args = folder, attempt, spec, expected
        for failure, regression in ((False, False), (True, False), (False, True), (True, True)):
            receipts(*args, failure=failure, regression=regression)
            row = summary.summarize(folder, expected, spec, attempt)
            self.assertTrue(row["complete"])
            self.assertIs(row["quality"], not (failure or regression))
        for change in (
            lambda g, p, r: g.clear(),
            lambda g, p, r: g.update(task_id="other"),
            lambda g, p, r: g.update(acceptance=False),
            lambda g, p, r: g.update(failures=[[4, "mismatch"]]),
            lambda g, p, r: g.update(acceptance_checks_executed=True),
            lambda g, p, r: g["regression"].update(counts={}),
            lambda g, p, r: g["regression"]["counts"].update(skipped=False),
            lambda g, p, r: g["regression"]["counts"].update(executed=1),
            lambda g, p, r: g["regression"].update(returncode=1),
            lambda g, p, r: g["regression"]["nodeids"].reverse(),
            lambda g, p, r: p.update(timed_out=True),
            lambda g, p, r: p.update(returncode=1),
            lambda g, p, r: p["argv"].pop(),
            lambda g, p, r: r.update(regression_nodes_match=False),
            lambda g, p, r: r.update(acceptance_checks_executed=None),
            lambda g, p, r: r.update(quality=False),
            lambda g, p, r: r.update(task_id="other"),
        ):
            with self.subTest(change=change):
                grade, process, result = receipts(*args)
                change(grade, process, result)
                process["stdout"] = json.dumps(grade)
                runner.save(folder / "grade-process.json", process)
                runner.save(folder / "grade-result.json", grade)
                runner.save(folder / "result.json", result)
                row = summary.summarize(folder, expected, spec, attempt)
                self.assertFalse(row["complete"])
                self.assertIsNone(row["quality"])
        receipts(*args)
        runner.save(folder / "worker-process.json", {"returncode": 0, "timed_out": True})
        self.assertFalse(summary.summarize(folder, expected, spec, attempt)["complete"])
        receipts(*args)
        runner.save(folder / "grade-result.json", {})
        self.assertFalse(summary.summarize(folder, expected, spec, attempt)["complete"])
        (folder / "grade-process.json").unlink()
        self.assertFalse(summary.summarize(folder, expected, spec, attempt)["complete"])

    def series(self):
        costs = [
            dict(scope=scope, phase=phase, seconds=seconds, observed_tokens=tokens)
            for phase, scope, seconds, tokens in (
                ("task_preparation", "shared", 8, 12),
                ("admission", "shared", 0, 0),
                ("release", "rust", 6, None),
                ("prior_stops", "shared", 0, 0),
            )
        ]
        self.protocol = dict(
            attempts=self.attempts, tasks=self.tasks, inventory_expectations=self.expected, prior_costs=costs
        )
        self.hashes = {}
        for phase in integrity.PHASES:
            folder = self.root / phase
            folder.mkdir()
            if phase == "freeze":
                runner.save(folder / "rust-setup.json", {"seconds": 2})
                runner.save(folder / "prior-costs.json", costs)
            else:
                for i, attempt in enumerate(self.attempts):
                    spec = self.tasks[i // 2]
                    expected = self.expected[spec["runtime_image"]][attempt["arm"]]
                    if phase == "launch":
                        receipts(folder / attempt["id"], attempt, spec, expected, failure=i == 1)
                    runner.save(folder / (attempt["id"] + "-clock.json"), {"seconds": 1})
            if phase == "launch":
                self.proxy = folder / "network/proxy-evidence/proxy.jsonl"
                self.proxy.parent.mkdir(parents=True)
                self.proxy.write_text("{}\n")
            runner.save(
                folder / "phase.json",
                dict(
                    phase=phase,
                    controller_sha256="controller",
                    protocol_sha256="seal",
                    passed=True,
                    prior_phase_sha256=self.hashes,
                    evidence=runner.evidence(folder),
                    seconds=10,
                ),
            )
            self.hashes[phase] = runner.sha(folder / "phase.json")

    def render(self):
        phases = integrity.check_phases(self.root, "seal", "controller", self.hashes)
        with patch("builtins.print"):
            summary.report(self.root, self.protocol, "seal", phases, [], "controller", "controller")
        return runner.load(self.root / "report.json")

    def test_charge_conservation_and_image_binding(self):
        self.series()
        result = self.render()
        self.assertTrue(result["complete"])
        self.assertFalse(result["all_external_checks_passed"])
        self.assertEqual(result["comparisons"]["charged_seconds"]["sums"], {"native": 18, "rust": 26})
        self.assertIsNone(result["comparisons"]["charged_observed_tokens"]["median"])

    def test_phase_mismatch(self):
        self.series()
        path = self.root / "freeze/phase.json"
        runner.save(path, dict(runner.load(path), seconds=99))
        self.proxy.write_text("changed")
        self.hashes.pop("preflight")
        with self.assertRaises(ValueError):
            runner.prior(self.root, "seal", "controller", self.hashes)
        result = self.render()
        self.assertTrue(result["partial"])
        self.assertTrue(all(not p["verified"] for p in result["phases"].values()))
        self.assertIn("evidence", result["phases"]["launch"]["issues"])
        self.assertIsNone(result["comparisons"]["charged_seconds"]["median"])
        self.assertEqual(len(result["rows"]), 4)

    def test_missing_and_broken(self):
        self.series()
        (self.root / "freeze/prior-costs.json").write_text("bad")
        (self.root / "launch/phase.json").unlink()
        (self.root / "preflight/phase.json").write_text("null")
        with patch("builtins.print"):
            runner.close_report(
                self.root, type("Args", (), dict(sha256="seal", controller_sha256="wrong")), self.hashes
            )
        result = runner.load(self.root / "report.json")
        self.assertTrue(result["partial"])
        self.assertEqual(len(result["rows"]), 4)
        self.assertEqual(result["rows"][0]["observed_tokens"], 8)
        self.assertIn("controller", result["issues"])
        self.assertIn("protocol or inputs", result["issues"])

    def test_ledger_tampering(self):
        self.series()
        ledger = self.root / "freeze/prior-costs.json"
        costs = runner.load(ledger)
        costs[0]["seconds"] += 1
        runner.save(ledger, costs)
        report = self.render()
        self.assertTrue(report["partial"])
        self.assertIn("prior costs", report["issues"])
        self.assertIn("evidence", report["phases"]["freeze"]["issues"])

    def test_chain_and_stop(self):
        self.series()
        path = self.root / "preflight/phase.json"
        runner.save(path, dict(runner.load(path), prior_phase_sha256={}))
        self.hashes["preflight"] = runner.sha(path)
        result = self.render()
        self.assertIn("prerequisites", result["phases"]["preflight"]["issues"])
        stopped = path.with_name("STOPPED.json")
        runner.save(stopped, {"reason": "first"})
        runner.save(stopped, {"reason": "next"})
        self.assertEqual(runner.load(stopped)["reason"], "first")


class Lifecycle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.managed = Resources(self.root, self.command, runner.save)
        self.live = {}
        self.removed = []
        self.timeout = self.racing = self.failed = self.foreign = self.stuck = False

    def command(self, argv, **kwargs):
        def result(stdout="", **extra):
            return dict(returncode=0, stdout=stdout, wall_seconds=0.01, **extra)

        if argv[1] == "run" or argv[1:3] == ["network", "create"]:
            name = argv[argv.index("--name") + 1] if "--name" in argv else argv[-1]
            if self.racing:
                self.managed.stop("pressure")
                self.managed.interrupt()
            identifier = f"{len(self.live) + 1:064x}"
            label = argv[argv.index("--label") + 1].split("=")[1]
            self.live[identifier] = (name, label)
            return result(identifier, timed_out=self.timeout)
        if argv[2] == "ls":
            if self.failed:
                return {"returncode": 1}
            return result("\n".join(k + " " + v[0] for k, v in self.live.items()))
        if argv[2] == "inspect":
            if argv[-2] == "{{.Image}}":
                return result("image")
            return result("foreign" if self.foreign else self.live[argv[-1]][1])
        if argv[1:3] in (["rm", "--force"], ["network", "rm"]):
            self.removed.append(argv[-1])
            if not self.stuck:
                del self.live[argv[-1]]
            return result()
        self.fail("unexpected simulated operation")

    def create(self, role="worker"):
        return self.managed.create(
            ["docker", "run", "--name", role, "--entrypoint", "python", "image"], role, role
        )

    def test_creation_race_and_failed_stop_write(self):
        self.racing = True
        with patch.object(self.managed, "save", side_effect=OSError):
            with self.assertRaises(ValueError):
                self.create()
        self.assertTrue(self.managed.halted.is_set())
        self.assertFalse((self.root / "STOPPED.json").exists())
        with self.assertRaises(ValueError):
            self.managed.call(["docker", "exec"])
        self.managed.call(["docker", "rm", "--force", "worker"])
        self.assertFalse(self.live)

    def test_network_and_proxy(self):
        self.managed.network("network", "create", "--internal", "mine")
        self.create("proxy")
        self.managed.cleanup()
        self.assertFalse(self.live)
        self.assertEqual(self.removed, [f"{i:064x}" for i in (2, 1)])
        self.assertTrue(all(event["absent"] for event in self.managed.events))

    def test_daemon_error(self):
        self.create()
        self.failed = True
        with self.assertRaises(ValueError):
            self.managed.cleanup()
        self.assertFalse(self.removed)
        self.assertNotIn("absent", self.managed.events[0])

    def test_foreign(self):
        self.create()
        self.foreign = True
        with self.assertRaises(ValueError):
            self.managed.cleanup()
        self.assertFalse(self.removed)

    def test_still_present(self):
        self.create()
        self.stuck = True
        with self.assertRaises(ValueError):
            self.managed.cleanup()
        self.assertFalse(self.managed.events[0]["absent"])

    def test_grader_timeout(self):
        self.timeout = True
        self.assertTrue(self.create("grader")["timed_out"])
        with self.assertRaises(ValueError):
            self.managed.cleanup()
        self.assertFalse(self.live)
        events = runner.load(self.root / "cleanup.json")["events"]
        self.assertTrue(
            any(event.get("removal", {}).get("returncode") == 0 and event["absent"] for event in events)
        )

    def test_image_mismatch(self):
        self.managed.command = lambda argv: {"returncode": 0, "stdout": "image-a"}
        with self.assertRaises(ValueError):
            runner.images(self.managed, self.root / "images.json", [task("a"), task("b")])
        self.assertEqual(len(runner.load(self.root / "images.json")), 2)


if __name__ == "__main__":
    unittest.main()
