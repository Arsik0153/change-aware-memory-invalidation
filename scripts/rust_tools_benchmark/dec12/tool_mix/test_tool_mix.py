"""Small in-memory checks using round_costs' invented four-slot fixture."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tool_mix as mix
from test_round_costs import fixture, seal


class TestToolMix(unittest.TestCase):
    def test_shell(self):
        for command, expected in [
            ("ls; cat 'pytest; test'", "shell_inspect"),
            ("sed -n '2,5p' example && rg -n 'one|two' example", "shell_inspect"),
            ("python3 -m pytest -k 'a or b'", "shell_test"),
            ("PYTHONPATH=. python -m pytest && git diff --check", "mixed"),
            ("pytest; pytest", "shell_test"),
            ("git status; unfamiliar", "unknown"),
            ("sed -i '2d' example", "unknown"),
            ("rg --pre helper pattern", "unknown"),
            ("ls > example", "unknown"),
            ("cat $(pytest)", "unknown"),
            ("cat 'unfinished", "unknown"),
            ("ls\npytest", "unknown"),
            ("python -c pytest", "unknown"),
            ("echo pytest", "unknown"),
            ("", "unknown"), (None, "unknown"),
        ]:
            with self.subTest(command=command):
                self.assertEqual(mix.shell(command), expected)

    def test_partition_and_deletion(self):
        calls = [("rust_read", (0, 10)), ("rust_read", (2, 5)), ("shell_inspect", (4, 12)),
                 ("mixed", (7, 11)), ("unknown", (12, 14)), ("patch", (15, 15))]
        buckets, concurrent = mix.partition(calls)
        self.assertEqual(buckets, {"rust_read": 4, "rust_read+shell_inspect": 3,
                                   "mixed+rust_read+shell_inspect": 3, "mixed+shell_inspect": 1,
                                   "shell_inspect": 1, "unknown": 2})
        self.assertEqual(concurrent, 9)
        result = mix.bounds(calls, 14, 15)
        self.assertEqual(result["reads"], dict(max_saved_ms=4, remaining_ms=10, gap_ms=2.5))
        self.assertEqual(result["reads_and_inspection"], dict(max_saved_ms=8, remaining_ms=6, gap_ms=-1.5))
        self.assertEqual(mix.partition([]), ({}, 0))

    def test_verified_and_redacted(self):
        report, phase, files = fixture()
        report["rows"][1]["quality"] = report["all_external_checks_passed"] = True
        data, a, b = seal(report, phase, files)
        result = mix.analyze(data.__getitem__, a, b)
        self.assertNotIn("private", json.dumps(result))
        self.assertEqual([s["union_ms"] for s in result["slots"]], [90]*4)
        self.assertEqual([s["slot"] for s in result["slots"] if "bounds" in s], [1, 4])
        self.assertEqual([c["kind"] for c in result["slots"][0]["calls"]],
                         ["unknown", "other", "patch", "unknown", "patch"])
        with patch.object(mix, "classify", side_effect=AssertionError):
            for key in data:
                damaged = {**data, key: data[key] + b" "}
                with self.assertRaises(ValueError):
                    mix.analyze(damaged.__getitem__, a, b)
            with self.assertRaises(ValueError):
                mix.analyze(data.__getitem__, b, a)
            failed, a, b = seal(*fixture())
            with self.assertRaises(ValueError):
                mix.analyze(failed.__getitem__, a, b)


if __name__ == "__main__":
    unittest.main()
