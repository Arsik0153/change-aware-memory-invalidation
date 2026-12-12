use super::*;
use std::{collections::BTreeMap, fs, os::unix::fs::symlink, path::Path};
use tempfile::tempdir;

fn put(root: &Path, path: &str, text: &str) {
    let path = root.join(path);
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    fs::write(path, text).unwrap();
}
/// Independently decode byte-framed evidence and compare every body to the physical fixture.
fn exact_bodies(root: &Path, text: &str) -> usize {
    let mut at = 0;
    let mut files = BTreeMap::<String, String>::new();
    let mut count = 0;
    while at < text.len() {
        let end = at + text[at..].find('\n').unwrap_or(text.len() - at);
        let line = &text[at..end];
        at = (end + 1).min(text.len());
        if line.starts_with('F') && line.contains(" path=") {
            let (id, rest) = line.split_once(" path=").unwrap();
            let (quoted, hash) = rest.rsplit_once(" sha256=").unwrap();
            let path: String = serde_json::from_str(quoted).unwrap();
            assert_eq!(
                workspace::digest(&fs::read(root.join(&path)).unwrap()),
                hash
            );
            files.insert(id.into(), path);
        }
        if !line.starts_with('B') || !line.contains(" body_bytes=") {
            continue;
        }
        let field = |key: &str| {
            line.split(key)
                .nth(1)
                .unwrap()
                .split_whitespace()
                .next()
                .unwrap()
        };
        let n: usize = field(" body_bytes=").parse().unwrap();
        let (start, end) = field(" bytes=").split_once("..").unwrap();
        let start: usize = start.parse().unwrap();
        let end: usize = end.parse().unwrap();
        if !line.contains(" source_in=") && !line.contains("source_omitted=true") {
            let file = line.split_whitespace().nth(1).unwrap();
            let source = fs::read(root.join(&files[file])).unwrap();
            assert_eq!(text[at..at + n].as_bytes(), &source[start..end], "{line}");
            assert_eq!(n, end - start);
            count += 1;
        }
        at += n;
    }
    count
}
fn all_pages(w: &Workspace, root: &Path, mut args: Value) -> (String, Value) {
    let mut output = String::new();
    let mut last = Value::Null;
    for _ in 0..100 {
        let result = fast::run(w, args.clone()).unwrap();
        let text = result["text"].as_str().unwrap();
        assert!(text.len() <= args["max_bytes"].as_u64().unwrap_or(16000) as usize);
        exact_bodies(root, text);
        output.push_str(text);
        let next = result["continuation"].clone();
        last = result;
        if next.is_null() {
            return (output, last);
        }
        args["cursor"] = next;
    }
    panic!("intent pagination did not terminate: {last}");
}

#[test]
fn intent_finds_exact_definitions_tests_and_static_support_from_description() {
    let d = tempdir().unwrap();
    let source = "@decorator\r\ndef expire_connection_records(records):\r\n    \"\"\"Expire connection records; café λ.\"\"\"\r\n    return [record for record in records if keep(record)]\r\n\r\ndef keep(record):\r\n    return record.active\r\n";
    put(d.path(), "connections.py", source);
    put(d.path(), "tests/test_connections.py", "from connections import expire_connection_records\ndef test_expire_connection_records():\n    assert expire_connection_records([]) == []\n");
    put(
        d.path(),
        "unrelated.py",
        "def unrelated():\n    return 'opaque'\n",
    );
    let w = Workspace::new(d.path()).unwrap();
    let (text, result) = all_pages(
        &w,
        d.path(),
        json!({"intent":"expire connection records","max_bytes":16000}),
    );
    assert!(
        text.contains(source.split("\r\n\r\n").next().unwrap()),
        "{text}"
    );
    assert!(text.contains("test_expire_connection_records"), "{text}");
    assert!(text.contains("complete=definition"), "{text}");
    assert_eq!(result["get"]["intent"]["ranking"], "lexical");
    assert_eq!(result["get"]["intent"]["status"], "candidates");
    assert!(!text.contains("unrelated.py"), "{text}");
}

#[test]
fn intent_unsupported_language_unicode_and_camel_features_remain_exact_windows() {
    let d = tempdir().unwrap();
    put(d.path(), "src/queue.js", "// physical header\r\nexport function drainPendingRecords() {\r\n  const очередь = 'готово';\r\n  return очередь;\r\n}\r\n");
    let w = Workspace::new(d.path()).unwrap();
    for description in ["drain pending records", "очередь"] {
        let (text, r) = all_pages(&w, d.path(), json!({"intent":description,"paths":["src"]}));
        assert!(text.contains("drainPendingRecords"), "{text}");
        assert!(text.contains("reason=unsupported_language"), "{text}");
        assert!(!text.contains("complete=definition"));
        assert_eq!(r["get"]["intent"]["fallbacks"]["unsupported_language"], 1);
    }
}

