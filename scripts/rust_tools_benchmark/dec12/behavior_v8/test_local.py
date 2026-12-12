"""Small invented metadata only. Never invoke a worker, grader or phase."""

from copy import deepcopy
import json
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from behavior_v8.runner import ROOT, engine, handoff, isolation  # noqa: E402
from integrity import load, sha  # noqa: E402

cases = engine.run.real_cases
ROLES = handoff.admission.ROLES
COUNTS = dict(collected=2, executed=2, passed=2, failed=0, skipped=0, xfailed=0, xpassed=0, error=0)
NODES = ["tests/test_items.py::test_alpha", "tests/test_items.py::test_beta[param::1]"]
EXTRA = [
    dict(
        item="v8." + name,
        phase=name,
        scope="rust" if name == "release" else "shared",
        seconds=None,
        observed_tokens=None,
    )
    for name in ("release", "task_preparation", "admission", "prior_stops")
] + [
    dict(
        item="v8.stopped_selection",
        phase="prior_stops",
        scope="shared",
        seconds=74.088435,
        observed_tokens=None,
    )
]


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, sort_keys=True))
    return dict(path=str(path), sha256=sha(path))


def process(task, role, regression_failure=False):
    """Only substitute the external command. Keep staging and verdicts real."""
    counts = dict(COUNTS, failed=1, passed=1) if regression_failure else COUNTS
    failures = {
        "base": [[4, "mismatch"], [3, "mismatch"]],
        "wrong": [[3, "mismatch"]],
        "reference": [],
    }[role]
    grade = dict(
        task_id=task["id"],
        failures=failures,
        acceptance=not failures,
        quality=not failures and not regression_failure,
        acceptance_checks_executed=4,
        imported_sources=dict(pkg="/workspace/pkg/a", b="/workspace/pkg/b"),
        regression=dict(counts=counts, nodeids=NODES, returncode=int(regression_failure)),
    )

    def invoke(argv, timeout):
        assert timeout == 120
        return dict(argv=argv, returncode=int(not grade["quality"]), stdout=json.dumps(grade))

    return invoke


def pins(task):
    return {
        k: v["sha256"] for k, v in task["fixture_inventory"].items() if not k.startswith("pkg/")
    }


