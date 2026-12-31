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

fn fill(path: &std::path::Path, count: usize) {
    for index in 0..count {
        fs::write(path.join(format!("{index:064x}.json")), "{}").unwrap();
    }
}

#[test]
fn archive_object_quota_matches_path_extensions_at_the_last_slot() {
    use std::{ffi::OsStr, os::unix::ffi::OsStrExt, path::Path};
    let (_d, _w, archive, path) = setup();
    fill(&path, 4095);
    for bytes in [
        &b".json"[..],
        b"..json",
        b".hidden.json",
        b"x.json.json",
        b"x.JSON",
        b"x.json.",
        b"unrelated",
        b"audit.jsonl",
        b"\xff.json",
        b".json\xff",
    ] {
        let name = OsStr::from_bytes(bytes);
        let last = path.join(name);
        fs::write(&last, "x").unwrap();
        let put = archive.put("ses_owned", json!(1));
        if Path::new(name).extension() == Some(OsStr::new("json")) {
            assert_eq!(
                put.unwrap_err(),
                "history quota reached; no records evicted",
                "{name:?}"
            );
        } else {
            let reference = put.unwrap();
            fs::remove_file(path.join(format!("{reference}.json"))).unwrap();
        }
        fs::remove_file(last).unwrap();
    }
}

#[test]
fn archive_byte_quota_includes_unlocked_audit_growth_and_unrelated_files() {
    let (_d, _w, mut archive, path) = setup();
    let first = archive.put("ses_owned", json!(1)).unwrap();
    let size = path.join(format!("{first}.json")).metadata().unwrap().len();
    let log = path.join("audit.jsonl");
    fs::write(&log, "x").unwrap();
    fs::write(path.join("unrelated"), "other").unwrap();
    archive.set_test_quota(32 + 2 * size + 6);
    fs::OpenOptions::new()
        .append(true)
        .open(&log)
        .unwrap()
        .write_all(b"x")
        .unwrap();
    assert_eq!(
        archive.put("ses_owned", json!(2)).unwrap_err(),
        "history quota reached; no records evicted"
    );
    fs::write(&log, "x").unwrap();
    archive.put("ses_owned", json!(2)).unwrap();
    assert_eq!(archive.get(&first).unwrap()["value"], 1);
}

#[test]
fn large_archive_concurrent_prepares_respect_last_slots_and_restart() {
    let (_d, w, archive, path) = setup();
    // Forty distinct records compete for the last 39 slots in either lock order.
    fill(&path, 4096 - 39);
    let other = history::Archive::open(&path, &w).unwrap();
    let req = fixture(20, 8000);
    let mut second = req.clone();
    second["session_id"] = json!("ses_other");
    second["events"][0]["data"]["sessionID"] = json!("ses_other");
    second["events"][0]["durable"]["aggregateID"] = json!("ses_other");
    let start = std::sync::Barrier::new(2);
    let run = |a: &history::Archive, request: &Value| {
        start.wait();
        retention::prepare(a, request.clone(), "cami_code_")
    };
    let results = std::thread::scope(|scope| {
        let left = scope.spawn(|| run(&archive, &req));
        let right = run(&other, &second);
        [left.join().unwrap(), right]
    });
    drop(archive);
    drop(other);
    let reopened = history::Archive::open(&path, &w).unwrap();
    assert_eq!(fs::read_dir(&path).unwrap().count(), 4097);
    let mut projected = 0;
    for (request, result) in [&req, &second].into_iter().zip(&results) {
        if result["audit"]["status"] == "projected" {
            projected += 1;
            let ids = refs(result);
            assert_eq!(ids.len(), 20);
            for (i, id) in ids.into_iter().enumerate() {
                let value = reopened.get(&id).unwrap();
                assert_eq!(value["session_id"], request["session_id"]);
                assert_eq!(value["value"]["raw_assistant"], request["raw"][i + 1]);
            }
        } else {
            assert_eq!(result["audit"]["status"], "failed-open");
            assert_eq!(
                result["audit"]["reason"],
                "history quota reached; no records evicted"
            );
            assert_eq!(result["messages"], request["messages"]);
        }
        assert_eq!(
            &retention::prepare(&reopened, request.clone(), "cami_code_"),
            result
        );
    }
    assert_eq!(projected, 1);
}

#[test]
fn unprofitable_groups_still_consume_slots_without_projecting() {
    let (_d, _w, archive, path) = setup();
    let request = fixture(40, 0);
    let result = retention::prepare(&archive, request.clone(), "cami_code_");
    assert_eq!(result["audit"]["status"], "failed-open");
    assert_eq!(
        result["audit"]["reason"],
        "budget cannot be reached without protected or unprofitable content"
    );
    assert_eq!(result["messages"], request["messages"]);
    assert_eq!(fs::read_dir(&path).unwrap().count(), 1 + 40);
}