#[test]
fn intent_no_match_common_tiny_and_generous_unicode_inputs_are_explicit() {
    let d = tempdir().unwrap();
    for i in 0..8 {
        put(d.path(), &format!("f{i}.txt"), "the common content\n");
    }
    put(d.path(), "id.txt", "id = 7\n");
    let w = Workspace::new(d.path()).unwrap();
    let tiny = fast::run(&w, json!({"intent":"id"})).unwrap();
    assert!(tiny["text"].as_str().unwrap().contains("id = 7"));
    let common = fast::run(&w, json!({"intent":"the"})).unwrap();
    assert_eq!(common["get"]["intent"]["status"], "ambiguous");
    assert!(!common["text"].as_str().unwrap().contains("sha256="));
    for (description, status) in [("absentlexeme", "no_match"), ("?!", "unresolved")] {
        let r = fast::run(&w, json!({"intent":description})).unwrap();
        assert_eq!(r["get"]["intent"]["status"], status);
        assert!(!r["text"].as_str().unwrap().contains("sha256="));
    }
    let long = fast::run(&w, json!({"intent":"λ".repeat(4096)})).unwrap();
    assert_eq!(long["get"]["intent"]["selection_complete"], false);
    assert_eq!(long["get"]["intent"]["query_features_omitted"], 1);
    assert!(fast::run(&w, json!({"intent":"λ".repeat(4097)})).is_err());
    for extra in [
        json!({"names":["id"]}),
        json!({"queries":["id"]}),
        json!({"files":[{"path":"id.txt"}]}),
    ] {
        let mut args = extra;
        args["intent"] = json!("id");
        assert!(fast::run(&w, args).unwrap_err().contains("exclusive"));
    }
    assert!(fast::run(&w, json!({"intent":" "})).is_err());
    assert!(fast::run(&w, json!({"intent":"id","paths":["../outside"]})).is_err());
}

#[test]
fn intent_quota_zero_source_and_oversize_fallback_never_claim_complete_definition() {
    let d = tempdir().unwrap();
    put(
        d.path(),
        "large.py",
        &format!(
            "def buffer_records():\n{}    return records\n",
            "    # buffer records\n".repeat(80)
        ),
    );
    let w = Workspace::new(d.path()).unwrap();
    let r = fast::run_with_limits(&w, json!({"intent":"buffer records"}), 1024, 0).unwrap();
    assert_eq!(r["get"]["intent"]["scan_complete"], false);
    assert_eq!(r["get"]["intent"]["reason"], "scan_budget");
    assert_eq!(r["get"]["intent"]["status"], "unresolved");
    assert!(r["text"].as_str().unwrap().contains("selection_incomplete"));
    let (text, r) = all_pages(
        &w,
        d.path(),
        json!({"intent":"buffer records","max_bytes":512}),
    );
    assert!(text.contains("definition_complete=false"), "{text}");
    assert!(!text.contains("complete=definition"));
    assert!(
        r["get"]["intent"]["fallbacks"]["definition_budget"]
            .as_u64()
            .unwrap()
            > 0
    );
}

#[test]
fn intent_cursor_binds_negative_binary_creation_scopes_and_ranked_evidence() {
    let d = tempdir().unwrap();
    for i in 0..4 {
        put(d.path(),&format!("f{i}.py"),&format!("def pending_connection_{i}(records):\n    # pending connection records\n    return records\n"));
    }
    fs::write(d.path().join("binary"), b"\0ignored").unwrap();
    put(d.path(), "negative.txt", "unchanged unrelated words\n");
    let w = Workspace::new(d.path()).unwrap();
    let args = json!({"intent":"pending connection records","max_bytes":512});
    let first = fast::run(&w, args.clone()).unwrap();
    assert!(first["continuation"].is_string(), "{first}");
    assert_eq!(first["get"]["intent"]["scan_complete"], false);
    let mut next = args.clone();
    next["cursor"] = first["continuation"].clone();
    fs::write(d.path().join("binary"), b"\0changed").unwrap();
    assert!(fast::run(&w, next).unwrap_err().contains("stale"));
    let first = fast::run(&w, args.clone()).unwrap();
    let mut next = args.clone();
    next["cursor"] = first["continuation"].clone();
    put(d.path(), "negative.txt", "pending connection records\n");
    assert!(fast::run(&w, next).unwrap_err().contains("stale"));
    let first = fast::run(&w, args.clone()).unwrap();
    let mut next = args.clone();
    next["cursor"] = first["continuation"].clone();
    put(d.path(), "new.txt", "new irrelevant file\n");
    assert!(fast::run(&w, next).unwrap_err().contains("stale"));
    let mut next = args;
    next["cursor"] = json!("invalid");
    assert!(fast::run(&w, next).is_err());
}