class Local(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_controller(self):
        pins = engine.controller()
        self.assertTrue(all(str(p) in pins for p in HERE.glob("*.py")))
        self.assertEqual(ROOT, engine.ROOT)
        self.assertEqual(ROOT.name, "dec12-behavior-v8b-runner")
        self.assertEqual(handoff.ID_ROOT, ROOT.with_name("dec12-behavior-v8b-admission"))
        self.assertEqual(handoff.INPUT_ROOT, ROOT.with_name("dec12-behavior-v8b-inputs"))
        self.assertEqual(handoff.IDS, ("behavior-v8b-01", "behavior-v8b-02"))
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
        self.assertEqual([r for r in rows if r["item"] == "v8.stopped_selection"], [EXTRA[-1]])
        for additions in (
            EXTRA[1:],
            EXTRA[:-1],
            EXTRA[:-1] + [dict(EXTRA[-1], scope="rust")],
            EXTRA[:-1] + [dict(EXTRA[-1], seconds=74.088436)],
            EXTRA[:-1] + [dict(EXTRA[-1], phase="admission")],
            EXTRA + [EXTRA[-1]],
            EXTRA + EXTRA,
            EXTRA + [historical[0]],
            EXTRA + [dict(EXTRA[0], item="v8.x", seconds=False)],
        ):
            with self.assertRaises(ValueError):
                handoff.ledger(old, additions)

    def task(self, key, digit, *, conftest=True):
        fixture = self.root / "admitted" / key / "fixture"
        source = self.root / "frozen" / key / "source"
        for root in (fixture, source):
            for name in (
                "pkg/a",
                "pkg/b",
                "tests/test_items.py",
                "pytest.ini",
                "data/items",
            ):
                write(root / name, "base")
            if conftest:
                write(root / "tests/conftest.py", "base")
        grader = write(source.parent / "grade.py", "inert")
        return dict(
            id=key,
            kind="repository",
            repository="repo-" + key,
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

    def record(self, task, seal, role, regression_failure=False, *, canary=True):
        case = self.root / "admitted" / task["id"] / role
        case.mkdir()
        source = Path(task["fixture"])
        if role != "base":
            source = shutil.copytree(source, case / "source")
            write(source / "pkg/a", role)
            (source / "tests/conftest.py").write_text(
                "raise RuntimeError('untrusted tests')\n" if canary else "pass\n"
            )
        verdict = cases.grade(task, source, [], case, process(task, role, regression_failure))
        grade = load(case / "grade-result.json")
        policy = load(case / "submission-inventory.json")
        files = {k.name: sha(k) for k in case.glob("*.json")}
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
        changes = {
            k: policy["inventory"].get(k)
            for k in policy["tracked_input_changes"] + policy["added_noncache_paths"]
        }
        return dict(
            failures=grade["failures"], changes=changes, imported_sources=grade["imported_sources"]
        )

    def staged(self, task):
        directory = self.root / "offline"
        (directory / "runtime").mkdir(parents=True, exist_ok=True)
        copy = deepcopy(task)
        engine.v5.stage_task(directory, copy)
        return copy

    def offline(self, task, role, *, failed=False, candidate=None):
        case = Path(task[ROLES[role]]["path"]).parent
        folder = self.root / "offline" / task["id"] / (role + str(failed))
        folder.mkdir(parents=True)
        source = Path(task["fixture"]) if role == "base" else case / "source"
        inventory = load(case / "submission-inventory.json")["inventory"]
        answers = []
        if candidate:
            source = candidate
            inventory = task["fixture_inventory"]
            answers = ["synthetic"]
            write(folder / "evidence/manifest.json", dict(answers=answers))
            write(folder / "evidence/scratch-start.json", dict(absent=True))
        write(
            folder / "startup.json",
            engine.intake.startup(task, Path(task["fixture"]) if candidate else source, inventory),
        )
        resources = engine.v5.Resources(folder, process(task, role, failed), write)
        resources.binding = dict(image=task["runtime_image"])
        with patch.object(resources, "remove"):
            verdict = engine.intake.grade(
                cases,
                task,
                source,
                answers,
                folder,
                resources.call,
                write,
                control=None if candidate else inventory,
            )
        write(folder / "verdict.json", verdict)
        return folder, verdict

    def reviewed(self, key, **options):
        task = self.task(key, "1")
        task["protected_files_sha256"] = pins(task)
        task["reviewed_controls"] = {
            role: self.record(task, "seal", role, **options) for role in ROLES
        }
        return task

    def test_controls_at_both_boundaries(self):
        from behavior_v61 import runner as legacy

        task = self.reviewed(handoff.IDS[0])
        staged = self.staged(task)
        bad = self.reviewed(handoff.IDS[1], regression_failure=True)
        for role in ROLES:
            record = Path(task[ROLES[role]]["path"])
            handoff.admitted_control(task, role, record, "seal", cases)
            folder, verdict = self.offline(staged, role)
            engine.check_control(folder, staged, role, record.parent)
            for key, wrong in (("changes", {"extra": None}), ("failures", [[2, "mismatch"]])):
                with (
                    patch.dict(staged["reviewed_controls"][role], {key: wrong}),
                    self.assertRaises(ValueError),
                ):
                    engine.check_control(folder, staged, role, record.parent)
            with (
                patch.dict(staged, protected_test_nodeids=NODES[::-1]),
                self.assertRaises(ValueError),
            ):
                engine.check_control(folder, staged, role, record.parent)
            if role != "reference":
                folder, verdict = self.offline(staged, role, failed=True)
                legacy.check_control(folder, staged, role, record.parent)
                self.assertIs(engine.check_grade(folder, staged, verdict), False)
                with self.assertRaisesRegex(ValueError, "control regression failed"):
                    engine.check_control(folder, staged, role, record.parent)
                with self.assertRaisesRegex(ValueError, "control regression failed"):
                    handoff.admitted_control(
                        bad, role, Path(bad[ROLES[role]]["path"]), "seal", cases
                    )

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
        # Exercise replacement in one fixture and a newly added canary in the other.
        tasks = [self.task(key, "a", conftest=key == handoff.IDS[0]) for key in handoff.IDS]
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
            screened_images={t["repository"]: t["runtime_image"] for t in tasks},
            protected_files_sha256={t["id"]: pins(t) for t in tasks},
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
                staged = self.staged(task)
                for role, field in ROLES.items():
                    folder, _ = self.offline(staged, role)
                    engine.check_control(folder, staged, role, Path(task[field]["path"]).parent)
            self.assertEqual(
                [a["arm"] for a in engine.v5.schedule(verified)],
                ["rust", "native", "native", "rust"],
            )
            with patch.dict(
                review["screened_images"], {tasks[0]["repository"]: "sha256:" + "f" * 64}
            ):
                write(paths["admission_review"], review)
                with self.assertRaisesRegex(ValueError, "screened images"):
                    handoff.verify_tasks(paths, fake)
            controls[handoff.IDS[1]]["wrong"]["failures"] = []
            write(paths["admission_review"], review)
            with self.assertRaisesRegex(ValueError, "semantic outcome"):
                handoff.verify_tasks(paths, fake)

    def test_shared_image_still_checks_both_repositories_and_arms(self):
        image = "sha256:" + "1" * 64
        other = "sha256:" + "2" * 64
        tasks = [self.task(key, "1") for key in handoff.IDS]
        first, second = tasks
        approved = {task["repository"]: image for task in tasks}
        handoff.screened(tasks, approved)
        with patch.dict(second, repository=first["repository"]), self.assertRaises(ValueError):
            handoff.screened(tasks, {first["repository"]: image})
        with patch.dict(second, id="behavior-v8-02"), self.assertRaises(ValueError):
            handoff.screened(tasks, approved)
        with patch.dict(second, runtime_image=other):
            with self.assertRaises(ValueError):
                handoff.screened(tasks, approved)
            handoff.screened(tasks, {first["repository"]: image, second["repository"]: other})
        # The inherited image gate loops over tasks even for the same ID.
        resources = Mock()
        ok = dict(returncode=0, stdout=image)
        resources.command.side_effect = [ok, ok, ok, dict(ok, stdout=other)]
        path = self.root / "images.json"
        engine.v5.images(resources, path, tasks)
        self.assertEqual(len(load(path)), 2)
        with self.assertRaisesRegex(ValueError, "image identity mismatch"):
            engine.v5.images(resources, self.root / "changed.json", tasks)
        self.assertEqual(resources.command.call_count, 4)

        # V6.1 indexes the common arm catalogs by image, and receipts by attempt.
        arms = {arm: dict(schema_sha256=arm) for arm in ("native", "rust")}
        protocol = dict(
            tasks=tasks,
            attempts=engine.v5.schedule(tasks),
            model=engine.MODEL,
            inventory_expectations={image: arms},
        )
        for attempt in protocol["attempts"]:
            folder = self.root / attempt["id"]
            write(folder / "result.json", attempt)
            write(folder / "metrics.json", {})
            write(self.root / (attempt["id"] + "-clock.json"), dict(seconds=1))
        with (
            patch.object(engine.receipts, "summarize", return_value={}) as summarize,
            patch.object(engine.receipts, "validate") as validate,
        ):
            engine.receipts.four(self.root, protocol, True)
            self.assertEqual(validate.call_count, 4)
            self.assertEqual(
                [(c.args[2]["id"], c.args[1]["schema_sha256"]) for c in summarize.call_args_list],
                [
                    (first["id"], "rust"),
                    (first["id"], "native"),
                    (second["id"], "native"),
                    (second["id"], "rust"),
                ],
            )

    def test_protected_files_and_node_paths(self):
        task = self.reviewed(handoff.IDS[0])
        protected = task["protected_files_sha256"]
        for name in protected:
            with patch.dict(protected, {name: "0" * 64}), self.assertRaises(ValueError):
                isolation.protected(task)
        for name in ("tests/test_items.py", "tests/conftest.py", "pytest.ini"):
            with patch.dict(protected), self.assertRaises(ValueError):
                del protected[name]
                isolation.protected(task)
        for name in ("../pkg", "./pkg", "pkg/", "pkg//x", "/pkg", "tests", "."):
            with patch.dict(task, source_prefix=name), self.assertRaises(ValueError):
                isolation.protected(task)
        for name in ("data/../items", "/other/data/items", "data//items", "pkg/a", "items"):
            with (
                patch.dict(task, protected_test_nodeids=[name + "::test"]),
                self.assertRaises(ValueError),
            ):
                isolation.protected(task)
        with patch.dict(task, protected_test_nodeids=["/workspace/" + NODES[0]]):
            isolation.protected(task)
        with (
            patch.dict(protected, {"data//items": protected["data/items"]}),
            self.assertRaises(ValueError),
        ):
            isolation.protected(task)

        # The old adapter classifies the nested test as production even when
        # the root candidate canary is present and the node IDs never change.
        name = "pkg/tests/unit.py"
        write(Path(task["fixture"]) / name, "original")
        task["fixture_inventory"] = cases.inventory(task["fixture"], {})
        source = Path(task[ROLES["wrong"]]["path"]).parent / "source"
        write(source / name, "replacement")
        policy = cases.submission_inventory(task, source)
        self.assertIn(name, policy["production_source_changes"])
        self.assertEqual(policy["candidate_test_changes"], ["tests/conftest.py"])
        with self.assertRaisesRegex(ValueError, "missing test"):
            isolation.protected(task)
        protected[name] = task["fixture_inventory"][name]["sha256"]
        with self.assertRaisesRegex(ValueError, "replaceable"):
            isolation.protected(task)

    def test_canary_is_not_just_any_test_edit(self):
        task = self.reviewed(handoff.IDS[0], canary=False)
        for role in ("reference", "wrong"):
            with self.assertRaisesRegex(ValueError, "isolation drift"):
                handoff.admitted_control(task, role, Path(task[ROLES[role]]["path"]), "seal", cases)

    def test_exact_commands_and_imports(self):
        task = self.reviewed(handoff.IDS[0])
        staged = self.staged(task)
        for role in ROLES:
            case = Path(task[ROLES[role]]["path"]).parent
            offline, _ = self.offline(staged, role)
            for current, folder, owned in ((task, case, False), (staged, offline, True)):
                verdict = (
                    load(folder / "verdict.json")
                    if owned
                    else load(case / "receipt.json")["verdict"]
                )
                policy = load(folder / "submission-inventory.json")
                raw = load(folder / "grade-process.json")
                argv = raw["argv"]

                def check():
                    handoff.control(folder, current, role, verdict, policy, owned=owned)

                check()
                entry = argv.index("--entrypoint")
                grader = next(s for s in argv if ",dst=/grader/grade.py," in s)
                shortened = [
                    "docker",
                    "run",
                    "--pull=never",
                    "--network=none",
                    grader,
                    *argv[entry : entry + 6],
                ]
                for bad in (shortened, argv[:2] + ["--privileged"] + argv[2:], argv[:-1]):
                    write(folder / "grade-process.json", dict(raw, argv=bad))
                    with self.assertRaises(ValueError):
                        check()
                for i, value in enumerate(argv):
                    with self.subTest(role=role, owned=owned, arg=i), self.assertRaises(ValueError):
                        isolation.command(
                            folder, current, argv[:i] + [value + "x"] + argv[i + 1 :], owned=owned
                        )
                for before, after in (
                    ("/canonical-grade-", "/../canonical-grade-"),
                    ("dst=/workspace,readonly", "dst=/workspace,rw"),
                    (str(current["grader"]), task["grader"] if owned else staged["grader"]),
                    ("answers.json,dst", "other.json,dst"),
                    ("empty-reference-facts,dst", "source,dst"),
                ):
                    bad = [v.replace(before, after) for v in argv]
                    with self.assertRaises(ValueError):
                        isolation.command(folder, current, bad, owned=owned)
                write(folder / "grade-process.json", raw)
                refs = folder / "empty-reference-facts"
                write(refs / "leak", "bad")
                with self.assertRaisesRegex(ValueError, "references"):
                    check()
                (refs / "leak").unlink()
                write(folder / "answers.json", ["leak"])
                with self.assertRaises(ValueError):
                    check()
                (folder / "answers.json").write_text("[]\n")
                check()
                # Both claimed files exist and pass the historical prefix check.
                moved = load(folder / "grade-result.json")
                moved["imported_sources"]["b"] = "/workspace/pkg/a"
                write(folder / "grade-result.json", moved)
                altered = dict(raw, stdout=json.dumps(moved))
                write(folder / "grade-process.json", altered)
                if owned:
                    proof = load(folder / "grade-stage.json")
                    write(
                        folder / "grade-stage.json",
                        dict(proof, process_sha256=isolation.digest(altered)),
                    )
                self.assertIs(engine.check_grade(folder, current, verdict), role == "reference")
                with self.assertRaisesRegex(ValueError, "control import drift"):
                    check()

    def test_copy_permutations_preserve_multiplicity_and_ordered_failures(self):
        task = self.reviewed(handoff.IDS[0])
        role = "wrong"
        case = Path(task[ROLES[role]]["path"]).parent
        source = case / "source"
        review = task["reviewed_controls"][role]
        for name in ("pkg/new1", "pkg/new2"):
            write(source / name, "new")
        policy = cases.submission_inventory(task, source)
        review["changes"].update(
            {k: policy["inventory"][k] for k in policy["added_noncache_paths"]}
        )
        permuted = deepcopy(policy)
        for key in isolation.POLICY_PATHS:
            permuted[key].reverse()
        self.assertNotEqual(permuted, policy)
        write(case / "submission-inventory.json", permuted)
        receipt = load(case / "receipt.json")
        receipt["files"]["submission-inventory.json"] = sha(case / "submission-inventory.json")
        task[ROLES[role]] = write(case / "receipt.json", receipt)
        task["asset_hashes"][str(case / "receipt.json")] = task[ROLES[role]]["sha256"]
        handoff.admitted_control(task, role, case / "receipt.json", "seal", cases)
        staged = self.staged(task)
        # Permute the independently observed policy inside V6.1 intake too.
        with patch.object(cases, "submission_inventory", side_effect=[permuted, policy]):
            folder, _ = self.offline(staged, role)
        engine.check_control(folder, staged, role, case)
        permuted["added_noncache_paths"].append("pkg/new1")
        write(folder / "submission-inventory.json", permuted)
        with self.assertRaises(ValueError):
            engine.check_control(folder, staged, role, case)
        base = task["reviewed_controls"]["base"]
        base["failures"].reverse()
        with self.assertRaisesRegex(ValueError, "semantic outcome"):
            handoff.admitted_control(task, "base", Path(task[ROLES["base"]]["path"]), "seal", cases)

    def test_stage_replacement_before_invocation(self):
        task = self.staged(self.reviewed(handoff.IDS[0]))
        copytree = shutil.copytree

        def corrupt(src, dst, *args, **kwargs):
            result = copytree(src, dst, *args, **kwargs)
            if Path(dst).name == "workspace":
                write(Path(dst) / "data/items", "changed")
            return result

        with (
            patch.object(shutil, "copytree", corrupt),
            self.assertRaisesRegex(ValueError, "staged file drift"),
        ):
            self.offline(task, "wrong")

    def test_candidate_negative_and_unknown_in_all_summaries(self):
        task = self.staged(self.reviewed(handoff.IDS[0]))
        workspace = shutil.copytree(task["fixture"], self.root / "candidate")
        for name in (
            "pkg/a",
            "pkg/__pycache__/stale.pyc",
            "tests/test_items.py",
            "tests/new",
            "pytest.ini",
            "data/items",
        ):
            write(workspace / name, "candidate")
        self.assertIs(engine.summarize, engine.receipts.summarize)
        self.assertIs(engine.summarize, engine.report.__globals__["summarize"])
        for role, failed, quality in (
            ("reference", False, True),
            ("wrong", False, False),
            ("reference", True, False),
        ):
            folder, verdict = self.offline(task, role, failed=failed, candidate=workspace)
            write(folder / "worker-process.json", dict(returncode=0))
            result = dict(verdict, task_id=task["id"], worker_returncode=0)
            for key in isolation.VERDICT_PATHS:
                result[key].reverse()
            write(folder / "result.json", result)

            def grade():
                return engine.summarize(folder, {}, task, {"task_id": task["id"]})["quality"]

            self.assertIs(grade(), quality)
            write(folder / "answers.json", [])
            self.assertIsNone(grade())
            (folder / "answers.json").write_text('["synthetic"]\n')
            self.assertIs(grade(), quality)
            (folder / "grade-stage.json").unlink()
            self.assertIsNone(grade())

    def test_handoff_bindings(self):
        self.enterContext(patch.object(handoff, "INPUT_ROOT", self.root))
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
        for suffix in ("v61-runner", "v8-runner", "v8-inputs", "v8-admission"):
            with self.assertRaisesRegex(ValueError, "closed handoff"):
                handoff.ordinary(self.root / ("dec12-behavior-" + suffix) / "anything")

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
