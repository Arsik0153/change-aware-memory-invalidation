mod context;
mod syntax;
mod tools;
mod workspace;
use serde_json::{json, Value};
use std::{
    io::{self, BufRead, Write},
    path::PathBuf,
};
use workspace::{Result, Workspace};
const MAX_FRAME: usize = 1024 * 1024;
fn tool_schema(name: &str, description: &str, properties: Value, required: Value) -> Value {
    json!({"name":name,"description":description,"inputSchema":{"type":"object","properties":properties,"required":required,"additionalProperties":false}})
}
fn catalog() -> Value {
    let page = json!({"type":"integer","minimum":512,"maximum":131072,"default":16000});
    let cursor = json!({"type":"string","description":"Exact continuation returned by prior call; repeat other arguments unchanged. Stale source requires restart."});
    json!({"tools":[
        tool_schema("code_find","Search literal/regex queries. Python declaration hits return complete syntax definitions by default, including decorators and method bodies; exact declaration-name hits rank first. Full definitions avoid a follow-up body read. Other hits remain behind explicit continuation. Every result is exact current source with SHA and completeness metadata; errors/oversize/unsupported syntax fall back to marked partial line context. Empty queries lists filenames only. Gitignore/.ignore honored; hidden/symlinks excluded.",json!({
            "view":{"type":"string","enum":["auto","lines","definition"],"default":"auto","description":"auto: Python declaration/decorator hits return complete syntax definitions when they fit. lines preserves literal windows. definition expands enclosing Python definitions for body hits too. Lower-priority matches remain in continuation."},
            "queries":{"type":"array","maxItems":8,"items":{"type":"string"}},
            "paths":{"type":"array","items":{"type":"string"},"description":"File/directory prefixes, relative to workspace or absolute inside it; workspace root itself searches all files"},
            "regex":{"type":"boolean","default":false},"ignore_case":{"type":"boolean","default":false},
            "context":{"type":"integer","minimum":0,"maximum":30,"default":3},"max_results":{"type":"integer","minimum":1,"maximum":200,"default":20},"max_bytes":page,"cursor":cursor
        }),json!([])),
        tool_schema("code_read","Read exact current UTF-8 files in one call. Line ranges are inclusive, default whole file; raw returns exact UTF-8 chunks with byte offsets. Repeat unchanged arguments with continuation. expected_sha256 rejects stale observations. Explicit paths can read ignored/hidden files.",json!({
            "view":{"type":"string","enum":["lines","auto","definition"],"default":"lines","description":"lines preserves requested ranges. definition expands the enclosing Python definition; omitted end_line selects start_line only. Unsupported/error/oversize results remain explicitly partial source."},
            "files":{"type":"array","minItems":1,"maxItems":32,"items":{"type":"object","properties":{
                "path":{"type":"string","description":"Workspace-relative or absolute inside workspace; symlinks and parent traversal rejected"},"start_line":{"type":"integer","minimum":1},"end_line":{"type":"integer","minimum":1},"raw":{"type":"boolean","default":false},"expected_sha256":{"type":"string"}
            },"required":["path"],"additionalProperties":false}},"max_bytes":page,"cursor":cursor
        }),json!(["files"])),
        tool_schema("code_apply","Replace unique exact old text in existing UTF-8 files using required current sha256. Replacements refer to original bytes and cannot overlap. Validates entire batch, stages, revalidates then atomically renames each file. Batch is not crash-atomic; external writers must be quiescent. Returns a compact success receipt with fresh hashes and final-file half-open byte ranges; it does not repeat edit text. Optional preview_bytes returns bounded merged source windows, with explicit omitted preview counts. Native editing remains available for new/delete files.",json!({
            "preview_bytes":{"type":"integer","minimum":0,"maximum":16384,"default":0,"description":"Optional total source-preview budget; 0 returns metadata only. Omitted preview is not a partial edit. Expand with code_read and fresh sha256."},
            "files":{"type":"array","minItems":1,"maxItems":16,"items":{"type":"object","properties":{
                "path":{"type":"string","description":"Workspace-relative or absolute inside workspace; symlinks and parent traversal rejected"},"expected_sha256":{"type":"string"},"replacements":{"type":"array","minItems":1,"maxItems":64,"items":{"type":"object","properties":{"old":{"type":"string","minLength":1},"new":{"type":"string"}},"required":["old","new"],"additionalProperties":false}}
            },"required":["path","expected_sha256","replacements"],"additionalProperties":false}}
        }),json!(["files"]))
    ]})
}
/// Keep literal source readable. Only small dynamic metadata is JSON, in one footer.
fn display_result(value: &Value) -> String {
    let mut text = value["text"].as_str().unwrap_or_default().to_owned();
    let mut metadata = serde_json::Map::new();
    for key in [
        "returned",
        "total",
        "continuation",
        "status",
        "files",
        "counts",
        "preview",
    ] {
        if let Some(value) = value.get(key) {
            metadata.insert(key.into(), value.clone());
        }
    }
    if let Some(details) = value.get("details") {
        for key in [
            "scanned_bytes",
            "matched_lines",
            "deferred_results",
            "skipped_count",
            "skipped_first_10",
        ] {
            if let Some(value) = details.get(key) {
                metadata.insert(key.into(), value.clone());
            }
        }
    }
    if value.get("atomicity").is_some() {
        metadata.insert(
            "atomicity".into(),
            json!("per-file rename; batch not atomic"),
        );
    }
    if !text.ends_with('\n') {
        text.push('\n');
    }
    text.push_str("[cami ");
    text.push_str(&Value::Object(metadata).to_string());
    text.push_str("]\n");
    text
}
fn dispatch(workspace: &Workspace, phase: &mut u8, message: &Value) -> Result<Value> {
    let method = message
        .get("method")
        .and_then(Value::as_str)
        .ok_or("missing method")?;
    let params = message.get("params").cloned().unwrap_or(json!({}));
    match method {
        "initialize" => {
            if *phase != 0 {
                return Err("already initialized".into());
            }
            if !params["protocolVersion"].is_string()
                || !params["clientInfo"].is_object()
                || !params["capabilities"].is_object()
            {
                return Err("invalid initialize parameters".into());
            }
            *phase = 1;
            let requested = params["protocolVersion"].as_str().unwrap();
            let protocol = match requested {
                "2024-11-05" | "2025-03-26" | "2025-06-18" => requested,
                _ => "2025-06-18",
            };
            Ok(
                json!({"protocolVersion":protocol,"capabilities":{"tools":{"listChanged":false}},"serverInfo":{"name":"cami-code-tools","version":env!("CARGO_PKG_VERSION")}}),
            )
        }
        "ping" => Ok(json!({})),
        "tools/list" if *phase == 2 => Ok(catalog()),
        "tools/call" if *phase == 2 => {
            let name = params["name"].as_str().ok_or("tool name required")?;
            let args = params.get("arguments").cloned().unwrap_or(json!({}));
            let result = match name {
                "code_find" => tools::find(workspace, args),
                "code_read" => tools::read(workspace, args),
                "code_apply" => tools::apply(workspace, args),
                _ => Err("unknown tool".into()),
            };
            Ok(match result {
                Ok(value) => {
                    json!({"content":[{"type":"text","text":display_result(&value)}],"isError":false})
                }
                Err(error) => json!({"content":[{"type":"text","text":error}],"isError":true}),
            })
        }
        _ => Err("unsupported method or initialization incomplete".into()),
    }
}
fn main() -> std::result::Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args_os().skip(1);
    if args.next().as_deref() != Some(std::ffi::OsStr::new("--root")) {
        return Err("usage: cami-code-tools --root ABSOLUTE_WORKSPACE".into());
    }
    let root = PathBuf::from(args.next().ok_or("missing --root")?);
    if !root.is_absolute() || args.next().is_some() {
        return Err("usage: cami-code-tools --root ABSOLUTE_WORKSPACE".into());
    }
    let workspace = Workspace::new(&root).map_err(io::Error::other)?;
    let input = io::stdin();
    let mut input = input.lock();
    let output = io::stdout();
    let mut output = output.lock();
    let mut phase = 0;
    loop {
        let mut bytes = Vec::new();
        // Bounded accumulation, including malformed clients. Consume an overlong frame.
        let mut overflow = false;
        loop {
            let buffer = input.fill_buf()?;
            if buffer.is_empty() {
                break;
            }
            let size = buffer
                .iter()
                .position(|b| *b == b'\n')
                .map(|i| i + 1)
                .unwrap_or(buffer.len());
            let complete = buffer[size - 1] == b'\n';
            if bytes.len() + size <= MAX_FRAME && !overflow {
                bytes.extend_from_slice(&buffer[..size]);
            } else {
                overflow = true;
            }
            input.consume(size);
            if complete {
                break;
            }
        }
        if bytes.is_empty() && !overflow {
            break;
        }
        let parsed = if overflow {
            Err("frame exceeds 1MiB".to_owned())
        } else {
            serde_json::from_slice::<Value>(&bytes).map_err(|e| e.to_string())
        };
        let response = match parsed {
            Err(e) => json!({"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":e}}),
            Ok(message) => {
                let valid = message["jsonrpc"] == "2.0"
                    && message["method"].is_string()
                    && message.get("params").map(Value::is_object).unwrap_or(true);
                let id = message.get("id");
                if !valid
                    || id
                        .map(|id| !id.is_string() && !id.is_i64() && !id.is_u64())
                        .unwrap_or(false)
                {
                    json!({"jsonrpc":"2.0","id":null,"error":{"code":-32600,"message":"invalid request"}})
                } else if id.is_none() {
                    if message["method"] == "notifications/initialized" && phase == 1 {
                        phase = 2;
                    }
                    continue;
                } else {
                    match dispatch(&workspace, &mut phase, &message) {
                        Ok(result) => json!({"jsonrpc":"2.0","id":id,"result":result}),
                        Err(e) => {
                            json!({"jsonrpc":"2.0","id":id,"error":{"code":-32602,"message":e}})
                        }
                    }
                }
            }
        };
        serde_json::to_writer(&mut output, &response)?;
        output.write_all(b"\n")?;
        output.flush()?;
    }
    Ok(())
}

#[cfg(test)]
mod tests;

#[cfg(test)]
mod syntax_tests;
