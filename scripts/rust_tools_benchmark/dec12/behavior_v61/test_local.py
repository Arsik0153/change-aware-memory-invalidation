"""Small temporary trees and invented receipts only. No live phase or process."""

import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import runner
from behavior_v61 import wire
from runner import contract, intake, receipts, save, load, sha

cases = runner.run.real_cases


class Local(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        fixture = self.root / "fixture"
        for name in ("pkg/code", "tests/check", "config"):
            path = fixture / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("original")
        self.task = dict(
            id="generic",
            fixture=str(fixture),
            fixture_inventory=cases.inventory(fixture, {}),
            source_prefix="pkg",
            subject_module="pkg",
            symlinks={},
            asset_hashes={},
            require_source_unchanged=False,
            grader=str(self.root / "grader.py"),
            runtime_image="image",
            expected_acceptance_checks=1,
            expected_regression_counts=dict(
                collected=2, executed=2, passed=2, failed=0, skipped=0, xfailed=0, xpassed=0, error=0
            ),
            expected_regression_nodeids=["a", "b"],
        )
        self.folder = self.root / "launch" / "attempt"
        (self.folder / "evidence").mkdir(parents=True)
        self.workspace = self.folder / "workspace"
        shutil.copytree(fixture, self.workspace)
        self.scratch = self.workspace / ".pytest-tmp"
        self.start()

    def start(self):
        save(
            self.folder / "startup.json", intake.startup(self.task, self.workspace, self.task["fixture_inventory"])
        )
        save(self.folder / "evidence/scratch-start.json", dict(absent=True))

    def fake_grade(self, argv, timeout):
        self.assertIn("--network=none", argv)
        self.assertEqual(timeout, 120)
        stage = Path(next(a.split(",")[1][4:] for a in argv if ",dst=/workspace," in a))
        self.assertNotEqual(stage, self.workspace)
        self.assertFalse(os.path.lexists(stage / ".pytest-tmp"))
        self.assertFalse((stage / ".git").exists())
        self.assertEqual((stage / "tests/check").read_text(), "original")
        self.assertEqual((stage / "config").read_text(), "original")
        source = (stage / "pkg/code").read_text()
        self.assertEqual(source, (self.workspace / "pkg/code").read_text())
        passed = source == "reference"
        grade = dict(
            task_id="generic",
            quality=passed,
            acceptance=passed,
            failures=[] if passed else [[1, "mismatch"]],
            acceptance_checks_executed=1,
            imported_sources=dict(pkg="/workspace/pkg/code", other="/workspace/pkg/other"),
            regression=dict(nodeids=["a", "b"], counts=self.task["expected_regression_counts"], returncode=0),
        )
        return dict(argv=argv, stdout=json.dumps(grade), returncode=int(not passed))

    def grade(self, control=None):
        return intake.grade(
            cases, self.task, self.workspace, [], self.folder, self.fake_grade, save, control=control
        )

    def test_pytest_tree_and_source_changes(self):
        nested = self.scratch / "suite" / "case" / "sub"
        nested.mkdir(parents=True)
        (nested.parent / "file").write_text("discard")
        (nested / "link").symlink_to("../file")
        for i in range(11):
            (self.scratch / f"current{i}").symlink_to("/workspace/.pytest-tmp/suite/case")
        (self.workspace / ".git").mkdir()
        (self.workspace / ".git/index").write_text("metadata")
        for name in ("pkg/code", "tests/check", "config"):
            (self.workspace / name).write_text("reference")
        (self.workspace / "pkg/cache.pyc").write_bytes(b"cache")
        with patch.object(Path, "resolve", autospec=True, side_effect=self.resolve_safe(Path.resolve)):
            verdict = self.grade()
        self.assertTrue(runner.check_grade(self.folder, self.task, verdict))
        self.assertEqual(verdict["candidate_test_changes"], ["tests/check"])
        self.assertEqual(verdict["outside_source_changes"], ["config"])
        audit = load(self.folder / "intake.json")
        self.assertEqual(audit["changes_including_cache"], ["config", "pkg/cache.pyc", "pkg/code", "tests/check"])
        self.assertEqual(sum(r["type"] == "symlink" for r in audit["records"].values()), 12)
        self.assertEqual(audit["records"][".pytest-tmp/suite/case/file"]["sha256"], sha(nested.parent / "file"))
        self.assertEqual((nested / "link").readlink(), Path("../file"))
        self.assertEqual(
            load(self.folder / "submission-inventory.json")["production_source_changes"], ["pkg/code"]
        )
        sealed = runner.evidence(self.folder.parent)
        self.assertIn("attempt/intake.json", sealed)
        self.assertIn("attempt/submission-inventory.json", sealed)
        self.assertFalse(any("/workspace/" in k for k in sealed))

    def resolve_safe(self, original):
        def resolve(path, *args, **kwargs):
            self.assertFalse(path.is_relative_to(self.workspace))
            return original(path, *args, **kwargs)

        return resolve

    def test_controls_and_ordered_nodes(self):
        for role in ("original", "reference", "wrong"):
            with self.subTest(role=role):
                self.folder = self.root / role
                self.folder.mkdir()
                (self.workspace / "pkg/code").write_text(role)
                if role != "original":
                    (self.workspace / "tests/check").write_text("bad")
                inventory = cases.inventory(self.workspace, {})
                save(self.folder / "startup.json", intake.startup(self.task, self.workspace, inventory))
                verdict = self.grade(inventory)
                self.assertIs(runner.check_grade(self.folder, self.task, verdict), role == "reference")
                with self.assertRaises(ValueError):
                    runner.check_grade(
                        self.folder, dict(self.task, expected_regression_nodeids=["b", "a"]), verdict
                    )

    def test_escape_and_ambiguous_destinations(self):
        nested = self.scratch / "child"
        nested.mkdir(parents=True)
        (self.scratch / "file").touch()
        (self.scratch / "alias").symlink_to("child")
        for target in (
            "../../pkg/code",
            "/etc/passwd",
            "/workspace/.pytest-tmp-x/file",
            "/workspace/pkg/code",
            "/workspace/.pytest-tmp/../.pytest-tmp/file",
            "../alias",
            "../alias/../file",
            "../file/../file",
            "../missing",
            ".././file",
            "..//file",
            "../child",
            "link",
            "../a\\b",
        ):
            link = nested / "link"
            link.symlink_to(target)
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.grade()
            self.assertFalse(load(self.folder / "intake.json")["accepted"])
            self.assertFalse((self.folder / "grade-process.json").exists())
            link.unlink()

    def test_non_scratch_links_and_specials(self):
        self.scratch.mkdir()
        (self.scratch / "file").touch()
        for name in (
            "pkg/code",
            "tests/check",
            "outside",
            "pkg/.pytest-tmp",
            "tests/.pytest-tmp",
            "other/.pytest-tmp",
        ):
            path = self.workspace / name
            path.parent.mkdir(exist_ok=True)
            path.unlink(missing_ok=True)
            path.symlink_to("/workspace/.pytest-tmp/file")
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.grade()
            path.unlink()
        for path in (self.scratch / "child", self.workspace / "pkg/code"):
            os.link(self.workspace / "config", path)
            with self.assertRaises(ValueError):
                self.grade()
            path.unlink()
            os.mkfifo(path)
            with self.assertRaises(ValueError):
                self.grade()
            path.unlink()
        self.assertFalse((self.folder / "answers.json").exists())

    def test_startup_required_and_overlap(self):
        (self.folder / "startup.json").unlink()
        with self.assertRaises(FileNotFoundError):
            self.grade()
        self.start()
        (self.folder / "evidence/scratch-start.json").unlink()
        with self.assertRaises(FileNotFoundError):
            self.grade()
        for field in (dict(source_prefix=".pytest-tmp/pkg"), dict(fixture_inventory={".pytest-tmp/a": {}})):
            with self.assertRaises(ValueError):
                intake.startup(dict(self.task, **field), self.workspace, {})
        self.scratch.symlink_to("pkg")
        with self.assertRaises(ValueError):
            self.start()
        with self.assertRaises(ValueError):
            self.grade()
        self.scratch.unlink()
        self.scratch.mkdir()
        with self.assertRaises(ValueError):
            self.start()

    def test_byte_bound_counts_discarded(self):
        self.scratch.mkdir()
        (self.scratch / "file").write_bytes(bytes(1024))
        with patch.object(intake, "LIMIT", 100), self.assertRaises(ValueError):
            self.grade()
        self.assertFalse(load(self.folder / "intake.json")["accepted"])

    def test_release(self):
        paths = {k: self.root / name for k, name in contract.RELEASE_FILES.items()}
        for p in paths.values():
            save(p, {"tools": []})
        files = {p.name: sha(p) for p in paths.values()}
        paths.update(release=self.root / "SHA256SUMS", review=self.root / "review.json")
        nested = self.root / "sub/fixture/file"
        nested.parent.mkdir(parents=True)
        nested.write_text("data")
        files["sub/fixture/file"] = sha(nested)
        manifest = "".join(f"{digest}  {name}\n" for name, digest in files.items())
        paths["release"].write_text(manifest)
        review = dict(
            schema="cami-v61-release-review/1",
            profile="fast",
            server_alias="cami_code",
            materially_new=True,
            pilot="conditional_go",
            checksum_index_sha256=sha(paths["release"]),
            release_files_sha256=files,
        )
        save(paths["review"], review)
        with patch.object(contract, "RELEASE", sha(paths["release"])):
            self.assertEqual(contract.release(paths), [])
            with self.assertRaises(ValueError):
                contract.release(dict(paths, binary=paths["template"]))
            nested.parent.rename(self.root / "real")
            nested.parent.symlink_to(self.root / "real")
            with self.assertRaises(ValueError):
                contract.release(paths)
            nested.parent.unlink()
            (self.root / "real").rename(nested.parent)
        for bad in ("/absolute", "sub/./file", "sub//file", "sub/../file", "sub/"):
            paths["release"].write_text(manifest + f"{sha(nested)}  {bad}\n")
            save(paths["review"], dict(review, checksum_index_sha256=sha(paths["release"])))
            with patch.object(contract, "RELEASE", sha(paths["release"])), self.assertRaises(ValueError):
                contract.release(paths)
        paths["release"].write_text(manifest)
        save(paths["review"], review)

        paths["release"].write_text(manifest + manifest)
        with patch.object(contract, "RELEASE", sha(paths["release"])), self.assertRaises(ValueError):
            contract.release(paths)
        save(paths["review"], dict(review, checksum_index_sha256=sha(paths["release"])))
        with patch.object(contract, "RELEASE", sha(paths["release"])), self.assertRaises(ValueError):
            contract.release(paths)
        paths["release"].write_text(manifest)
        save(paths["review"], dict(review, release_files_sha256={k: "0" * 64 for k in files}))
        with patch.object(contract, "RELEASE", sha(paths["release"])), self.assertRaises(ValueError):
            contract.release(paths)

    def test_no_double_count(self):
        old = [
            dict(phase=k, scope="shared", seconds=None, observed_tokens=None)
            for k in ["task_preparation", "admission", "release"] + ["prior_stops"] * 16
        ]
        row = dict(phase="release", item="v61.build", scope="rust", seconds=None, observed_tokens=None)
        costs = contract.ledger(old, [row])
        self.assertEqual(costs[:19], old)
        self.assertAlmostEqual(sum(c["seconds"] or 0 for c in costs), 95.842776)
        self.assertEqual(sum(c["observed_tokens"] or 0 for c in costs), 92183)
        for additions in ([], [row, row], [dict(row, item="v5.rust")]):
            with self.assertRaises(ValueError):
                contract.ledger(old, additions)

    def test_wire(self):
        body = dict(
            model="gpt-6.1-sol",
            reasoning=dict(effort="high"),
            instructions="private stuff",
            input=[dict(role="developer", content="private context")],
            tools=[dict(name="skill", description="private skill")],
        )

        def measure(raw):
            return dict(tool_inventory_matches_expected=True)

        first = wire.checked(measure, json.dumps(body), True)
        self.assertNotIn("private", json.dumps(first))
        self.assertNotIn("common_context", wire.checked(measure, json.dumps(body), False))
        self.assertNotEqual(first["common_context"], wire.metadata(dict(body, instructions="changed")))
        self.assertTrue(wire.checked(measure, json.dumps(dict(body, model="wrong")), True)["capture_failed"])
        self.assertTrue(wire.checked(lambda _: {}, json.dumps(body), True)["capture_failed"])
        with self.assertRaises(ValueError):
            wire.metadata(dict(body, tools=[]))

    def test_failed_publication_retains_only_stopped_workspaces(self):
        marker = self.workspace / "pkg/code"
        marker.write_text("changed")
        original = runner.run.call, runner.run.grade
        for stopped in (False, True):
            with patch.object(runner.run, "execute", return_value={"container_cleanup_proven": stopped}):
                runner.attempt_run({}, self.task, {}, self.folder, "unused", True)
            self.assertEqual((runner.run.call, runner.run.grade), original)
            self.assertEqual((self.folder / "intake.json").exists(), stopped)
        audit = load(self.folder / "intake.json")
        self.assertFalse(audit["accepted"])
        self.assertEqual(audit["records"]["pkg/code"]["sha256"], sha(marker))
        self.assertFalse((self.folder / "grade-process.json").exists())

    def test_deleted_source_and_nested_scratch(self):
        (self.workspace / "pkg/code").unlink()
        with self.assertRaises(ValueError):
            self.start()
        self.scratch.mkdir()
        (self.scratch / ".pytest-tmp").mkdir()
        with self.assertRaises(ValueError):
            self.grade()
        self.assertIn(".pytest-tmp/.pytest-tmp", load(self.folder / "intake.json")["records"])

    def test_exact_four_zero_turn(self):
        tasks = [dict(self.task, id=name) for name in ("b", "a")]
        attempts = runner.v5.schedule(tasks)
        self.assertEqual([a["arm"] for a in attempts], ["rust", "native", "native", "rust"])
        protocol = dict(
            tasks=tasks,
            attempts=attempts,
            model=runner.MODEL,
            inventory_expectations={"image": {"rust": {}, "native": {}}},
        )
        directory = self.root / "preflight"
        for attempt in attempts:
            folder = directory / attempt["id"]
            e = folder / "evidence"
            e.mkdir(parents=True)
            rust = attempt["arm"] == "rust"
            sid = attempt["id"]
            save(folder / "start.json", dict(attempt=attempt))
            save(
                folder / "startup.json",
                dict(task_id=attempt["task_id"], scratch_absent=True, inventory=self.task["fixture_inventory"]),
            )
            save(folder / "publication.json", dict(status="passed"))
            for name in ("worker-process", "container-remove"):
                save(folder / (name + ".json"), dict(returncode=0))
            save(e / "scratch-start.json", dict(absent=True))
            save(e / "session.json", dict(id=sid, tokens=receipts.ZERO))
            save(e / "binding.json", dict(id=sid, model=runner.MODEL, location=dict(directory="/workspace")))
            save(e / "messages.json", [])
            save(e / "mcp.json", [dict(name="cami_code", status=dict(status="connected"))] if rust else [])
            save(
                e / "runtime-provenance.json",
                dict(
                    returncode=0,
                    outside_project_cwd=True,
                    stdout=json.dumps(dict(module="pkg", file="/workspace/pkg/code")),
                ),
            )
            common = [
                "cami.task_proxy_environment",
                "opencode.tool.skill",
                "opencode.tool.patch",
                "opencode.tool.shell",
            ]
            reads = ["opencode.tool." + k for k in ("read", "grep", "glob")]
            required = common if rust else common + reads
            save(
                e / "plugin-readiness.json",
                dict(
                    required=required,
                    excluded=reads if rust else [],
                    observed_states=dict.fromkeys(required, "active"),
                ),
            )
            worker = dict(
                assistant_requests=0,
                tools=[],
                usage_complete=False,
                observed_tokens=None,
                known_observed_tokens=0,
                session_tokens=receipts.ZERO,
            )
            save(e / "manifest.json", dict(worker, status="passed", turns=[], answers=[]))
            save(
                folder / "result.json",
                dict(
                    attempt,
                    **worker,
                    operational=True,
                    no_model_verified=True,
                    worker_returncode=0,
                    container_cleanup_proven=True,
                    state_removed=True,
                ),
            )
            save(folder / "metrics.json", runner.summarize(folder, {}, self.task, attempt))
            save(directory / (sid + "-clock.json"), dict(seconds=2))
        receipts.four(directory, protocol, False)
        for path, value in (
            (e / "messages.json", [{}]),
            (e / "scratch-start.json", {}),
            (e / "session.json", dict(id=sid, tokens=dict(receipts.ZERO, input=1))),
            (folder / "result.json", None),
        ):
            original = path.read_bytes()
            if value is None:
                path.unlink()
            else:
                save(path, value)
            with self.subTest(path=path), self.assertRaises((ValueError, KeyError)):
                receipts.four(directory, protocol, False)
            path.write_bytes(original)


if __name__ == "__main__":
    unittest.main()
