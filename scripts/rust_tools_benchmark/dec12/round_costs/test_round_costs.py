"""Invented records. No file or process access."""

from hashlib import sha256
import json
import unittest

import round_costs as costs


def encode(obj):
    return json.dumps(obj).encode()


def pin(data):
    return sha256(data).hexdigest()


def usage(n):
    return dict(input=n, output=2*n, reasoning=3*n, cache=dict(read=4*n, write=5*n))


def fixture():
    files, rows = {}, []
    for i, arm in enumerate(costs.ARMS):
        key = "private-a" if i < 2 else "private-b"
        attempt = dict(id=f"{i // 2 + 1:02d}-{key}-{arm}", task_id=key, arm=arm, repetition=1)
        folder = attempt["id"] + "/"
        sid = f"private-session{i}"
        files[folder + "start.json"] = dict(attempt=attempt)
        files[folder + "evidence/binding.json"] = dict(id=sid)
        files[folder + "evidence/admission-0.json"] = dict(session_id=sid)
        files[folder + "evidence/session.json"] = dict(id=sid, tokens=usage(5))
        messages, tools, hooks = [dict(type="user", id="private-user", text="private")], [], []
        for j, names in enumerate([["shell", "private-tool"], ["patch"], ["execute"], ["patch"], []]):
            t = 100*j
            content = [dict(type="text", text="private"), dict(type="reasoning", text="private")]
            for k, name in enumerate(names):
                ident = f"private-call{j}{k}"
                status = "error" if j == 1 else "completed"
                content.append(dict(type="tool", id=ident, name=name, state=dict(status=status, input="private"),
                                    time=dict(ran=t+10*k, completed=t+10*k+20)))
                tools.append(dict(name=name, id=ident, status=status, elapsed_seconds=0.02))
            messages.append(dict(type="assistant", id=f"private-msg{j}", sessionID=sid, tokens=usage(1),
                                 time=dict(created=t, completed=t+90), content=content,
                                 finish="tool-calls" if names else "stop"))
            hooks.append(dict(hook_sequence=j+1, schema="cami-wire-counts/1", encoding="o200k_base",
                              hook_before_delivery=True, content_exported=False, model_and_effort_match=True,
                              tool_inventory_matches_expected=True, tool_schema_sha256="b"*64,
                              tool_inventory_expected_sha256="b"*64, tool_names=["private"],
                              categories={k: dict(tokens_proxy=2) for k in costs.CATEGORIES},
                              **dict.fromkeys(costs.PROXIES, 1)))
        files[folder + "evidence/messages.json"] = messages
        files[folder + costs.COUNTS] = b"\n".join(map(encode, hooks))
        metrics = dict(usage_complete=True, assistant_requests=5, session_tokens=usage(5), observed_tokens=75,
                       known_observed_tokens=75, operational=True, failed_commands=0, failed_tool_calls=1)
        files[folder + "result.json"] = dict(**attempt, **metrics, tools=tools, phases=dict(agent_interval_seconds=1))
        rows.append(dict(**attempt, **metrics, started=True, complete=True, quality=i != 1, grade_valid=True,
                         client_seconds=1, hook_invocations=5, wire_valid=True, tool_union_seconds=0.09,
                         tool_calls={"shell": 1, "private-tool": 1, "execute": 1, "patch": 2},
                         by_tool_union_seconds={"shell": 0.02, "private-tool": 0.02, "execute": 0.02, "patch": 0.04},
                         **dict.fromkeys(costs.PROXIES, 5)))
    phases = {k: dict(started=True, verified=True, stopped=False, issues=[], seconds=1,
                      sha256=str(i)*64, expected_sha256=str(i)*64)
              for i, k in enumerate(("freeze", "preflight", "launch"))}
    shared = dict(protocol_sha256="c"*64, controller_sha256="d"*64)
    phase = dict(**shared, phase="launch", passed=True, seconds=1,
                 prior_phase_sha256=dict(freeze="0"*64, preflight="1"*64))
    report = dict(**shared, expected_controller_sha256="d"*64, phases=phases, issues=[], rows=rows,
                  complete=True, partial=False, all_external_checks_passed=False)
    return report, phase, files


def seal(report, phase, files):
    raw = {k: v if isinstance(v, bytes) else encode(v) for k, v in files.items()}
    launch = encode(dict(phase, evidence={k: pin(v) for k, v in raw.items()}))
    report["phases"]["launch"].update(sha256=pin(launch), expected_sha256=pin(launch))
    data = {"launch/" + k: v for k, v in raw.items()}
    data.update({"report.json": encode(report), "launch/phase.json": launch})
    return data, pin(data["report.json"]), pin(launch)


def analyze(data, report_pin, launch_pin):
    return costs.analyze(data.__getitem__, report_pin, launch_pin)


