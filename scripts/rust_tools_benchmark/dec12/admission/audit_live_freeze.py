"""Independent read-only live freeze/preflight audit. No imports from the measured runner."""
import argparse
import copy
import hashlib
import json
from pathlib import Path

from audit import inventory

ROOT = Path(__file__).resolve().parents[4]
ADMISSION = ROOT / "reports/rust-tools-2x-dec12/admission"


def load(path):
    return json.loads(Path(path).read_text())


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", type=Path, required=True)
    parser.add_argument("--preflight", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    p = load(args.protocol)
    assert load(args.protocol.with_name("seal.json"))["sha256"] == sha(args.protocol)
    selection = load(ADMISSION / "selection.json")
    catalog = load(ADMISSION / "task-catalog.json")
    assert p["task_catalog"]["sha256"] == selection["catalog_sha256"] == sha(ADMISSION / "task-catalog.json")
    assert [t["id"] for t in p["tasks"]] == selection["selected_ids"]
    assert p["rust_profile"] == "fast" and p["candidate_profile"] == "replacement"
    assert p["model"] == {"providerID": "openai", "id": "gpt-6.1-sol", "variant": "high"}
    assert p["repetitions"] == 1 and len(p["attempts"]) == 4
    assert p["timeout_seconds"] == 300 and p["observed_token_budget"] == 150000
    assert not p["paid_execution_authorized"]
    assert [a["arm"] for a in p["attempts"]] == ["native", "rust", "rust", "native"]
    assert [a["task_id"] for a in p["attempts"]] == [selection["selected_ids"][i // 2] for i in range(4)]
    for field in ("runtime_pins", "dec12_source_pins", "source_pins"):
        for name, expected in p[field].items():
            path = Path(name) if Path(name).is_absolute() else ROOT / name
            assert sha(path) == expected, str(path)
    assert sha(p["rust_binary"]) == p["rust_sha256"] == "5c568ce1fe6fda06662e49c0cf7d97b9ad1446fede086c795c4a2db2f92a2e20"
    assert sha(p["opencode_binary"]) == p["opencode_sha256"]
    for actual, original in zip(p["tasks"], catalog["tasks"]):
        for key in set(actual) | set(original):
            if key not in ("fixture", "timeout_seconds", "observed_token_budget"):
                assert actual.get(key) == original.get(key), (actual["id"], key)
        assert inventory(actual["fixture"]) == original["fixture_inventory"]
        for path, expected in actual["asset_hashes"].items():
            assert sha(path) == expected, path
    configs = copy.deepcopy(p["configurations"])
    native, rust = configs["native"], configs["rust"]
    assert native["compaction"] == rust["compaction"] == {"auto": True}
    assert native["agents"]["research"]["steps"] == rust["agents"]["research"]["steps"] == 64
    command = rust.pop("mcp")["servers"]["code_tools"]["command"]
    assert command == ["/opt/code-tools", "--root", "/workspace", "--profile", "fast"]
    excluded = {"-opencode.tool.read", "-opencode.tool.grep", "-opencode.tool.glob"}
    assert excluded <= set(rust["plugins"])
    rust["plugins"] = [x for x in rust["plugins"] if x not in excluded]
    assert native == rust, "Unannounced non-acquisition configuration difference"
    proof_results = []
    for image in {t["runtime_image"] for t in p["tasks"]}:
        record = p["inventory_readiness_by_image"][image]
        path = Path(record["path"])
        assert sha(path) == record["sha256"]
        spec, proof = load(path.with_name("specification.json")), load(path)
        assert spec["image"] == image and spec["configurations"] == p["configurations"]
        assert spec["rust_sha256"] == p["rust_sha256"] and spec["opencode_sha256"] == p["opencode_sha256"]
        assert proof["real_model_calls"] == 0 and not proof["efficacy_claim_allowed"]
        assert len(proof["rows"]) == 8
        assert set(proof["capture_control"]) == {"native", "rust"}
        adapter = Path(p["runtime"]["capture_adapter"])
        adapter_hashes = {str(f.relative_to(adapter)): sha(f) for f in adapter.rglob("*") if f.is_file()}
        assert spec["task_env_pins"] == adapter_hashes
        for arm in ("native", "rust"):
            summary = proof["capture_control"][arm]
            records = [json.loads(line) for line in (path.parent / f"{arm}-capture-counts.jsonl").read_text().splitlines()]
            raw = []
            rows = [r for r in proof["rows"] if r["arm"] == arm]
            assert {r["scenario"] for r in rows} == {"parallel-read", "repeat-read", "mixed-missing", "all-missing"}
            for row in rows:
                assert row["control_contract_passed"] and row["tool_comparison_admitted"]
                assert row["source_retrieval_success"] is (row["scenario"] != "all-missing")
                raw.extend(load(path.parent / f'{arm}-{row["scenario"]}/raw-wire.json'))
            assert len(raw) == len(records) == summary["hook_invocations"] == summary["stub_received_requests"] == 10
            assert summary["digest_sequence_matches_actual_delivery"] and summary["all_aggregate_only"]
            assert [r["raw_body_sha256"] for r in records] == [hashlib.sha256(body.encode()).hexdigest() for body in raw]
            expectation = p["inventory_expectations"][image][arm]
            assert all(not r.get("capture_failed") and r["content_exported"] is False
                       and r["tool_schema_sha256"] == expectation["schema_sha256"]
                       and r["tool_names"] == expectation["tool_names"] for r in records)
        proof_results.append({"image": image, "analysis_sha256": sha(path), "actual_stub_hook_hashes_recomputed": True})
    assert load(args.preflight / "protocol-binding.json")["protocol_sha256"] == sha(args.protocol)
    assert not (args.preflight / "STOPPED.json").exists()
    preflights = []
    for attempt in p["attempts"]:
        folder = args.preflight / attempt["id"]
        result = load(folder / "result.json")
        assert result["id"] == attempt["id"]
        for key in ("operational", "no_model_verified", "container_cleanup_proven", "state_removed"):
            assert result[key] is True, (attempt["id"], key)
        assert not (folder / "private-state").exists()
        preflights.append({"id": attempt["id"], "result_sha256": sha(folder / "result.json"), "no_model_verified": True})
    result = {"schema": "cami-dec12-independent-live-freeze-audit/1", "status": "passed; explicit parent paid start still required",
              "audit_script_sha256": sha(Path(__file__)), "protocol": str(args.protocol.resolve()),
              "protocol_sha256": sha(args.protocol), "selected_catalog_sha256": selection["catalog_sha256"],
              "product_sha256": p["rust_sha256"], "all_source_runtime_task_hashes_verified": True,
              "configs_differ_only_in_declared_acquisition_catalog": True,
              "actual_image_proofs": proof_results, "preflight": preflights,
              "reviewer_model_calls": 0, "reviewer_docker_runs": 0, "reviewer_builds": 0,
              "limits": ["Hook equality independently recomputed only against the synthetic local receiver; live delivery, retries and billing are not attested.",
                         "Aggregate-only live capture cannot be independently re-tokenized after execution; strict provider token attribution remains unknown.",
                         "Preflight cleanup is verified from owned receipts and removed private-state paths; reviewer did not invoke Docker inspect.",
                         "These four scheduled sessions are disclosed development, not new holdout or statistical confirmation of 2x."]}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"status": result["status"], "protocol_sha256": result["protocol_sha256"], "audit_sha256": sha(args.out)}, indent=2))


if __name__ == "__main__":
    main()
