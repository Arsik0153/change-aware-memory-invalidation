"""Pure local metadata/accounting checks. No executable, session, or task invoked."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import runner
import summary
import wire


class Utilities(unittest.TestCase):
    def test_schedule(self):
        rows = runner.schedule([{"id": "z"}, {"id": "a"}])
        self.assertEqual([(r["task_id"], r["arm"]) for r in rows],
                         [("a", "rust"), ("a", "native"), ("z", "native"), ("z", "rust")])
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
            result = wire.checked(lambda _: {}, raw)
            self.assertEqual(result.get("capture_failed", False), effort != "high")

    def test_private_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "runtime").mkdir()
            source = root / "source"
            source.mkdir()
            asset = source / "data"
            asset.write_bytes(b"")
            asset.chmod(0o400)
            task = {"id": "test", "fixture": str(source), "symlinks": {},
                    "fixture_inventory": runner.run.real_cases.inventory(source, {}),
                    "grader": str(asset), "grader_sha256": runner.sha(asset), "asset_hashes": {}}
            runner.stage_task(root, task)
            self.assertEqual(asset.stat().st_mode & 0o777, 0o400)
            self.assertEqual(Path(task["grader"]).stat().st_mode & 0o777, 0o444)
            self.assertEqual((Path(task["fixture"]) / "data").stat().st_mode & 0o777, 0o644)
            self.assertEqual(task["fixture_inventory"], runner.run.real_cases.inventory(task["fixture"], {}))

    def test_intervals(self):
        def span(a, b):
            return {"time": {"ran": a, "completed": b}}
        self.assertEqual(summary.union([span(5, 9), span(1, 7), span(6, 6), span(11, 12)]), .009)
        self.assertEqual(summary.union([]), 0)
        self.assertIsNone(summary.union([span(4, 3)]))
        self.assertIsNone(summary.union([span(1, 2), {}]))
        self.assertIsNone(summary.known([2, None]))

    def test_charge_conservation_and_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            attempts = runner.schedule([{"id": "2"}, {"id": "1"}])
            protocol = {"attempts": attempts, "inventory_expectations": {"img": {"rust": {}, "native": {}}},
                        "prior_costs": [{"scope": "shared", "seconds": 8, "observed_tokens": 12},
                                        {"scope": "rust", "seconds": 6, "observed_tokens": None}]}
            for phase in ("freeze", "preflight", "launch"):
                folder = root / phase
                folder.mkdir()
                if phase == "freeze":
                    runner.save(folder / "rust-setup.json", {"seconds": 2})
                else:
                    for attempt in attempts:
                        (folder / attempt["id"]).mkdir()
                        runner.save(folder / (attempt["id"] + "-clock.json"), {"seconds": 1})
                runner.save(folder / "phase.json", {"protocol_sha256": "seal", "passed": True,
                            "evidence": runner.evidence(folder), "seconds": 10})
            metrics = {"complete": True, "quality": False, "observed_tokens": 8}
            with patch.object(summary, "summarize", return_value=metrics), patch("builtins.print"):
                summary.report(root, protocol, "seal", runner.evidence)
            result = runner.load(root / "report.json")
            self.assertFalse(result["all_external_checks_passed"])
            self.assertEqual(result["comparisons"]["charged_seconds"]["sums"], {"native": 18, "rust": 26})
            self.assertIsNone(result["comparisons"]["charged_observed_tokens"]["median"])
            runner.save(root / "preflight/STOPPED.json", {"reason": "first"})
            runner.save(root / "preflight/STOPPED.json", {"reason": "next"})
            self.assertEqual(runner.load(root / "preflight/STOPPED.json")["reason"], "first")
            with self.assertRaises(ValueError):
                runner.prior(root, "preflight", "seal")

    def test_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = summary.summarize(Path(tmp), {})
            self.assertFalse(row["complete"])
            for key in ("quality", "tool_union_seconds", "observed_tokens", "repeated_tool_fields_tokens_proxy"):
                self.assertIsNone(row[key])


if __name__ == "__main__":
    unittest.main()
