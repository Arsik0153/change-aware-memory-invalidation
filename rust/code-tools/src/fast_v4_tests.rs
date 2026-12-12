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
    let mut bodies = BTreeMap::<&str, (&str, usize, usize)>::new();
    let mut aliases = Vec::new();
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
        let alias =
            line.starts_with('F') && !line.contains(" path=") && line.contains(" source_in=");
        if !alias && (!line.starts_with('B') || !line.contains(" body_bytes=")) {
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

        let (start, end) = field(" bytes=").split_once("..").unwrap();
        let start: usize = start.parse().unwrap();
        let end: usize = end.parse().unwrap();
        let id = line.split_whitespace().next().unwrap();
        if alias {
            aliases.push((field(" source_in="), id, start, end));
            continue;
        }
        let n: usize = field(" body_bytes=").parse().unwrap();
        if !line.contains(" source_in=") && !line.contains("source_omitted=true") {
            let file = line.split_whitespace().nth(1).unwrap();
            let source = fs::read(root.join(&files[file])).unwrap();
            assert_eq!(text[at..at + n].as_bytes(), &source[start..end], "{line}");
            assert_eq!(n, end - start);
            for &(other, a, b) in bodies.values() {
                assert!(
                    other != file || start >= b || end <= a,
                    "repeated bytes: {line}"
                );
            }
            assert!(bodies.insert(id, (file, start, end)).is_none());
            count += 1;
        }
        at += n;
    }
    for (id, file, start, end) in aliases {
        let (actual, a, b) = bodies[id];
        assert_eq!(actual, file);
        assert!(a <= start && end <= b);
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

#[test]
fn intent_balances_repeated_matches_with_implementation_and_test_in_one_page() {
    let d = tempdir().unwrap();
    let implementation =
        "def fold_blank_rows(items):\n    return [item for item in items if item.strip()]\n";
    let tests = (0..12).map(|i|format!("def test_fold_blank_rows_{i}():\n    assert fold_blank_rows([' ', '{i}']) == ['{i}']\n")).collect::<String>();
    put(d.path(), "formatting.py", implementation);
    put(
        d.path(),
        "checks.py",
        &format!("from formatting import fold_blank_rows\n{tests}"),
    );
    let w = Workspace::new(d.path()).unwrap();
    let page = fast::run(&w, json!({"intent":"how are blank rows folded?"})).unwrap();
    let text = page["text"].as_str().unwrap();
    exact_bodies(d.path(), text);
    assert!(text.contains(implementation), "{text}");
    assert!(text.contains("def test_fold_blank_rows_"), "{text}");
    assert!(
        text.contains("from formatting import fold_blank_rows"),
        "{text}"
    );
    assert_eq!(text.matches(implementation).count(), 1);
    assert_eq!(
        text.matches("from formatting import fold_blank_rows")
            .count(),
        1
    );
    let audit = &page["get"]["intent"];
    assert_eq!(audit["selection_complete"], false);
    assert!(audit["fallbacks"]["per_file_budget"].as_u64().unwrap() >= 9);
    assert!(audit["candidates"].as_u64().unwrap() <= 4);
    assert!(audit["references"]["deferred"].as_u64().unwrap() > 0);
}

#[test]
fn intent_caller_budget_survives_helper_fanout_and_records_static_limits() {
    let d = tempdir().unwrap();
    let helpers = (0..12)
        .map(|i| format!("def stage_{i}():\n    return {i}\n"))
        .collect::<String>();
    let calls = (0..12)
        .map(|i| format!("    stage_{i}()\n"))
        .collect::<String>();
    put(
        d.path(),
        "paint.py",
        &format!("{helpers}def blend_pigments():\n{calls}"),
    );
    let caller = "def check():\n    assert mix() is None\n";
    put(
        d.path(),
        "client.py",
        &format!("from paint import blend_pigments as mix\n{caller}"),
    );
    let w = Workspace::new(d.path()).unwrap();
    let page = fast::run(&w, json!({"intent":"blending pigments"})).unwrap();
    let text = page["text"].as_str().unwrap();
    exact_bodies(d.path(), text);
    assert!(text.contains(&calls) && text.contains(caller), "{text}");
    assert!(
        text.contains("relation=local_caller") && text.contains("binding=from"),
        "{text}"
    );
    let refs = &page["get"]["intent"]["references"];
    assert_eq!(refs["exhaustive"], false);
    assert!(
        refs["unresolved"]["related_evidence_budget"]
            .as_u64()
            .unwrap()
            > 0
    );
}

#[test]
fn intent_unparsed_paragraph_keeps_tail_and_stops_before_next_section() {
    let d = tempdir().unwrap();
    let source="export function packTiles(items) {\r\n  const out = [];\r\n  for (const tile of items) {\r\n    out.push(tile);\r\n  }\r\n  return out;\r\n}\r\n";
    put(
        d.path(),
        "main.js",
        &format!("{source}\r\nconst unrelated = 1;\r\n"),
    );
    let w = Workspace::new(d.path()).unwrap();
    let result = fast::run(&w, json!({"intent":"packing tiles"})).unwrap();
    let text = result["text"].as_str().unwrap();
    assert_eq!(exact_bodies(d.path(), text), 1);
    assert!(text.contains(source), "{text}");
    assert!(!text.contains("unrelated") && !text.contains("complete=definition"));
    assert!(text.contains("complete=range") && text.contains("reason=unsupported_language"));
}

#[test]
fn overlapping_explicit_reads_preserve_each_index_and_one_physical_copy() {
    let d = tempdir().unwrap();
    let source = "red\r\n青\r\nλ\r\ngreen\r\nblack";
    put(d.path(), "colors", source);
    let w = Workspace::new(d.path()).unwrap();
    let page=fast::run(&w,json!({"files":[{"path":"colors","start_line":3,"end_line":5},{"path":"colors","end_line":3},{"path":"colors","start_line":2,"end_line":4}]})).unwrap();
    let text = page["text"].as_str().unwrap();
    assert_eq!(exact_bodies(d.path(), text), 1);
    assert_eq!(text.matches(source).count(), 1);
    for marker in [
        "file=0",
        "file=1",
        "file=2",
        "lines=3..5",
        "lines=1..3",
        "lines=2..4",
        "complete=file",
        "eof=1",
    ] {
        assert!(text.contains(marker), "{marker} missing: {text}");
    }
    assert_eq!(text.matches("source_in=").count(), 3);
    assert!(page["continuation"].is_null());
}

#[test]
fn fast_cursor_rejects_offset_edit_and_cross_selector_replay() {
    let d = tempdir().unwrap();
    put(d.path(), "input", &"αβγ\n".repeat(300));
    let w = Workspace::new(d.path()).unwrap();
    let mut args = json!({"files":[{"path":"input","raw":true}],"max_bytes":512});
    let first = fast::run(&w, args.clone()).unwrap();
    let cursor = first["continuation"].as_str().unwrap();
    args["cursor"] = json!(format!("{}:0", cursor.split_once(':').unwrap().0));
    assert!(fast::run(&w, args).unwrap_err().contains("mismatched"));
    assert!(
        fast::run(&w, json!({"paths":["."],"max_bytes":512,"cursor":cursor}))
            .unwrap_err()
            .contains("mismatched")
    );
}