class TestCosts(unittest.TestCase):
    def test_rounds(self):
        data = analyze(*seal(*fixture()))
        self.assertNotIn("private", json.dumps(data))
        self.assertEqual([s["state"] for s in data["slots"]], ["passed", "failed", "passed", "passed"])
        first = data["slots"][0]
        self.assertEqual(first["hook_estimates_by_send"][0]["function_outputs"], 2)
        analysis = first["analysis"]
        self.assertEqual(list(analysis["segments"]), ["before_first_patch", "first_patch", "after_first_patch",
                                                     "later_patch", "final_response"])
        self.assertEqual(analysis["first_observed_patch_round"], 2)
        self.assertEqual(analysis["later_patch_calls"], 1)
        self.assertEqual(analysis["totals"]["normalized_tokens"], dict(zip(costs.USAGE, [5, 10, 15, 20, 25])))
        one = analysis["rounds"][0]
        self.assertTrue(one["tools_overlap"] and one["shell_or_execute_ambiguous"])
        self.assertEqual(one["tool_union_seconds"], 0.03)
        self.assertEqual(one["assistant_wall_union_seconds"], 0.09)
        self.assertEqual(one["tool_calls"], {"shell": 1, "other": 1})
        self.assertEqual(analysis["rounds"][1]["tool_errors"], 1)

    def test_stop(self):
        report, phase, files = fixture()
        phase["passed"] = False
        report.update(complete=False, partial=True, all_external_checks_passed=None)
        report["phases"]["launch"].update(verified=False, stopped=True, issues=["outcome"])
        files["STOPPED.json"] = {}
        for i, row in enumerate(report["rows"][1:]):
            prefix = row["id"] + "/"
            for key in list(files):
                if key.startswith(prefix) and (i != 0 or not key.endswith("/start.json")):
                    del files[key]
            row.clear()
            row.update(dict(id=prefix[:-1], task_id=prefix[3:].rsplit("-", 1)[0], arm=costs.ARMS[i+1],
                            repetition=1, started=i == 0, complete=False, quality=None, hook_invocations=0))
        data = analyze(*seal(report, phase, files))
        self.assertEqual([s["state"] for s in data["slots"]], ["passed", "incomplete", "skipped", "skipped"])
        self.assertIsNone(data["slots"][2]["analysis"])

    def test_missing_times_and_no_patch(self):
        message = dict(time=dict(created=1), tokens=usage(1))
        tool = dict(name="execute", time=dict(ran=2))
        rounds = [(message, [tool])]
        totals = costs.group(rounds)
        self.assertIsNone(totals["tool_union_seconds"])
        self.assertIsNone(totals["assistant_wall_union_seconds"])
        self.assertIsNone(totals["tools_overlap"])
        self.assertTrue(totals["shell_or_execute_ambiguous"])
        result = costs.segment_rounds(rounds, totals)
        self.assertIsNone(result["first_observed_patch_round"])
        self.assertIn("no_observed_patch", result["segments"])

    def test_ambiguous_hooks_and_partial_usage(self):
        report, _, files = fixture()
        row = report["rows"][0]
        prefix = row["id"] + "/"
        raw = files[prefix + costs.COUNTS].decode()
        self.assertIsNone(costs.hook_estimates(raw, row, 4))
        result = files[prefix + "result.json"]
        result.update(usage_complete=False, observed_tokens=None)
        messages = files[prefix + "evidence/messages.json"]
        del messages[1]["tokens"]["cache"]
        info = costs.timeline(messages, files[prefix + "evidence/session.json"], result, row)
        self.assertIsNone(info["totals"]["normalized_tokens"])
        self.assertIsNone(info["rounds"][0]["normalized_tokens"])
        self.assertEqual(info["rounds"][1]["normalized_tokens"]["input"], 1)

    def test_pins_and_substitution(self):
        data, a, b = seal(*fixture())
        for pins in ((b, b), (a, a)):
            with self.assertRaises(ValueError):
                analyze(data, *pins)
        for k in data:
            with self.assertRaises(ValueError):
                analyze({**data, k: data[k] + b" "}, a, b)

    def test_inconsistent_sealed_receipts(self):
        for case in ("order", "filename", "boolean", "counter", "usage", "session", "attempt", "duplicate", "hook"):
            report, phase, files = fixture()
            row = report["rows"][0]
            key = row["id"] + "/"
            msgs = files[key + "evidence/messages.json"]
            if case == "order":
                report["rows"].reverse()
            if case == "filename":
                files["../unknown"] = {}
            if case == "boolean":
                msgs[1]["tokens"]["input"] = True
            if case == "counter":
                row["tool_calls"]["shell"] = 2
            if case == "usage":
                msgs[1]["tokens"]["cache"].update(read=5, write=4)
            if case == "session":
                msgs[1]["sessionID"] = "wrong"
            if case == "attempt":
                files[key + "result.json"]["id"] = "wrong"
            if case == "duplicate":
                files[key + "evidence/messages.json"] = b'[{"id":"a","id":"b"}]'
            if case == "hook":
                files[key + costs.COUNTS] = files[key + costs.COUNTS].replace(b'"hook_sequence": 1', b'"hook_sequence": 2')
            with self.subTest(case=case), self.assertRaises(ValueError):
                analyze(*seal(report, phase, files))


if __name__ == "__main__":
    unittest.main()
