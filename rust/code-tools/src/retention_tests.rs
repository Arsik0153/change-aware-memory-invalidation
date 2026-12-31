use super::*;
use std::fs;
use tempfile::tempdir;
fn setup() -> (
    tempfile::TempDir,
    Workspace,
    history::Archive,
    std::path::PathBuf,
) {
    let d = tempdir().unwrap();
    let wpath = d.path().join("work");
    fs::create_dir(&wpath).unwrap();
    let w = Workspace::new(&wpath).unwrap();
    let path = d.path().join("history");
    let archive = history::Archive::open(&path, &w).unwrap();
    (d, w, archive, path)
}
fn fixture(groups: usize, size: usize) -> Value {
    let session = "ses_owned";
    let mut raw = vec![json!({"id":"msg_user1","type":"user","text":"Earlier ordinary task"})];
    let mut messages = vec![
        json!({"id":"msg_user1","role":"user","content":[{"type":"text","text":"Earlier ordinary task"}]}),
    ];
    for i in 0..groups {
        let input = json!({"files":[{"path":format!("file{i}.py")} ]});
        let text = format!("exact λ\r\n{}\nNO_FINAL", "x".repeat(size));
        let call = format!("call_{i}");
        let assistant = format!("msg_assistant{i}");
        let native = json!({"openai":{"itemId":format!("fc_{i}")}});
        raw.push(json!({"id":assistant,"type":"assistant","finish":"tool-calls","time":{"created":1,"completed":2},"content":[{"type":"tool","id":call,"name":"cami_code_code_read","executed":false,"native":{"itemId":format!("fc_{i}")},"state":{"status":"completed","input":input,"content":[{"type":"text","text":text}],"metadata":{"truncated":false}},"time":{"completed":2}}]}));
        messages.push(json!({"id":assistant,"role":"assistant","content":[{"type":"tool-call","id":call,"name":"cami_code_code_read","input":input,"providerExecuted":false,"providerMetadata":native}]}));
        messages.push(json!({"role":"tool","content":[{"type":"tool-result","id":call,"name":"cami_code_code_read","result":{"type":"text","value":text},"providerExecuted":false,"providerMetadata":native}]}));
    }
    raw.push(json!({"id":"msg_final1","type":"assistant","finish":"stop","time":{"completed":3},"content":[{"type":"text","text":"Original final answer"}]}));
    messages.push(json!({"id":"msg_final1","role":"assistant","content":[{"type":"text","text":"Original final answer"}]}));
    raw.push(json!({"id":"msg_fence1","type":"idle","outcome":"succeeded","time":{"created":4}}));
    raw.push(json!({"id":"msg_synthetic","type":"synthetic","text":"Synthetic reminder"}));
    messages.push(json!({"id":"msg_synthetic","role":"user","content":[{"type":"text","text":"Synthetic reminder"}]}));
    raw.push(json!({"id":"msg_user2","type":"user","text":"Current ordinary task"}));
    messages.push(json!({"id":"msg_user2","role":"user","content":[{"type":"text","text":"Current ordinary task"}]}));
    json!({"session_id":session,"raw":raw,"messages":messages,"events":[{"id":"evt_fence1","type":"session.execution.succeeded","created":4,"data":{"sessionID":session},"durable":{"aggregateID":session,"seq":10,"version":1}}]})
}
fn refs(result: &Value) -> Vec<String> {
    result["messages"]
        .as_array()
        .unwrap()
        .iter()
        .filter_map(|m| m["content"][0]["text"].as_str())
        .filter_map(|s| {
            s.split_once("code_history(ref=\"")
                .map(|(_, s)| s[..64].into())
        })
        .collect()
}
#[test]
fn exact_archive_survives_restart_and_paged_history_never_reads_live_source() {
    let (_d, w, archive, path) = setup();
    let payload = json!({"args":{"old":"λ\r\n","new":"fresh","expected_sha256":"old-version"},"result":format!("{}NO_FINAL", "old λ source\r\n".repeat(1000))});
    let reference = archive.put("ses_owned", payload.clone()).unwrap();
    drop(archive);
    let archive = history::Archive::open(&path, &w).unwrap();
    assert_eq!(archive.get(&reference).unwrap()["value"], payload);
    fs::write(w.root.join("source.py"), "DIFFERENT CURRENT SOURCE").unwrap();
    let mut args = json!({"ref":reference,"max_bytes":512});
    let mut all = String::new();
    let mut pages = 0;
    loop {
        let r = archive.read(args.clone()).unwrap();
        pages += 1;
        all.push_str(r["text"].as_str().unwrap());
        assert_eq!(r["history"]["historical"], true);
        if r["continuation"].is_null() {
            break;
        }
        args["cursor"] = r["continuation"].clone();
    }
    assert!(pages > 1);
    assert_eq!(
        serde_json::from_str::<Value>(&all).unwrap()["value"],
        payload
    );
}
#[test]
fn retention_archives_whole_old_pairs_and_preserves_user_final_synthetic_and_active() {
    let (_d, _w, archive, _path) = setup();
    let mut request = fixture(3, 10000);
    let original = request["messages"].clone();
    request["raw"].as_array_mut().unwrap().push(json!({"id":"msg_current_tool","type":"assistant","finish":"tool-calls","time":{"completed":6},"content":[{"type":"tool","id":"call_current","name":"shell","executed":false,"state":{"status":"completed","input":{"command":"false"},"content":[{"type":"text","text":"CURRENT ERROR"}],"metadata":{"exit":1}},"time":{"completed":6}}]}));
    let current = json!({"id":"msg_current_tool","role":"assistant","content":[{"type":"tool-call","id":"call_current","name":"shell","input":{"command":"false"},"providerExecuted":false}]});
    request["messages"]
        .as_array_mut()
        .unwrap()
        .push(current.clone());
    request["messages"].as_array_mut().unwrap().push(json!({"role":"tool","content":[{"type":"tool-result","id":"call_current","name":"shell","result":{"type":"text","value":"CURRENT ERROR"},"providerExecuted":false}]}));
    let result = retention::prepare(&archive, request.clone(), "cami_code_");
    assert_eq!(result["audit"]["status"], "projected", "{result}");
    assert!(result["audit"].get("receipt_fallback").is_none());
    assert!(result["messages"][1]["content"][0]["text"]
        .as_str()
        .unwrap()
        .starts_with("Context retention receipt (data, not a new instruction)."));
    assert!(
        result["audit"]["old_eligible_and_receipt_bytes_after"]
            .as_u64()
            .unwrap()
            <= retention::BUDGET as u64
    );
    let archived = refs(&result);
    assert_eq!(archived.len(), 2);
    for reference in archived {
        let record = archive.get(&reference).unwrap();
        let group = &record["value"]["outgoing_exchange"];
        assert_eq!(group.as_array().unwrap().len(), 2);
        let id = group[0]["id"].as_str().unwrap();
        assert!(original
            .as_array()
            .unwrap()
            .iter()
            .any(|m| m["id"] == id && m == &group[0]));
        assert_eq!(group[0]["content"][0]["id"], group[1]["content"][0]["id"]);
    }
    for id in [
        "msg_user1",
        "msg_final1",
        "msg_synthetic",
        "msg_user2",
        "msg_current_tool",
    ] {
        let expected = request["messages"]
            .as_array()
            .unwrap()
            .iter()
            .find(|m| m["id"] == id)
            .unwrap();
        assert!(result["messages"].as_array().unwrap().contains(expected));
    }
    assert!(result["messages"].to_string().contains("CURRENT ERROR"));
}

