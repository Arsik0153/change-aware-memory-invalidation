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

#[test]
fn stdio_python_definition_view_returns_body_and_defers_usage_matches() {
    use std::io::{BufRead, BufReader};
    let d = tempfile::tempdir().unwrap();
    let definition = "@trace\nasync def calculate(\n    value,\n):\n    return value + 1\n";
    fs::write(
        d.path().join("large.py"),
        format!(
            "{}{}\ndef test_calculate():\n    return calculate(1)\n",
            "# padding\n".repeat(1000),
            definition
        ),
    )
    .unwrap();
    fs::write(d.path().join("guide.rst"), "Example: calculate(1)\n").unwrap();
    let mut child = Command::new(env!("CARGO_BIN_EXE_cami-code-tools"))
        .arg("--root")
        .arg(d.path())
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let mut stdin = child.stdin.take().unwrap();
    let mut stdout = BufReader::new(child.stdout.take().unwrap());
    let mut request = |message: Value| -> Option<Value> {
        writeln!(stdin, "{message}").unwrap();
        stdin.flush().unwrap();
        if message.get("id").is_none() {
            return None;
        }
        let mut line = String::new();
        stdout.read_line(&mut line).unwrap();
        Some(serde_json::from_str(&line).unwrap())
    };
    request(
        json!({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"syntax-process","version":"1"}}}),
    );
    request(json!({"jsonrpc":"2.0","method":"notifications/initialized"}));
    let found=request(json!({"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"code_find","arguments":{"queries":["calculate"],"max_bytes":2048}}})).unwrap();
    assert_eq!(found["result"]["isError"], false);
    let text = found["result"]["content"][0]["text"].as_str().unwrap();
    assert!(text.contains(definition));
    assert!(text.contains("kind=async_function"));
    assert!(text.contains("definition_complete=true"));
    assert!(!text.contains("def test_calculate"));
    assert!(!text.contains("guide.rst"));
    let metadata: Value = serde_json::from_str(
        text.lines()
            .last()
            .unwrap()
            .strip_prefix("[cami ")
            .unwrap()
            .strip_suffix(']')
            .unwrap(),
    )
    .unwrap();
    assert_eq!(metadata["total"], 3);
    assert_eq!(metadata["deferred_results"], 2);
    assert!(!metadata["continuation"].is_null());
    let read=request(json!({"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"code_read","arguments":{"view":"definition","files":[{"path":"large.py","start_line":1002}],"max_bytes":2048}}})).unwrap();
    assert_eq!(read["result"]["isError"], false);
    assert!(
        read["result"]["content"][0]["text"]
            .as_str()
            .unwrap()
            .contains(definition),
        "{read}"
    );
    drop(request);
    drop(stdin);
    assert!(child.wait().unwrap().success());
}

#[test]
fn stdio_context_profile_resolves_export_and_keeps_known_file_raw_fallback() {
    use std::io::{BufRead, BufReader};
    let d = tempfile::tempdir().unwrap();
    fs::create_dir(d.path().join("package")).unwrap();
    fs::write(
        d.path().join("package/__init__.py"),
        "from .api import Handler as Public\n",
    )
    .unwrap();
    let definition =
        "    @classmethod\n    async def send(cls, value):\n        return helper(value)\n";
    fs::write(
        d.path().join("package/api.py"),
        format!("def helper(value): return value\nclass Handler:\n{definition}"),
    )
    .unwrap();
    let mut child = Command::new(env!("CARGO_BIN_EXE_cami-code-tools"))
        .args(["--profile", "context", "--root"])
        .arg(d.path())
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let mut stdin = child.stdin.take().unwrap();
    let mut stdout = BufReader::new(child.stdout.take().unwrap());
    let mut request = |message: Value| -> Value {
        writeln!(stdin, "{message}").unwrap();
        stdin.flush().unwrap();
        if message.get("id").is_none() {
            return Value::Null;
        }
        let mut line = String::new();
        stdout.read_line(&mut line).unwrap();
        serde_json::from_str(&line).unwrap()
    };
    request(
        json!({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"context-process","version":"1"}}}),
    );
    request(json!({"jsonrpc":"2.0","method":"notifications/initialized"}));
    let catalog = request(json!({"jsonrpc":"2.0","id":2,"method":"tools/list"}));
    let tools = catalog["result"]["tools"].as_array().unwrap();
    assert_eq!(
        tools
            .iter()
            .map(|t| t["name"].as_str().unwrap())
            .collect::<Vec<_>>(),
        ["code_context", "code_read", "code_apply"]
    );
    assert!(tools[0]["inputSchema"]["properties"].get("view").is_none());
    assert!(tools[1]["inputSchema"]["properties"].get("view").is_none());
    let found = request(
        json!({"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"code_context","arguments":{"names":["package.Public.send"]}}}),
    );
    assert_eq!(found["result"]["isError"], false, "{found}");
    let text = found["result"]["content"][0]["text"].as_str().unwrap();
    assert!(text.contains("status=resolved_static"));
    assert!(text.contains("from .api import Handler as Public"));
    assert!(text.contains(definition));
    assert!(text.contains("definition=Handler.send"));
    assert!(text.contains("relation=local_call status=static_source from=Handler.send to=helper"));
    assert!(text.contains("def helper(value): return value"));
    assert_eq!(text.matches("sha256=").count(), 2);
    let read = request(
        json!({"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"code_read","arguments":{"files":[{"path":"package/api.py","raw":true}]}}}),
    );
    assert_eq!(read["result"]["isError"], false);
    assert!(read["result"]["content"][0]["text"]
        .as_str()
        .unwrap()
        .contains(definition));
    let hidden = request(
        json!({"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"code_find","arguments":{"queries":["send"]}}}),
    );
    assert_eq!(hidden["result"]["isError"], true);
    let invalid = request(
        json!({"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"code_read","arguments":{"view":"definition","files":[{"path":"package/api.py"}]}}}),
    );
    assert_eq!(invalid["result"]["isError"], true);
    fs::write(d.path().join("whole.txt"), "whole source\n".repeat(800)).unwrap();
    let batch = request(
        json!({"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"code_read","arguments":{"files":[{"path":"whole.txt"},{"path":"absent"},{"path":"package/api.py","start_line":5,"end_line":5}],"max_bytes":2048}}}),
    );
    assert_eq!(batch["result"]["isError"], false, "{batch}");
    let text = batch["result"]["content"][0]["text"].as_str().unwrap();
    assert!(text.contains("read request=1 path=\"absent\" status=not_found"));
    assert!(text.contains("read request=2\n"));
    assert!(text.contains("return helper(value)"));
    assert!(text.contains("whole source\n"));
    let footer: Value = serde_json::from_str(
        text.lines()
            .last()
            .unwrap()
            .strip_prefix("[cami ")
            .unwrap()
            .strip_suffix(']')
            .unwrap(),
    )
    .unwrap();
    assert_eq!(footer["read"]["missing_files"], 1);
    assert_eq!(footer["read"]["deferred_requests"], json!([0]));
    assert!(!footer["continuation"].is_null());
    let fatal = request(
        json!({"jsonrpc":"2.0","id":8,"method":"tools/call","params":{"name":"code_read","arguments":{"files":[{"path":"package/api.py"},{"path":"../escape"}]}}}),
    );
    assert_eq!(fatal["result"]["isError"], true);
    drop(request);
    drop(stdin);
    assert!(child.wait().unwrap().success());
}

#[test]
fn stdio_working_set_archive_restores_original_exchange_after_restart() {
    let d = tempfile::tempdir().unwrap();
    let workspace = d.path().join("work");
    let archive = d.path().join("archive");
    fs::create_dir(&workspace).unwrap();
    let original = format!("historical λ\r\n{}", "x".repeat(20000));
    let call = json!({"type":"tool","id":"call_old","name":"read","executed":false,
        "state":{"status":"completed","input":{"path":"source.py"},"content":[{"type":"text","text":original}]},"time":{"completed":2}});
    let old_pair = json!([
        {"id":"msg_call","role":"assistant","content":[{"type":"tool-call","id":"call_old","name":"read","input":{"path":"source.py"},"providerExecuted":false}]},
        {"role":"tool","content":[{"type":"tool-result","id":"call_old","name":"read","result":{"type":"text","value":original},"providerExecuted":false}]}
    ]);
    let mut messages =
        vec![json!({"id":"msg_user","role":"user","content":[{"type":"text","text":"Old task"}]})];
    messages.extend(old_pair.as_array().unwrap().iter().cloned());
    messages.extend([
        json!({"id":"msg_final","role":"assistant","content":[{"type":"text","text":"Done"}]}),
        json!({"id":"msg_next","role":"user","content":[{"type":"text","text":"Next task"}]}),
    ]);
    let request = json!({"id":1,"session_id":"ses_process","messages":messages,"raw":[
        {"id":"msg_user","type":"user","text":"Old task"},
        {"id":"msg_call","type":"assistant","finish":"tool-calls","content":[call]},
        {"id":"msg_final","type":"assistant","finish":"stop","time":{"completed":3},"content":[{"type":"text","text":"Done"}]},
        {"id":"msg_fence","type":"idle","outcome":"succeeded","time":{"created":4}},
        {"id":"msg_next","type":"user","text":"Next task"}
    ],"events":[{"id":"evt_fence","type":"session.execution.succeeded","created":4,"data":{"sessionID":"ses_process"},"durable":{"aggregateID":"ses_process","seq":1}}]});
    let run = |arguments: &[&str], input: String| {
        let mut child = Command::new(env!("CARGO_BIN_EXE_cami-code-tools"))
            .args([
                "--root",
                workspace.to_str().unwrap(),
                "--history-root",
                archive.to_str().unwrap(),
            ])
            .args(arguments)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        child
            .stdin
            .take()
            .unwrap()
            .write_all(input.as_bytes())
            .unwrap();
        let output = child.wait_with_output().unwrap();
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        String::from_utf8(output.stdout)
            .unwrap()
            .lines()
            .map(|line| serde_json::from_str::<Value>(line).unwrap())
            .collect::<Vec<_>>()
    };
    let prepared = run(&["--retention-stdio"], format!("{request}\n"));
    assert_eq!(
        prepared[0]["result"]["audit"]["status"], "projected",
        "{prepared:?}"
    );
    let reference = prepared[0]["result"]["audit"]["archive_refs"][0]
        .as_str()
        .unwrap();
    fs::write(workspace.join("source.py"), "FRESH CURRENT CONTENT").unwrap();
    let wire = [
        json!({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"history-process","version":"1"}}}),
        json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
        json!({"jsonrpc":"2.0","id":2,"method":"tools/list"}),
        json!({"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"code_history","arguments":{"ref":reference,"max_bytes":131072}}}),
        json!({"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"code_history","arguments":{"ref":"not-a-reference"}}}),
    ].iter().map(|v|format!("{v}\n")).collect::<String>();
    let rows = run(&["--profile", "working-set"], wire);
    let tools = rows[1]["result"]["tools"].as_array().unwrap();
    assert_eq!(tools.len(), 4);
    let schema = tools.iter().find(|t| t["name"] == "code_history").unwrap();
    assert_eq!(
        schema["inputSchema"]["x-cami-history-namespace"],
        prepared[0]["result"]["archive_namespace"]
    );
    assert_eq!(rows[2]["result"]["isError"], false);
    let text = rows[2]["result"]["content"][0]["text"].as_str().unwrap();
    let body = text.rsplit_once("\n[cami ").unwrap().0;
    let record: Value = serde_json::from_str(body).unwrap();
    assert_eq!(record["value"]["outgoing_exchange"], old_pair);
    assert_eq!(
        record["value"]["raw_assistant"]["content"][0]["state"]["content"][0]["text"],
        original
    );
    assert_eq!(rows[3]["result"]["isError"], true);
}

#[test]
fn stdio_fast_has_one_schema_combines_selectors_and_rejects_mutation() {
    let d = tempfile::tempdir().unwrap();
    let python_source = format!(
        "def work():\n    value = 0\n{}    return 'PYTHON'\n",
        "    value += 1\n".repeat(16)
    );
    fs::write(d.path().join("api.py"), &python_source).unwrap();
    fs::write(
        d.path().join("client.js"),
        "export const value = 'JAVASCRIPT';\n",
    )
    .unwrap();
    let mut child = Command::new(env!("CARGO_BIN_EXE_cami-code-tools"))
        .args(["--profile", "fast", "--root"])
        .arg(d.path())
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let messages = [
        json!({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"fast-process","version":"1"}}}),
        json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
        json!({"jsonrpc":"2.0","id":2,"method":"tools/list"}),
        json!({"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"code_get","arguments":{"names":["api.work"],"queries":["JAVASCRIPT"],"files":[{"path":"absent"}]}}}),
        json!({"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"code_apply","arguments":{"files":[{"path":"api.py","expected_sha256":format!("{:x}",Sha256::digest(python_source.as_bytes())),"replacements":[{"old":"PYTHON","new":"MUTATED"}]}]}}}),
        json!({"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"code_get","arguments":{"queries":["work"],"max_bytes":4096}}}),
        json!({"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"code_get","arguments":{"paths":["."]}}}),
        json!({"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"code_get","arguments":{"intent":"work python","paths":["api.py"]}}}),
    ];
    let mut stdin = child.stdin.take().unwrap();
    for message in messages {
        writeln!(stdin, "{message}").unwrap();
    }
    drop(stdin);
    let out = child.wait_with_output().unwrap();
    assert!(out.status.success());
    let rows: Vec<Value> = String::from_utf8(out.stdout)
        .unwrap()
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect();
    assert_eq!(rows.len(), 7);
    let tools = rows[1]["result"]["tools"].as_array().unwrap();
    assert_eq!(tools.len(), 1);
    assert_eq!(tools[0]["name"], "code_get");
    assert_eq!(rows[2]["result"]["isError"], false, "{}", rows[2]);
    let text = rows[2]["result"]["content"][0]["text"].as_str().unwrap();
    assert!(text.contains("PYTHON"));
    assert!(text.contains("JAVASCRIPT"));
    assert!(text.contains("status=not_found"));
    assert!(text.contains("complete=file") || text.contains("complete=definition"));
    assert!(text.contains("\"get\":"));
    assert_eq!(rows[3]["result"]["isError"], true);
    assert_eq!(rows[3]["result"]["content"][0]["text"], "unknown tool");
    let declaration = rows[4]["result"]["content"][0]["text"].as_str().unwrap();
    assert_eq!(rows[4]["result"]["isError"], false);
    assert!(declaration.contains("definition=work") && declaration.contains("return 'PYTHON'"));
    let listing = rows[5]["result"]["content"][0]["text"].as_str().unwrap();
    assert_eq!(rows[5]["result"]["isError"], false);
    assert!(listing.contains("path=\"api.py\"") && listing.contains("\"source_read\":false"));
    assert!(!listing.contains("sha256=") && !listing.contains("body_bytes="));
    let intent = rows[6]["result"]["content"][0]["text"].as_str().unwrap();
    assert_eq!(rows[6]["result"]["isError"], false, "{}", rows[6]);
    assert!(
        intent.contains("return 'PYTHON'") && intent.contains("\"ranking\":\"lexical\""),
        "{intent}"
    );
    assert!(fs::read_to_string(d.path().join("api.py"))
        .unwrap()
        .contains("PYTHON"));
}