#[test]
fn intent_discovery_guards_and_skipped_fingerprints_are_bounded_and_truthful() {
    let d = tempdir().unwrap();
    put(d.path(), ".gitignore", "ignored\n");
    put(d.path(), "ignored", "SECRET pending records\n");
    put(d.path(), ".hidden", "SECRET pending records\n");
    put(d.path(), "visible.js", "const pendingRecords = [];\n");
    symlink(d.path().join("visible.js"), d.path().join("link")).unwrap();
    fs::write(d.path().join("invalid"), [255u8]).unwrap();
    fs::File::create(d.path().join("oversize"))
        .unwrap()
        .set_len(workspace::MAX_FILE + 1)
        .unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let r = fast::run(&w, json!({"intent":"pending records"})).unwrap();
    let text = r["text"].as_str().unwrap();
    exact_bodies(d.path(), text);
    assert!(text.contains("visible.js"));
    assert!(!text.contains("SECRET"));
    assert!(!text.contains("path=\"link\""));
    assert_eq!(r["get"]["intent"]["skipped"]["counts"]["non_utf8"], 1);
    assert_eq!(
        r["get"]["intent"]["skipped"]["counts"]["oversize_or_nonregular"],
        1
    );
    assert_eq!(r["get"]["intent"]["selection_complete"], false);
    assert!(fast::run(&w, json!({"intent":"pending","paths":["link"]})).is_err());
}

#[test]
fn intent_parse_and_single_line_page_limits_are_visible_without_invented_source() {
    let d = tempdir().unwrap();
    put(
        d.path(),
        "broken.py",
        "def queue_records(:\n    return 'queue records'\n",
    );
    let w = Workspace::new(d.path()).unwrap();
    let r = fast::run(&w, json!({"intent":"queue records"})).unwrap();
    assert!(r["text"].as_str().unwrap().contains("reason=parse_error"));
    assert_eq!(r["get"]["intent"]["fallbacks"]["parse_error"], 1);
    put(
        d.path(),
        "huge.js",
        &format!("const queueRecords = '{}';\n", "x".repeat(2000)),
    );
    let r = fast::run(
        &w,
        json!({"intent":"queue records","paths":["huge.js"],"max_bytes":512}),
    )
    .unwrap();
    let text = r["text"].as_str().unwrap();
    assert!(
        text.contains("source_omitted=true") && text.contains("reason=line_budget"),
        "{text}"
    );
    assert!(!text.contains("complete=definition"));
    let r = fast::run_with_limits(&w, json!({"intent":"queue records"}), 0, 4096).unwrap();
    assert_eq!(r["get"]["intent"]["selection_complete"], false);
    assert_eq!(r["get"]["intent"]["fallbacks"]["candidate_read_budget"], 1);
    assert_eq!(r["get"]["intent"]["status"], "unresolved");
}

#[test]
fn intent_primary_input_budget_precedes_optional_modules_and_selection_caps_are_explicit() {
    let d = tempdir().unwrap();
    let source="def pending_records(records):\n    return helper(records)\ndef helper(records):\n    return records\n";
    put(d.path(), "api.py", source);
    let w = Workspace::new(d.path()).unwrap();
    let r =
        fast::run_with_limits(&w, json!({"intent":"pending records"}), source.len(), 4096).unwrap();
    assert!(r["text"].as_str().unwrap().contains("def pending_records"));
    assert_eq!(r["get"]["intent"]["references"]["seed_deferred"], 1, "{r}");
    for i in 0..10 {
        put(
            d.path(),
            &format!("extra{i}.py"),
            &format!("def marker_{i}():\n    return {i}\ndef another_{i}():\n    return {i}\n"),
        );
    }
    let description = (0..10)
        .map(|i| format!("marker{i}"))
        .collect::<Vec<_>>()
        .join(" ");
    let r = fast::run(&w, json!({"intent":description})).unwrap();
    assert!(
        r["get"]["intent"]["fallbacks"]["file_candidate_budget"]
            .as_u64()
            .unwrap()
            > 0,
        "{r}"
    );
    assert!(r["get"]["intent"]["candidates"].as_u64().unwrap() <= 8);
    assert_eq!(r["get"]["intent"]["selection_complete"], false);
    exact_bodies(d.path(), r["text"].as_str().unwrap());
}