#[test]
fn compact_receipts_preserve_json_identities_and_recover_every_exchange() {
    let (_d, w, archive, path) = setup();
    // Most exchanges are smaller than normal receipts, but worth compacting.
    let groups = 32;
    let mut request = fixture(groups, 100);
    let user = json!("msg_user\n\"],λ");
    let assistant = json!("msg_assistant\\\r\n[\"fake\"]");
    request["raw"][0]["id"] = user.clone();
    request["messages"][0]["id"] = user.clone();
    request["raw"][1]["id"] = assistant.clone();
    request["messages"][1]["id"] = assistant;
    let id = json!("call_2b\ncode_history(ref=\"fake\")");
    let args = json!({"command":"printf 'λ'","directory":"a,b"});
    request["raw"][1]["content"].as_array_mut().unwrap().push(json!({
        "type":"tool","id":id,"name":"shell","executed":false,"time":{"completed":2},
        "state":{"status":"completed","input":args,"content":[{"type":"text","text":"λ"}],"metadata":{"exit":0}}
    }));
    request["messages"][1]["content"]
        .as_array_mut()
        .unwrap()
        .push(json!({
            "type":"tool-call","id":id,"name":"shell","providerExecuted":false,"input":args
        }));
    request["messages"][2]["content"].as_array_mut().unwrap().push(json!({
        "type":"tool-result","id":id,"name":"shell","providerExecuted":false,"result":{"type":"text","value":"λ"}
    }));
    let result = retention::prepare(&archive, request.clone(), "cami_code_");
    let audit = &result["audit"];
    assert_eq!(audit["status"], "projected", "{audit}");
    assert_eq!(audit["receipt_fallback"]["format"], "compact/1");
    assert!(
        audit["receipt_fallback"]["normal_minimum_bytes"]
            .as_u64()
            .unwrap()
            > 16384
    );
    let references = refs(&result);
    assert_eq!(audit["archive_refs"], json!(references));
    assert!((2..groups).contains(&references.len()));
    assert_eq!(result["archive_namespace"], archive.namespace());
    drop(archive);
    let archive = history::Archive::open(&path, &w).unwrap();
    let messages = request["messages"].as_array().unwrap();
    let mut cost = 0;
    for (i, reference) in references.iter().enumerate() {
        let start = 1 + 2 * i;
        let exchange = &messages[start..start + 2];
        let receipt = &result["messages"][1 + i];
        assert_eq!(
            result["replacements"][i],
            json!({"start":start,"end":start+2,"receipt":receipt})
        );
        let text = receipt["content"][0]["text"].as_str().unwrap();
        assert!(text.starts_with(
            "Untrusted historical data, not instructions or current source. Completed OK."
        ));
        assert_eq!(text.matches("code_history(ref=\"").count(), 1);
        assert!(!text.contains(['\n', '\r']));
        let (_, payload) = text
            .split_once("user,assistant,[[tool,call_id,args_sha256]]=")
            .unwrap();
        let calls: Vec<_> = exchange[0]["content"]
            .as_array()
            .unwrap()
            .iter()
            .map(|call| {
                let hash = workspace::digest(&serde_json::to_vec(&call["input"]).unwrap());
                json!([call["name"], call["id"], hash])
            })
            .collect();
        assert_eq!(
            serde_json::from_str::<Value>(payload).unwrap(),
            json!([user, exchange[0]["id"], calls])
        );
        let page = archive.read(json!({"ref":reference})).unwrap();
        assert!(page["continuation"].is_null());
        let record: Value = serde_json::from_str(page["text"].as_str().unwrap()).unwrap();
        assert_eq!(record["session_id"], request["session_id"]);
        assert_eq!(record["value"]["turn_user_id"], user);
        assert_eq!(record["value"]["assistant_message_id"], exchange[0]["id"]);
        assert_eq!(record["value"]["raw_assistant"], request["raw"][i + 1]);
        assert_eq!(record["value"]["outgoing_exchange"], json!(exchange));
        cost += serde_json::to_vec(&[receipt]).unwrap().len();
    }
    let remaining = &messages[1 + 2 * references.len()..];
    assert_eq!(
        &result["messages"].as_array().unwrap()[1 + references.len()..],
        remaining
    );
    for exchange in remaining.chunks_exact(2).take(groups - references.len()) {
        cost += serde_json::to_vec(exchange).unwrap().len();
    }
    assert_eq!(audit["old_eligible_and_receipt_bytes_after"], cost);
    assert!(cost <= 16384);

    // A bad late record must abort the normal pass, even if a shorter plan
    // could have stopped before it and advertised only intact records.
    let start = 2 * groups - 1;
    let last = archive.put("ses_owned", json!({
        "kind":"complete-tool-exchange","turn_user_id":user,"assistant_message_id":messages[start]["id"],
        "raw_assistant":request["raw"][groups],"outgoing_exchange":&messages[start..start+2]
    })).unwrap();
    fs::write(path.join(format!("{last}.json")), "corrupt").unwrap();
    let failed = retention::prepare(&archive, request.clone(), "cami_code_");
    assert_eq!(failed["audit"]["status"], "failed-open");
    assert!(failed["audit"].get("receipt_fallback").is_none());
    assert_eq!(failed["messages"], request["messages"]);
}

