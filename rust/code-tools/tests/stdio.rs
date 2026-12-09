//! Exercise the shipped process and wire framing, not just dispatch helpers.
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    fs,
    io::Write,
    process::{Command, Stdio},
};
#[test]
fn stdio_mcp_recovers_from_oversize_and_reads_edits_real_dirty_files() {
    let d = tempfile::tempdir().unwrap();
    fs::write(d.path().join("a.txt"), "dirty source\n").unwrap();
    let mut child = Command::new(env!("CARGO_BIN_EXE_cami-code-tools"))
        .arg("--root")
        .arg(d.path())
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let expected_hash = format!("{:x}", Sha256::digest(b"dirty source\n"));
    let mut wire = Vec::new();
    for value in [
        json!({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"wire-test","version":"1"}}}),
        json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
        json!({"jsonrpc":"2.0","id":2,"method":"tools/list"}),
        json!({"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"code_read","arguments":{"files":[{"path":d.path().join("a.txt")} ]}}}),
        json!({"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"code_find","arguments":{"queries":["source"],"paths":[d.path()]}}}),
        json!({"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"code_apply","arguments":{"files":[{"path":"a.txt","expected_sha256":expected_hash,"replacements":[{"old":"dirty","new":"fresh"}]}]}}}),
    ] {
        wire.extend(value.to_string().as_bytes());
        wire.push(b'\n');
    }
    wire.extend(vec![b'x'; 1024 * 1024 + 1]);
    wire.push(b'\n');
    wire.extend(
        json!({"jsonrpc":"2.0","id":6,"method":"ping"})
            .to_string()
            .as_bytes(),
    );
    wire.push(b'\n');
    child.stdin.take().unwrap().write_all(&wire).unwrap();
    let result = child.wait_with_output().unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let rows: Vec<Value> = String::from_utf8(result.stdout)
        .unwrap()
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect();
    assert_eq!(rows.len(), 7);
    assert_eq!(rows[0]["result"]["protocolVersion"], "2025-06-18");
    assert_eq!(rows[1]["result"]["tools"].as_array().unwrap().len(), 3);
    assert!(rows[2]["result"]["content"][0]["text"]
        .as_str()
        .unwrap()
        .contains("dirty source"));
    assert_eq!(rows[3]["result"]["isError"], false);
    assert_eq!(rows[4]["result"]["isError"], false);
    let receipt = rows[4]["result"]["content"][0]["text"].as_str().unwrap();
    assert!(receipt.contains("current_byte_ranges"));
    assert!(!receipt.contains("dirty source"));
    assert!(!receipt.contains("fresh source"));
    assert_eq!(
        fs::read_to_string(d.path().join("a.txt")).unwrap(),
        "fresh source\n"
    );
    assert_eq!(rows[5]["error"]["code"], -32700);
    assert_eq!(rows[6]["id"], 6);
}
