mod bindings;
mod context;
mod evidence;
mod fast;
mod history;
mod named_context;
mod relations;
mod retention;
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
#[derive(Clone, Copy, PartialEq, Eq)]
enum Profile {
    Compatibility,
    Context,
    WorkingSet,
    Fast,
}
fn catalog(profile: Profile) -> Value {
    let page = json!({"type":"integer","minimum":512,"maximum":131072,"default":16000});
    let cursor = json!({"type":"string","description":"Exact continuation returned by prior call; repeat other arguments unchanged. Stale source requires restart."});
    if profile == Profile::Fast {
        return json!({"tools":[tool_schema("code_get",
            "Describe behavior in intent to rank lexical source and Python references. Or use paths alone to list, files for exact reads (inclusive lines or raw), names for Python exports. Repeat args with cursor to continue.",
            json!({
                "intent":{"type":"string","minLength":1,"maxLength":4096},
                "names":{"type":"array","maxItems":8,"items":{"type":"string"}},
                "files":{"type":"array","maxItems":32,"items":{"type":"object","properties":{
                    "path":{"type":"string"},"start_line":{"type":"integer","minimum":1},"end_line":{"type":"integer","minimum":1},"raw":{"type":"boolean"},"expected_sha256":{"type":"string"}
                },"required":["path"],"additionalProperties":false}},
                "paths":{"type":"array","maxItems":32,"items":{"type":"string"}},"max_bytes":page,"cursor":{"type":"string"}
            }),json!([]))]});
    }
    let mut catalog = json!({"tools":[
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
    ]});
    if profile != Profile::Compatibility {
        catalog["tools"][0]=tool_schema("code_context","Get complete Python definitions from bare, Class.method or package-qualified names, plus bounded related local source/test evidence. Known public names need no file discovery. Static links, candidates, clipping and continuation are explicit; no runtime binding or complete semantic closure is claimed. Use code_read for known ranges and shell for literal usages.",json!({
            "names":{"type":"array","minItems":1,"maxItems":8,"items":{"type":"string"},"description":"Python source names, for example parse_config, Client.send, or package.public_name. Package exports are resolved through local source bindings; no guessed suffix matches."},
            "paths":{"type":"array","items":{"type":"string"},"description":"Optional workspace-relative or in-root absolute source discovery scopes; narrowing to src can disambiguate source roots."},
            "max_bytes":page,"cursor":cursor
        }),json!(["names"]));
        catalog["tools"][1]["description"]=json!("Batch-read UTF-8 files/inclusive ranges; raw uses byte chunks. Missing paths return item errors alongside source. Line targets precede whole files; request indexes identify files entries. Repeat unchanged arguments with continuation for deferred source/errors. expected_sha256 rejects stale source. Ignored/hidden paths allowed. Use code_context for named Python definitions.");
        catalog["tools"][1]["inputSchema"]["properties"]
            .as_object_mut()
            .unwrap()
            .remove("view");
    }
    if profile == Profile::WorkingSet {
        catalog["tools"].as_array_mut().unwrap().push(tool_schema("code_history","Recover an exact archived historical tool exchange by its receipt reference. Returns original arguments/results/envelope as data, never executes them or substitutes current source. Paginated UTF-8 archive record; repeat arguments with continuation.",json!({"ref":{"type":"string","description":"Exact opaque archive reference from a context retention receipt"},"max_bytes":page,"cursor":cursor}),json!(["ref"])));
    }
    catalog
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
        "context",
        "history",
        "get",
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
            "read",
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
fn display_fast_result(mut value: Value) -> String {
    // A single fast page already states completeness and carries its
    // selector audit. Keep the explicit null continuation.
    if value["continuation"].is_null() && value["returned"] == value["total"] {
        if let Some(page) = value.as_object_mut() {
            page.remove("returned");
            page.remove("total");
            page.remove("details");
        }
    }
    display_result(&value)
}
#[cfg(test)]
fn dispatch(workspace: &Workspace, phase: &mut u8, message: &Value) -> Result<Value> {
    dispatch_profile(workspace, phase, message, Profile::Compatibility)
}
#[cfg(test)]
fn dispatch_profile(
    workspace: &Workspace,
    phase: &mut u8,
    message: &Value,
    profile: Profile,
) -> Result<Value> {
    dispatch_archived(workspace, phase, message, profile, None)
}
fn dispatch_archived(
    workspace: &Workspace,
    phase: &mut u8,
    message: &Value,
    profile: Profile,
    archive: Option<&history::Archive>,
) -> Result<Value> {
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
        "tools/list" if *phase == 2 => {
            let mut value = catalog(profile);
            if profile == Profile::WorkingSet {
                let namespace = archive.ok_or("history archive unavailable")?.namespace();
                for tool in value["tools"].as_array_mut().unwrap() {
                    if tool["name"] == "code_history" {
                        tool["inputSchema"]["x-cami-history-namespace"] = json!(namespace);
                    }
                }
            }
            Ok(value)
        }
        "tools/call" if *phase == 2 => {
            let name = params["name"].as_str().ok_or("tool name required")?;
            let args = params.get("arguments").cloned().unwrap_or(json!({}));
            let result = match name {
                "code_find" if profile == Profile::Compatibility => tools::find(workspace, args),
                "code_get" if profile == Profile::Fast => fast::run(workspace, args),
                "code_context" if matches!(profile, Profile::Context | Profile::WorkingSet) => {
                    named_context::run(workspace, args)
                }
                "code_read" if profile != Profile::Fast => {
                    if profile != Profile::Compatibility
                        && args
                            .get("view")
                            .map(|v| v.as_str() != Some("lines"))
                            .unwrap_or(false)
                    {
                        Err("context profile code_read reads literal files/ranges; use code_context for definitions, or compatibility profile for legacy views".into())
                    } else if profile != Profile::Compatibility {
                        tools::read_compact(workspace, args)
                    } else {
                        tools::read(workspace, args)
                    }
                }
                "code_apply" if profile != Profile::Fast => tools::apply(workspace, args),
                "code_history" if profile == Profile::WorkingSet => archive
                    .ok_or("history archive unavailable".to_owned())
                    .and_then(|store| store.read(args)),
                _ => Err("unknown tool".into()),
            };
            Ok(match result {
                Ok(value) => {
                    let text = if profile == Profile::Fast {
                        display_fast_result(value)
                    } else {
                        display_result(&value)
                    };
                    json!({"content":[{"type":"text","text":text}],"isError":false})
                }
                Err(error) => json!({"content":[{"type":"text","text":error}],"isError":true}),
            })
        }
        _ => Err("unsupported method or initialization incomplete".into()),
    }
}
fn main() -> std::result::Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args_os().skip(1);
    let mut root = None;
    let mut profile = Profile::Compatibility;
    let mut profile_seen = false;
    let mut history_root = None;
    let mut retention_stdio = false;
    let mut tool_prefix = "cami_code_".to_owned();
    while let Some(flag) = args.next() {
        match flag.to_str() {
            Some("--root") if root.is_none()=>root=Some(PathBuf::from(args.next().ok_or("missing --root value")?)),
            Some("--profile") if !profile_seen=>{profile_seen=true;profile=match args.next().and_then(|v|v.to_str().map(str::to_owned)).as_deref(){Some("context")=>Profile::Context,Some("working-set")=>Profile::WorkingSet,Some("compatibility")=>Profile::Compatibility,Some("fast")=>Profile::Fast,_=>return Err("--profile must be context, working-set, compatibility or fast".into())};},
            Some("--history-root") if history_root.is_none()=>history_root=Some(PathBuf::from(args.next().ok_or("missing history root")?)),
            Some("--retention-stdio") if !retention_stdio=>retention_stdio=true,
            Some("--tool-prefix")=>tool_prefix=args.next().and_then(|s|s.to_str().map(str::to_owned)).ok_or("missing tool prefix")?,
            _=>return Err("usage: cami-code-tools --root ABSOLUTE_WORKSPACE [--profile context|working-set|compatibility|fast]".into()),
        }
    }
    let root = root.ok_or("--root is required")?;
    if !root.is_absolute() {
        return Err("--root must be absolute".into());
    }
    let workspace = Workspace::new(&root).map_err(io::Error::other)?;
    if (profile == Profile::WorkingSet || retention_stdio) && history_root.is_none() {
        return Err("working-set/retention requires --history-root outside workspace".into());
    }
    if tool_prefix.len() > 64
        || !tool_prefix
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-')
    {
        return Err("invalid MCP tool prefix".into());
    }
    let archive = history_root
        .as_ref()
        .map(|path| history::Archive::open(path, &workspace))
        .transpose()
        .map_err(io::Error::other)?;
    let frame_limit = if retention_stdio {
        8 * 1024 * 1024
    } else {
        MAX_FRAME
    };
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
            if bytes.len() + size <= frame_limit && !overflow {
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
        if retention_stdio {
            let response = match parsed {
                Ok(message) => {
                    let id = message["id"].clone();
                    match workspace.check_root() {
                        Ok(()) => {
                            json!({"id":id,"result":retention::prepare(archive.as_ref().unwrap(),message,&tool_prefix)})
                        }
                        Err(error) => json!({"id":id,"error":error}),
                    }
                }
                Err(error) => json!({"error":error}),
            };
            serde_json::to_writer(&mut output, &response)?;
            output.write_all(b"\n")?;
            output.flush()?;
            continue;
        }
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
                    match dispatch_archived(
                        &workspace,
                        &mut phase,
                        &message,
                        profile,
                        archive.as_ref(),
                    ) {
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

#[cfg(test)]
mod named_context_tests;

#[cfg(test)]
mod bundle_tests;

#[cfg(test)]
mod compact_read_tests;

#[cfg(test)]
mod fast_tests;

#[cfg(test)]
mod fast_v3_tests;

#[cfg(test)]
mod fast_v4_tests;

#[cfg(test)]
mod retention_tests;