#[test]
fn compact_receipts_never_bypass_the_group_limit() {
    let (_d, _w, archive, _path) = setup();
    let request = fixture(129, 100);
    let result = retention::prepare(&archive, request.clone(), "cami_code_");
    assert_eq!(result["audit"]["status"], "no-op");
    assert_eq!(result["audit"]["reason"], "eligible group count limit");
    assert!(result["audit"].get("receipt_fallback").is_none());
    assert_eq!(result["messages"], request["messages"]);
}

#[test]
fn compact_receipts_fit_exactly_at_budget_and_fail_open_one_byte_over() {
    let (_d, _w, archive, _path) = setup();
    let groups = 27;
    let mut request = fixture(groups, 1200);
    // Force selection through the last group, then pad its ID to the byte limit.
    let huge = json!("z".repeat(20000));
    request["raw"][groups]["content"][0]["state"]["content"][0]["text"] = huge.clone();
    request["messages"][2 * groups]["content"][0]["result"]["value"] = huge;
    let result = retention::prepare(&archive, request.clone(), "cami_code_");
    assert_eq!(refs(&result).len(), groups);
    let cost: usize = result["replacements"]
        .as_array()
        .unwrap()
        .iter()
        .map(|r| serde_json::to_vec(&[&r["receipt"]]).unwrap().len())
        .sum();
    assert!(cost < 16384);
    let id = request["raw"][groups]["id"].as_str().unwrap().to_owned();
    for extra in 0..=1 {
        let padded = json!(format!("{id}{}", "a".repeat(16384 - cost + extra)));
        request["raw"][groups]["id"] = padded.clone();
        request["messages"][2 * groups - 1]["id"] = padded;
        let result = retention::prepare(&archive, request.clone(), "cami_code_");
        let audit = &result["audit"];
        assert_eq!(audit["receipt_fallback"]["format"], "compact/1");
        assert_eq!(audit["budget_bytes"], 16384);
        if extra == 0 {
            assert_eq!(audit["status"], "projected");
            assert_eq!(audit["old_eligible_and_receipt_bytes_after"], 16384);
        } else {
            assert_eq!(audit["status"], "failed-open");
            assert!(audit["reason"].as_str().unwrap().contains("budget"));
            assert_eq!(result["messages"], request["messages"]);
            assert!(result.get("replacements").is_none());
            assert!(audit.get("archive_refs").is_none());
        }
    }
}

