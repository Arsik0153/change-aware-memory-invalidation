use super::*;
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    os::unix::fs::symlink,
};
use tempfile::tempdir;
fn put(root: &std::path::Path, path: &str, text: &str) {
    let p = root.join(path);
    fs::create_dir_all(p.parent().unwrap()).unwrap();
    fs::write(p, text).unwrap();
}
#[derive(Debug)]
struct Body {
    path: String,
    start: usize,
    end: usize,
    text: String,
    label: String,
}
fn bodies(text: &str) -> Vec<Body> {
    let mut files = BTreeMap::new();
    let mut result = Vec::new();
    let mut at = 0;
    while at < text.len() {
        let stop = at + text[at..].find('\n').unwrap_or(text.len() - at);
        let header = &text[at..stop];
        at = (stop + 1).min(text.len());
        if header.starts_with('F') {
            if let Some((id, rest)) = header.split_once(" path=") {
                if let Some((path, _)) = rest.rsplit_once(" sha256=") {
                    files.insert(id.to_owned(), serde_json::from_str::<String>(path).unwrap());
                }
            }
        }
        if !header.starts_with('B') || !header.contains(" body_bytes=") {
            continue;
        }
        let count: usize = header
            .split(" body_bytes=")
            .nth(1)
            .unwrap()
            .split_whitespace()
            .next()
            .unwrap()
            .parse()
            .unwrap();
        let fields: Vec<_> = header.split_whitespace().collect();
        let span = header
            .split(" bytes=")
            .nth(1)
            .unwrap()
            .split_whitespace()
            .next()
            .unwrap();
        let (start, end) = span.split_once("..").unwrap();
        if count > 0 {
            result.push(Body {
                path: files[fields[1]].clone(),
                start: start.parse().unwrap(),
                end: end.parse().unwrap(),
                text: text[at..at + count].into(),
                label: header.into(),
            });
        }
        at += count;
    }
    result
}
fn pages(w: &Workspace, mut args: Value) -> Vec<Value> {
    let mut result = Vec::new();
    loop {
        let r = fast::run(w, args.clone()).unwrap();
        assert!(
            r["text"].as_str().unwrap().len()
                <= args["max_bytes"].as_u64().unwrap_or(16000) as usize
        );
        let next = r["continuation"].clone();
        result.push(r);
        assert!(result.len() < 200);
        if next.is_null() {
            break;
        }
        args["cursor"] = next;
    }
    result
}
fn assert_literal_coverage(all: &[Value], path: &str, source: &str, first: usize, last: usize) {
    let ranges = tools::line_ranges(source);
    let shown: Vec<_> = all
        .iter()
        .flat_map(|v| bodies(v["text"].as_str().unwrap()))
        .filter(|b| b.path == path)
        .collect();
    for (a, b) in &ranges[first..last] {
        assert!(
            shown.iter().any(|body| body.start <= *a
                && body.end >= *b
                && source[body.start..body.end] == body.text),
            "missing exact line span {a}..{b}: {shown:?}"
        );
    }
}
#[test]
fn fast_v3_declaration_expands_exact_async_body_and_keeps_literal_neighbors() {
    let d = tempdir().unwrap();
    let source=format!("BEFORE = 1\r\n@wrap\r\nasync def target(\r\n    value,\r\n):\r\n{}    return value\r\nAFTER = 2", "    value += 1\r\n".repeat(16));
    put(d.path(), "api.py", &source);
    let w = Workspace::new(d.path()).unwrap();
    let all = pages(&w, json!({"queries":["target"],"max_bytes":4096}));
    let first = all[0]["text"].as_str().unwrap();
    assert!(
        first.contains("definition=target kind=async_function"),
        "{first}"
    );
    assert!(first.contains("return value"));
    assert!(first.contains("BEFORE = 1"));
    assert_eq!(all[0]["get"]["queries"]["declarations"]["expanded"], 1);
    assert_literal_coverage(&all, "api.py", &source, 0, 5);
    assert!(all
        .iter()
        .flat_map(|v| bodies(v["text"].as_str().unwrap()))
        .any(|b| b.text.starts_with("@wrap\r\nasync") && b.text.ends_with("return value\r\n")));
}
#[test]
fn fast_v3_ast_name_span_rejects_substrings_parameters_and_body_only_hits() {
    let d = tempdir().unwrap();
    put(
        d.path(),
        "api.py",
        "def target(payload):\n    word = 'needle'\n    return payload\n",
    );
    let w = Workspace::new(d.path()).unwrap();
    for q in ["targ", "payload", "needle", "def"] {
        let r = fast::run(&w, json!({"queries":[q]})).unwrap();
        assert!(
            !r["text"].as_str().unwrap().contains("definition=target"),
            "query {q}: {r}"
        );
        assert_eq!(r["get"]["queries"]["declarations"]["expanded"], 0);
    }
    let r = fast::run(&w, json!({"queries":["def target"]})).unwrap();
    assert!(r["text"].as_str().unwrap().contains("definition=target"));
}
#[test]
fn fast_v3_valid_python_whitespace_and_unicode_names_expand_without_empty_file_quota() {
    for separator in [" ", "\t", "\x0c"] {
        let d = tempdir().unwrap();
        for i in 0..20 {
            put(
                d.path(),
                &format!("empty_{i:02}.py"),
                "# no requested symbol\\\n",
            );
        }
        put(
            d.path(),
            "z.py",
            &format!("def{separator}λ(value):\n    return value\n"),
        );
        let w = Workspace::new(d.path()).unwrap();
        let r = fast::run(&w, json!({"queries":["λ"]})).unwrap();
        assert!(
            r["text"].as_str().unwrap().contains("definition=λ"),
            "{separator:?}: {r}"
        );
        assert_eq!(r["get"]["queries"]["declarations"]["parsed_files"], 1);
    }
}
#[test]
fn fast_v3_oversize_parse_and_unsupported_fallbacks_preserve_literal_source() {
    let d = tempdir().unwrap();
    let source = format!(
        "BEFORE = 1\ndef target():\n{}    return 3\nAFTER = 2\n",
        "    item = 123456\n".repeat(50)
    );
    put(d.path(), "large.py", &source);
    put(d.path(), "broken.py", "def broken(:\n    return 1\n");
    put(d.path(), "client.js", "function target() { return 1; }\n");
    let w = Workspace::new(d.path()).unwrap();
    let all = pages(&w, json!({"queries":["target","broken"],"max_bytes":512}));
    let text = all
        .iter()
        .map(|r| r["text"].as_str().unwrap())
        .collect::<String>();
    assert!(
        text.contains("expansion=false reason=definition_budget"),
        "{text}"
    );
    assert!(text.contains("definition_span") && text.contains("complete=false"));
    assert!(!text.contains("definition=target kind="));
    assert_literal_coverage(&all, "large.py", &source, 0, 4);
    assert_eq!(
        all[0]["get"]["queries"]["declarations"]["fallbacks"]["parse_error"],
        1
    );
    assert_eq!(
        all[0]["get"]["queries"]["declarations"]["fallbacks"]["unsupported_language"],
        1
    );
    for body in all.iter().flat_map(|r| bodies(r["text"].as_str().unwrap())) {
        if body.label.contains(" source bytes=") {
            assert!(!body.label.contains("source_omitted=true"));
        }
    }
}
#[test]
fn fast_v3_literal_declaration_seeds_have_static_call_and_test_reference_anchors() {
    let d = tempdir().unwrap();
    put(
        d.path(),
        "api.py",
        "def target(value):\n    return helper(value)\ndef helper(value):\n    return value + 1\n",
    );
    put(
        d.path(),
        "tests/test_api.py",
        "from api import target as invoke\ndef test_target():\n    return invoke(1)\n",
    );
    let w = Workspace::new(d.path()).unwrap();
    let r = fast::run(&w, json!({"queries":["target"]})).unwrap();
    let text = r["text"].as_str().unwrap();
    assert!(text.contains("relation=local_call"), "{text}");
    assert!(text.contains("relation=test_reference"), "{text}");
    assert!(text.contains("binding=from"), "{text}");
    assert_eq!(r["get"]["query_references"]["semantic_closure"], false);
    assert!(
        r["get"]["query_references"]["secondary_charged_bytes"]
            .as_u64()
            .unwrap()
            <= 2048
    );
}
#[test]
fn fast_v3_first_page_covers_queries_before_large_range_and_preserves_every_range_byte() {
    let d = tempdir().unwrap();
    let large = "range payload\n".repeat(500);
    put(d.path(), "large.txt", &large);
    put(d.path(), "a.py", "def alpha():\n    return 1\n");
    put(d.path(), "b.py", "def beta():\n    return 2\n");
    let w = Workspace::new(d.path()).unwrap();
    let all = pages(
        &w,
        json!({"files":[{"path":"large.txt","start_line":1,"end_line":500}],"queries":["alpha","beta"],"max_bytes":2048}),
    );
    let first = all[0]["text"].as_str().unwrap();
    assert!(
        first.contains("def alpha()") && first.contains("def beta()"),
        "{first}"
    );
    assert_literal_coverage(&all, "large.txt", &large, 0, 500);
}
#[test]
fn fast_v3_explicit_named_seed_is_resolved_before_optional_literal_reference_scan() {
    let d = tempdir().unwrap();
    put(d.path(), "aaa.py", "def query_target():\n    return 1\n");
    for i in 0..20 {
        put(
            d.path(),
            &format!("negative_{i:02}.py"),
            &"# not a reference\n".repeat(4),
        );
    }
    put(d.path(), "zzz.py", "def requested():\n    return 2\n");
    let w = Workspace::new(d.path()).unwrap();
    let r = fast::run_with_limits(
        &w,
        json!({"names":["zzz.requested"],"queries":["query_target"],"max_bytes":4096}),
        2048,
        1024,
    )
    .unwrap();
    assert_eq!(r["get"]["names"]["resolved_static"], 1, "{r}");
    assert!(r["text"].as_str().unwrap().contains("definition=requested"));
}
#[test]
fn fast_v3_paths_only_listing_is_bounded_ignored_rooted_and_never_reads_bodies() {
    let d = tempdir().unwrap();
    put(d.path(), ".ignore", "ignored\n");
    put(d.path(), "ignored/a.py", "hidden by policy\n");
    put(d.path(), ".hidden", "hidden\n");
    fs::create_dir(d.path().join("scope")).unwrap();
    fs::write(d.path().join("scope/binary.dat"), [0u8, 255]).unwrap();
    for i in 0..35 {
        put(d.path(), &format!("scope/file_{i:02}.txt"), "\0");
    }
    symlink("file_00.txt", d.path().join("scope/link")).unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let all = pages(&w, json!({"paths":["."],"max_bytes":512}));
    let mut found = BTreeSet::new();
    for page in &all {
        assert_eq!(page["get"]["listing"]["source_read"], false);
        let text = page["text"].as_str().unwrap();
        assert!(!text.contains("sha256=") && !text.contains("body_bytes="));
        for line in text.lines() {
            found.insert(
                serde_json::from_str::<String>(line.strip_prefix("path=").unwrap()).unwrap(),
            );
        }
    }
    assert_eq!(found.len(), 36);
    assert!(found.contains("scope/binary.dat"));
    assert!(!found.contains("scope/link"));
    let scoped = fast::run(
        &w,
        json!({"paths":[d.path().join("scope").to_str().unwrap()]}),
    )
    .unwrap();
    assert_eq!(scoped["get"]["listing"]["files"], 36);
    let mut next = json!({"paths":["."],"max_bytes":512,"cursor":all[0]["continuation"]});
    put(d.path(), "scope/new", "new");
    assert!(fast::run(&w, next.clone()).unwrap_err().contains("stale"));
    next["paths"] = json!(["../escape"]);
    assert!(fast::run(&w, next).is_err());
    assert!(fast::run(&w, json!({"paths":["scope/link"]})).is_err());
}
#[test]
fn fast_v3_reference_changes_invalidate_query_cursor_and_mutation_stays_hidden() {
    let d = tempdir().unwrap();
    put(d.path(), "api.py", "def target():\n    return 1\n");
    put(
        d.path(),
        "tests/test_api.py",
        "from api import target\ndef test_target():\n    return target()\n",
    );
    put(d.path(), "long.txt", &"x\n".repeat(5000));
    let w = Workspace::new(d.path()).unwrap();
    let mut args =
        json!({"queries":["target"],"files":[{"path":"long.txt","raw":true}],"max_bytes":8192});
    let first = fast::run(&w, args.clone()).unwrap();
    assert!(!first["continuation"].is_null());
    args["cursor"] = first["continuation"].clone();
    put(
        d.path(),
        "tests/test_api.py",
        "from api import target\ndef test_target():\n    return target()+1\n",
    );
    assert!(fast::run(&w, args).unwrap_err().contains("stale"));
    let catalog = catalog(Profile::Fast);
    assert_eq!(catalog["tools"].as_array().unwrap().len(), 1);
    assert_eq!(catalog["tools"][0]["name"], "code_get");
}

#[test]
fn fast_v3_class_and_method_queries_keep_exact_decorated_physical_spans() {
    let d = tempdir().unwrap();
    let source="BEFORE = 0\nclass Box:\n    @staticmethod\n    def run(value):\n        return value\nAFTER = 1\n";
    put(d.path(), "api.py", source);
    let w = Workspace::new(d.path()).unwrap();
    let all = pages(&w, json!({"queries":["Box","run"],"max_bytes":4096}));
    assert_eq!(all[0]["get"]["queries"]["declarations"]["expanded"], 2);
    let shown: Vec<_> = all
        .iter()
        .flat_map(|r| bodies(r["text"].as_str().unwrap()))
        .collect();
    assert!(shown
        .iter()
        .any(|b| b.label.contains("definition=Box.run kind=method")
            && b.text == "    @staticmethod\n    def run(value):\n        return value\n"));
    assert_literal_coverage(&all, "api.py", source, 0, 6);
}
