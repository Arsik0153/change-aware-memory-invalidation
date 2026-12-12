use super::*;
use std::{fs, os::unix::fs::symlink};
use tempfile::tempdir;
fn put(root: &std::path::Path, path: &str, text: &str) {
    let p = root.join(path);
    fs::create_dir_all(p.parent().unwrap()).unwrap();
    fs::write(p, text).unwrap();
}
fn get(w: &Workspace, args: Value) -> Value {
    fast::run(w, args).unwrap()
}
fn bodies(text: &str) -> Vec<(usize, usize, String)> {
    let mut at = 0;
    let mut output = Vec::new();
    while at < text.len() {
        let end = at + text[at..].find('\n').unwrap_or(text.len() - at);
        let line = &text[at..end];
        at = (end + 1).min(text.len());
        if line.starts_with('B') && line.contains(" body_bytes=") {
            let n: usize = line
                .split(" body_bytes=")
                .nth(1)
                .unwrap()
                .split_whitespace()
                .next()
                .unwrap()
                .parse()
                .unwrap();
            let span = line
                .split(" bytes=")
                .nth(1)
                .unwrap()
                .split_whitespace()
                .next()
                .unwrap();
            let (start, end) = span.split_once("..").unwrap();
            if !line.contains(" source_in=") {
                output.push((
                    start.parse().unwrap(),
                    end.parse().unwrap(),
                    text[at..at + n].into(),
                ));
            }
            at += n;
        }
    }
    output
}
#[test]
fn fast_combines_python_seed_callers_tests_nonpython_literals_and_direct_ranges() {
    let d = tempdir().unwrap();
    put(d.path(),"api.py","def seed(value):\n    first = value\n    middle = helper(first)\n    last = middle\n    return last\n\ndef helper(value):\n    return value + 1\n");
    put(
        d.path(),
        "tests/test_api.py",
        "from api import seed\ndef test_seed():\n    assert seed(1) == 2\n",
    );
    put(
        d.path(),
        "client.js",
        "export function use() {\n  return 'MARKER';\n}\n",
    );
    put(d.path(), "notes.txt", "before\r\nDIRECT λ\r\nafter");
    let w = Workspace::new(d.path()).unwrap();
    let r = get(
        &w,
        json!({"names":["api.seed"],"queries":["middle = helper","MARKER"],"files":[{"path":"notes.txt","start_line":2,"end_line":2},{"path":"absent"}]}),
    );
    let text = r["text"].as_str().unwrap();
    assert!(text.contains("definition=seed"), "{text}");
    assert!(text.contains("relation=local_call"), "{text}");
    assert!(text.contains("relation=test_reference"), "{text}");
    assert!(text.contains("return 'MARKER'"), "{text}");
    assert!(text.contains("DIRECT λ\r\n"), "{text}");
    assert!(text.contains("status=not_found"));
    assert_eq!(text.matches("def seed(value)").count(), 1, "{text}");
    assert!(text.contains("source_in="));
    assert_eq!(r["get"]["files"]["missing"], 1);
    assert_eq!(r["get"]["queries"]["scan_complete"], true);
    assert!(r["continuation"].is_null(), "{r}");
}
#[test]
fn fast_unresolved_names_do_not_displace_literal_evidence() {
    let d = tempdir().unwrap();
    put(d.path(), "client.js", "const value = 'LITERAL';\n");
    let w = Workspace::new(d.path()).unwrap();
    let names: Vec<_> = (0..8)
        .map(|i| format!("missing_{i}_{}", "x".repeat(60)))
        .collect();
    let r = get(
        &w,
        json!({"names":names,"queries":["LITERAL"],"max_bytes":512}),
    );
    assert!(
        r["text"]
            .as_str()
            .unwrap()
            .contains("const value = 'LITERAL'"),
        "{r}"
    );
    assert_eq!(r["get"]["names"]["unresolved"], 8);
    assert!(!r["continuation"].is_null());
    let no_match = get(&w, json!({"queries":["not found"]}));
    assert!(no_match["text"]
        .as_str()
        .unwrap()
        .contains("status=no_match"));
    assert_eq!(no_match["get"]["queries"]["scan_complete"], true);
}
#[test]
fn fast_raw_pages_reconstruct_exact_utf8_crlf_and_bind_missing_and_arguments() {
    let d = tempdir().unwrap();
    let source = format!("{}NO_FINAL", "λ\r\n".repeat(200));
    put(d.path(), "raw.txt", &source);
    let w = Workspace::new(d.path()).unwrap();
    let base = json!({"files":[{"path":"raw.txt","raw":true},{"path":"absent"}],"max_bytes":512});
    let first = get(&w, base.clone());
    let mut args = base.clone();
    let mut reconstructed = String::new();
    loop {
        let r = get(&w, args.clone());
        let text = r["text"].as_str().unwrap();
        assert!(text.len() <= 512);
        assert!(!text.contains("source_omitted=true"));
        for (start, end, body) in bodies(text) {
            assert_eq!(start, reconstructed.len());
            assert_eq!(end - start, body.len());
            reconstructed.push_str(&body);
        }
        if r["continuation"].is_null() {
            break;
        }
        args["cursor"] = r["continuation"].clone();
    }
    assert_eq!(reconstructed, source);
    let mut next = base;
    next["cursor"] = first["continuation"].clone();
    put(d.path(), "absent", "created\n");
    assert!(fast::run(&w, next.clone()).unwrap_err().contains("stale"));
    fs::remove_file(d.path().join("absent")).unwrap();
    next["queries"] = json!(["λ"]);
    assert!(fast::run(&w, next).unwrap_err().contains("mismatched"));
}
#[test]
fn fast_cursor_binds_query_negative_source_and_named_related_sources() {
    let d = tempdir().unwrap();
    put(d.path(), "a.txt", &"match\n".repeat(160));
    put(d.path(), "z.txt", "negative\n");
    let w = Workspace::new(d.path()).unwrap();
    let mut args = json!({"queries":["match"],"max_bytes":512});
    let first = get(&w, args.clone());
    args["cursor"] = first["continuation"].clone();
    assert!(!args["cursor"].is_null());
    put(d.path(), "z.txt", "changed!\n");
    assert!(fast::run(&w, args).unwrap_err().contains("stale"));
    put(
        d.path(),
        "api.py",
        "def work():\n    return helper()\ndef helper():\n    return 1\n",
    );
    let mut args = json!({"names":["api.work"],"queries":["match"],"max_bytes":512});
    let first = get(&w, args.clone());
    args["cursor"] = first["continuation"].clone();
    put(
        d.path(),
        "api.py",
        "def work():\n    return helper()\ndef helper():\n    return 2\n",
    );
    assert!(fast::run(&w, args).unwrap_err().contains("stale"));
}
#[test]
fn fast_ranges_missing_guards_and_scope_limits_are_strict() {
    let d = tempdir().unwrap();
    put(d.path(), "good", "one\ntwo\n");
    put(d.path(), "binary", "\0");
    symlink(d.path().join("good"), d.path().join("link")).unwrap();
    let w = Workspace::new(d.path()).unwrap();
    for spec in [
        json!({"path":"../escape"}),
        json!({"path":"link"}),
        json!({"path":"binary"}),
        json!({"path":"good","start_line":0}),
        json!({"path":"absent","expected_sha256":"stale"}),
        json!({"path":"good","expected_sha256":"stale"}),
        json!({"path":"absent","start_line":2,"raw":true}),
    ] {
        assert!(fast::run(&w, json!({"queries":["one"],"files":[spec]})).is_err());
    }
    assert!(fast::run(&w, json!({"queries":["one"],"paths":["../escape"]})).is_err());
    assert!(
        fast::run(&w, json!({"queries":["one"],"paths":vec![".";33]}))
            .unwrap_err()
            .contains("32 scopes")
    );
    assert!(fast::run(&w, json!({"queries":["one\ntwo"]})).is_err());
    assert!(fast::run(&w, json!({"queries":["one"],"regex":true})).is_err());
    assert!(fast::run(&w, json!({})).is_err());
    let scoped = get(&w, json!({"queries":["two"],"paths":["good","./good"]}));
    assert_eq!(scoped["get"]["queries"]["matched_lines"], json!([1]));
}
#[test]
fn fast_catalog_has_one_small_schema_and_mutation_cannot_bypass_it() {
    let d = tempdir().unwrap();
    put(d.path(), "good", "one\n");
    let w = Workspace::new(d.path()).unwrap();
    let list = catalog(Profile::Fast);
    assert_eq!(list["tools"].as_array().unwrap().len(), 1);
    assert_eq!(list["tools"][0]["name"], "code_get");
    assert!(list.to_string().len() * 2 < catalog(Profile::Context).to_string().len());
    let mut phase = 2;
    for name in [
        "code_apply",
        "code_read",
        "code_context",
        "code_find",
        "code_history",
    ] {
        let r = dispatch_profile(&w,&mut phase,&json!({"method":"tools/call","params":{"name":name,"arguments":{"files":[{"path":"good","expected_sha256":workspace::digest(b"one\n"),"replacements":[{"old":"one","new":"MUTATED"}]}]}}}),Profile::Fast).unwrap();
        assert_eq!(r["isError"], true, "{name}: {r}");
    }
    assert_eq!(fs::read_to_string(d.path().join("good")).unwrap(), "one\n");
    let properties = list["tools"][0]["inputSchema"]["properties"]
        .as_object()
        .unwrap();
    assert_eq!(
        properties.keys().map(String::as_str).collect::<Vec<_>>(),
        [
            "cursor",
            "files",
            "intent",
            "max_bytes",
            "names",
            "paths",
            "queries"
        ]
    );
}