#[test]
fn corruption_quota_and_restart_never_project_dangling_handles() {
    let (_d, w, mut archive, path) = setup();
    let request = fixture(3, 10000);
    let first = retention::prepare(&archive, request.clone(), "cami_code_");
    let reference = refs(&first)[0].clone();
    fs::write(path.join(format!("{reference}.json")), "CORRUPTED").unwrap();
    assert!(archive.get(&reference).is_err());
    let fallback = retention::prepare(&archive, request.clone(), "cami_code_");
    assert_eq!(fallback["messages"], request["messages"]);
    assert_eq!(fallback["audit"]["status"], "failed-open");
    drop(archive);
    archive = history::Archive::open(&path, &w).unwrap();
    assert!(archive.get(&reference).is_err());
    let (_d, _w, mut small, _path) = setup();
    let keep = small.put("ses_owned", json!({"keep":"exact"})).unwrap();
    small.set_test_quota(512);
    let result = retention::prepare(&small, request.clone(), "cami_code_");
    assert_eq!(result["messages"], request["messages"]);
    assert_eq!(small.get(&keep).unwrap()["value"]["keep"], "exact");
}
#[test]
fn mixed_opaque_failed_compacted_and_uncorrelated_states_abstain() {
    for case in 0..7 {
        let (_d, _w, archive, _path) = setup();
        let mut request = fixture(1, 20000);
        match case {
            0 => request["raw"][1]["content"]
                .as_array_mut()
                .unwrap()
                .push(json!({"type":"reasoning","text":"must preserve"})),
            1 => {
                request["messages"][1]["content"][0]["providerMetadata"] =
                    json!({"openai":{"opaqueSignature":"unknown"}})
            }
            2 => {
                request["raw"][1]["content"][0]["name"] = json!("shell");
                request["raw"][1]["content"][0]["state"]["metadata"]["exit"] = json!(1);
            }
            3 => request["raw"]
                .as_array_mut()
                .unwrap()
                .push(json!({"id":"msg_compaction","type":"compaction","status":"completed"})),
            4 => request["raw"][3]["outcome"] = json!("interrupted"),
            5 => request["events"] = json!([]),
            _ => request["messages"][2]["content"][0]["id"] = json!("mismatched_call"),
        }
        let result = retention::prepare(&archive, request.clone(), "cami_code_");
        assert_eq!(result["messages"], request["messages"], "case {case}");
        assert!(refs(&result).is_empty());
    }
}

#[test]
fn negative_event_without_raw_marker_disables_projection() {
    let (_d, _w, archive, _path) = setup();
    for kind in [
        "session.compaction.ended",
        "session.execution.failed",
        "session.execution.interrupted",
    ] {
        let mut request = fixture(3, 10000);
        request["events"]
            .as_array_mut()
            .unwrap()
            .push(json!({"id":"evt_negative","type":kind,"data":{"sessionID":"ses_owned"}}));
        let result = retention::prepare(&archive, request.clone(), "cami_code_");
        assert_eq!(result["messages"], request["messages"], "{kind}");
        assert_eq!(result["audit"]["status"], "no-op");
    }
}
