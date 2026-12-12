"""Synthetic V5 aggregate metadata only."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import chart
import publish as p

PIN = "a" * 64
SECRET = "PRIVATE<script>secret</script>"


def fixture():
    rows = []
    for i, arm in enumerate(p.SCHEDULE):
        task = f"PRIVATE{i // 2}"
        rows.append(dict(
            dict.fromkeys(p.FLAGS, True), id=f"{i // 2 + 1:02d}-{task}-{arm}", task_id=task,
            repetition=1, arm=arm, quality=i != 1, assistant_requests=2, hook_invocations=2,
            failed_commands=1, failed_tool_calls=0, acceptance_checks_executed=3,
            regression_counts=dict(dict.fromkeys(p.REGRESSION, 0), collected=2, executed=2, passed=2),
            known_observed_tokens=15, observed_tokens=15,
            session_tokens=dict(input=1, output=2, reasoning=3, cache=dict(read=4, write=5)),
            tool_calls=dict(shell=2, execute=1), by_tool_union_seconds=dict(shell=1, execute=1),
            tool_union_seconds=1.5, preflight_seconds=1, launch_seconds=[4, 8, 5, 10][i],
            charged_seconds=[5, 9, 6, 11][i], charged_observed_tokens=None,
            client_seconds=3, repeated_tool_fields_tokens_proxy=16, raw_body_tokens_proxy=40,
            first_seen_transmitted_function_calls=2, provider_tiers=[SECRET]))
    phases = {k: dict(started=True, verified=True, stopped=False, seconds=n, issues=[],
                      expected_sha256=PIN, sha256=PIN) for k, n in zip(p.PHASES, (0, 4, 27))}
    return dict(rows=rows, complete=True, partial=False, controller_sha256=PIN, expected_controller_sha256=PIN,
                protocol_sha256=PIN, phases=phases, issues=[], all_external_checks_passed=False,
                rust_setup_seconds_in_freeze=0, prior_costs=[
                    dict(phase=k, scope="shared", seconds=0, observed_tokens=None, note=SECRET)
                    for k in ("release", "admission", "task_preparation", "prior_stops")])


class Publication(unittest.TestCase):
    def test_pairs(self):
        data = p.analyze(fixture(), [])
        stats = data["comparisons"]
        self.assertEqual(stats["launch_seconds"], dict(rust_over_native=[.5, 2], median=1.25,
                                                        sums=dict(native=13, rust=14)))
        self.assertIsNone(stats["charged_observed_tokens"]["sums"]["rust"])
        self.assertIsNone(stats["strict_tool_provider_tokens"]["median"])
        self.assertEqual(stats["tool_union_seconds"]["sums"]["rust"], 3)
        html = chart.render(data)
        self.assertIn("провал", html)
        self.assertIn("width:40%", html)
        self.assertNotIn("PRIVATE", html + json.dumps(data))
        self.assertNotIn("<script", html)
        self.assertIsNone(p.compare([{"x": x} for x in (4, 0, 1, 0)], "x")["median"])

    def test_distrust(self):
        for change in (lambda d: d.update(partial=True, issues=[SECRET]),
                       lambda d: d["phases"]["launch"].update(stopped=True),
                       lambda d: d["rows"][2].update(assistant_requests=True),
                       lambda d: d["rows"][2].update(observed_tokens=14),
                       lambda d: d["rows"][2].update(charged_observed_tokens=15),
                       lambda d: d["rows"][2]["tool_calls"].update({SECRET: 1}),
                       lambda d: d["rows"][2].update(started=False, complete=False, quality=None)):
            report = fixture()
            change(report)
            data = p.analyze(report, [])
            self.assertIsNone(data["comparisons"])
            self.assertEqual(len(data["rows"]), 4)
            self.assertEqual(data["rows"][0]["launch_seconds"], 4)
            html = chart.render(data)
            self.assertNotIn('class="bar ', html)
            self.assertNotIn("PRIVATE", html + json.dumps(data))

    def test_stopped(self):
        report = fixture()
        report.update(complete=False, partial=True, prior_costs=None, issues=[SECRET])
        report["phases"]["launch"] = dict(started=True, stopped=True, issues=[SECRET], seconds=7)
        for i in (1, 2, 3):
            report["rows"][i] = dict(arm=p.SCHEDULE[i], started=False, complete=False, quality=None)
        data = p.analyze(report, [])
        self.assertIsNone(data["comparisons"])
        self.assertEqual(data["phases"]["launch"]["seconds"], 7)
        self.assertEqual(data["rows"][0]["known_observed_tokens"], 15)
        for row in data["rows"][1:]:
            self.assertFalse(row["started"])
            for key in ("quality", "observed_tokens", "launch_seconds", "tool_union_seconds"):
                self.assertIsNone(row[key])
        self.assertNotIn("PRIVATE", chart.render(data) + json.dumps(data))

    def test_sends(self):
        h = dict(schema="cami-wire-counts/1", encoding="o200k_base", content_exported=False,
                 hook_before_delivery=True, model_and_effort_match=True, tool_inventory_matches_expected=True,
                 tool_schema_sha256=PIN, tool_inventory_expected_sha256=PIN, tool_names=[SECRET],
                 categories={k: dict(tokens_proxy=i) for i, k in enumerate(p.CATEGORIES, 1)},
                 repeated_tool_fields_tokens_proxy=8, raw_body_tokens_proxy=20,
                 first_seen_transmitted_function_calls=1)
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            path = Path(tmp) / "counts"
            path.write_text("\n".join(json.dumps(dict(h, hook_sequence=i)) for i in (1, 2)))
            pin = hashlib.sha256(path.read_bytes()).hexdigest()
            data = p.analyze(fixture(), [("1", pin, path)])
            self.assertEqual(data["rows"][0]["tool_definitions"], 2)
            self.assertEqual(data["rows"][0]["sends"][1]["function_outputs"], 3)
            self.assertIsNone(data["comparisons"]["function_calls"]["median"])
            self.assertNotIn("PRIVATE", chart.render(data) + json.dumps(data))
            self.assertIsNone(p.analyze(fixture(), [("1", PIN, path)])["comparisons"])
            report = fixture()
            report["rows"][0]["raw_body_tokens_proxy"] += 1
            self.assertIsNone(p.analyze(report, [("1", pin, path)])["comparisons"])

    def test_cli(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            path, out = Path(tmp) / "report", Path(tmp) / "publication"
            path.write_text(json.dumps(fixture()))
            args = ["publish", str(path), "--out", str(out), "--sha256", PIN]
            with patch("sys.argv", args):
                with self.assertRaises(SystemExit):
                    p.main()
                self.assertFalse(out.exists())
                args[-1] = hashlib.sha256(path.read_bytes()).hexdigest()
                p.main()
                self.assertEqual({x.name for x in out.iterdir()}, {"index.html", "results.json"})
                with self.assertRaises(SystemExit):
                    p.main()
        for raw in ('{"x":2,"x":3}', 'NaN', '1e9999'):
            with self.assertRaises(ValueError):
                p.decode(raw)


if __name__ == "__main__":
    unittest.main()
