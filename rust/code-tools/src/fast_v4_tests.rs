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
    let mut remaining = None;
    for _ in 0..100 {
        let result = fast::run(w, args.clone()).unwrap();
        let text = result["text"].as_str().unwrap();
        assert!(text.len() <= args["max_bytes"].as_u64().unwrap_or(16000) as usize);
        exact_bodies(root, text);
        output.push_str(text);
        let next = result["continuation"].clone();
        let count = result["returned"].as_u64().unwrap();
        let deferred = result["details"]["deferred_results"].as_u64().unwrap();
        assert!(count > 0);
        assert_eq!(
            count + deferred,
            remaining.unwrap_or_else(|| result["total"].as_u64().unwrap())
        );
        assert_eq!(next.is_string(), deferred > 0);
        remaining = Some(deferred);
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

#[test]
fn intent_long_decorated_definition_keeps_identity_gap_and_alias_across_pages() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let header = "@wrap(\r\n    'λ',\r\n)\r\nasync def convert(\r\n    data,\r\n):\r\n";
    let window =
        "    a = 1\r\n    b = 2\r\n    # trim trailing empty columns\r\n    c = 3\r\n    d = 4\r\n";
    let prefix = "PREVIOUS = True\r\n";
    let definition = format!(
        "{header}{}{window}{}    return helper(data)\r\n",
        "    # padding\r\n".repeat(800),
        "    # after\r\n".repeat(5)
    );
    let source = format!("{prefix}{definition}def helper(x): return x\r\n");
    put(root, "records.py", &source);
    let test = "from records import convert as run\n@mark.asyncio\nasync def test_empty():\n    assert await run([]) == []\n";
    put(root, "tests/test_records.py", test);
    put(root, "other.py", "nothing = 1\n");
    let w = Workspace::new(root).unwrap();
    let args = json!({"intent":"trim trailing empty columns"});
    let first = fast::run(&w, args.clone()).unwrap();
    let text = first["text"].as_str().unwrap();
    let audit = &first["get"]["intent"];
    assert_eq!(audit["first_page"], "implementation_and_test", "{first}");
    assert_eq!(first["returned"], 2);
    assert_eq!(audit["fallbacks"]["definition_budget"], 1);
    assert!(
        text.contains("definition_complete=false full_lines=2..818"),
        "{text}"
    );
    assert!(text.contains(&format!(
        "full_bytes={}..{}",
        prefix.len(),
        prefix.len() + definition.len()
    )));
    assert!(
        text.contains("gap_lines=8..807") && text.contains("tail_omitted=813..818"),
        "{text}"
    );
    assert!(text.contains(header) && text.contains(window));
    assert!(text.contains("lines=2..7") && text.contains("lines=808..812"));
    assert!(!text.contains("padding") && !text.contains("PREVIOUS"));
    assert!(text.contains("relation=test_reference status=static_source from=test_empty to=convert runtime_verified=false"));
    assert!(
        text.contains("from records import convert as run") && text.contains("binding=from_import")
    );
    assert!(
        text.contains("@mark.asyncio\nasync def test_empty()") && text.contains("relation_anchor")
    );
    assert_eq!(text.matches("assert await run([])").count(), 1);
    assert!(!text.contains("source_omitted") && !text.contains("def helper"));
    exact_bodies(root, text);
    let mut next = args.clone();
    next["cursor"] = first["continuation"].clone();
    assert!(next["cursor"].is_string());
    let tail = fast::run(&w, next.clone()).unwrap();
    assert_eq!(tail["returned"], first["details"]["deferred_results"]);
    assert!(tail["continuation"].is_null());
    let rest = tail["text"].as_str().unwrap();
    assert!(rest.contains("def helper") && !rest.contains("def test_empty"));
    exact_bodies(root, rest);
    for (path, old, changed) in [
        ("other.py", "nothing = 1\n", "nothing = 2\n".to_owned()),
        (
            "records.py",
            source.as_str(),
            source.replacen("padding", "PADDING", 1),
        ),
        ("tests/test_records.py", test, test.replace("==", "!=")),
    ] {
        put(root, path, &changed);
        assert!(
            fast::run(&w, next.clone()).unwrap_err().contains("stale"),
            "{path}"
        );
        put(root, path, old);
    }
    assert_eq!(fast::run(&w, next).unwrap(), tail);
}

#[test]
fn intent_direct_test_outranks_early_callers_and_other_tests_before_charging() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    put(
        root,
        "store.py",
        "def discard(items):\n    # discard obsolete expired entries\n    return []\n",
    );
    let callers = (0..10)
        .map(|i| format!("def caller_{i}():\n    return apply([])\n"))
        .collect::<String>();
    put(
        root,
        "a.py",
        &format!("from store import discard as apply\n{callers}"),
    );
    put(
        root,
        "b.py",
        "from store import discard as apply\ndef test_other():\n    assert not apply([])\n",
    );
    put(root, "z.py", "from store import discard as apply\n@mark.parametrize('item', [1])\ndef test_expired(item):\n    assert not apply([item])\n");
    let w = Workspace::new(root).unwrap();
    let args = json!({"intent":"discard obsolete expired entries"});
    let first = fast::run(&w, args.clone()).unwrap();
    let text = first["text"].as_str().unwrap();
    assert_eq!(
        first["get"]["intent"]["first_page"], "implementation_and_test",
        "{first}"
    );
    assert!(
        text.contains("def test_expired") && text.contains("from store import discard as apply")
    );
    assert!(!text.contains("caller_") && !text.contains("test_other"));
    assert!(
        first["get"]["intent"]["references"]["omitted"]
            .as_u64()
            .unwrap()
            > 0
    );
    assert!(first["details"]["deferred_results"].as_u64().unwrap() > 0);
    let (all, last) = all_pages(&w, root, args);
    assert!(all.contains("relation=local_caller"));
    assert_eq!(all.matches("def test_expired").count(), 1);
    assert_eq!(last["details"]["deferred_results"], 0);
}

#[test]
fn intent_tied_implementations_do_not_hide_alternatives() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    for path in ["a.py", "b.py"] {
        put(root, path, "def renew_subscription():\n    return True\n");
    }
    put(
        root,
        "checks.py",
        "from a import renew_subscription as run\ndef test_ok(): assert run()\n",
    );
    let w = Workspace::new(root).unwrap();
    let result = fast::run(&w, json!({"intent":"renew subscription"})).unwrap();
    let text = result["text"].as_str().unwrap();
    assert_eq!(result["get"]["intent"]["ambiguous"], true, "{result}");
    assert_eq!(result["get"]["intent"]["first_page"], "ambiguous");
    assert_eq!(text.matches("def renew_subscription").count(), 2);
    assert!(text.contains("relation=test_reference"));
    assert!(result["continuation"].is_null());
    exact_bodies(root, text);
}

#[test]
fn intent_incomplete_and_dynamic_calls_do_not_trigger_pairing() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    put(
        root,
        "api.py",
        "def normalize(data):\n    # normalize repeated spaces\n    return data\n",
    );
    let w = Workspace::new(root).unwrap();
    for (source, expected) in [
        ("def use(): return 1\n", ""),
        (
            "def test_dynamic(obj): return obj.normalize('')\n",
            "relation=test_candidate status=dynamic_receiver_unresolved",
        ),
        (
            "from missing import normalize\ndef test_unresolved(): return normalize('')\n",
            "external_module_not_followed",
        ),
        (
            "from api import normalize\n@normalize('')\ndef test_header(): pass\n",
            "relation=test_reference",
        ),
    ] {
        put(root, "checks.py", source);
        let r = fast::run(&w, json!({"intent":"normalize repeated spaces"})).unwrap();
        assert_eq!(
            r["get"]["intent"]["first_page"], "no_direct_test_found",
            "{r}"
        );
        assert!(r.to_string().contains(expected), "{r}");
        assert!(r["continuation"].is_null());
        exact_bodies(root, r["text"].as_str().unwrap());
    }
}

#[test]
fn intent_test_requires_complete_support_and_reuses_primary_body() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    put(
        root,
        "api.py",
        "def decode_message(data):\n    # recover damaged message headers\n    return data\n",
    );
    let body = format!(
        "@mark.example\ndef test_recover_damaged_message_headers():\n{}    assert decode_message('x') == 'x'\n",
        "    # filler\n".repeat(330)
    );
    put(
        root,
        "checks.py",
        &format!("from api import decode_message\n{body}"),
    );
    let w = Workspace::new(root).unwrap();
    let args = json!({"intent":"recover damaged message headers"});
    let page = fast::run(&w, args.clone()).unwrap();
    let text = page["text"].as_str().unwrap();
    assert_eq!(
        page["get"]["intent"]["first_page"], "implementation_and_test",
        "{}",
        page["get"]
    );
    assert!(
        text.contains("primary=true")
            && text.contains(&body)
            && text.contains("binding=from_import")
    );
    assert_eq!(
        text.matches("def test_recover_damaged_message_headers")
            .count(),
        1
    );
    assert_eq!(page["total"], 2);
    exact_bodies(root, text);
    let mut tiny = args;
    tiny["max_bytes"] = json!(2400);
    let (output, last) = all_pages(&w, root, tiny);
    assert_eq!(last["get"]["intent"]["first_page"], "test_budget", "{last}");
    assert!(output.contains("definition_complete=false"));
    assert!(
        last["get"]["intent"]["references"]["clipped"]
            .as_u64()
            .unwrap()
            > 0
            || last["get"]["intent"]["references"]["omitted"]
                .as_u64()
                .unwrap()
                > 0
    );
}

#[test]
fn intent_uses_next_complete_direct_test_when_stronger_link_exceeds_support() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    put(
        root,
        "codec.py",
        "def decode(data):\n    # recover damaged message headers\n    return data\n",
    );
    put(root,"checks.py",&format!("from codec import decode as read\ndef test_damaged():\n{}    assert read('x')\ndef test_basic():\n    assert read('ok')\n", "    # filler\n".repeat(400)));
    let w = Workspace::new(root).unwrap();
    let first = fast::run(&w, json!({"intent":"recover damaged message headers"})).unwrap();
    let text = first["text"].as_str().unwrap();
    assert_eq!(
        first["get"]["intent"]["first_page"],
        "implementation_and_test"
    );
    assert_eq!(
        first["get"]["intent"]["references"]["unresolved"]["test_support_budget"],
        1
    );
    assert!(text.contains("def test_basic") && !text.contains("def test_damaged"));
    assert!(text.contains("from codec import decode as read") && !text.contains("source_omitted"));
    exact_bodies(root, text);
}

#[test]
fn intent_only_leader_can_pair_and_limited_reverse_scan_stays_visible() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let source = "def apply(data):\n    # split compound addresses\n    return helper(data)\ndef helper(data): return data\n";
    let test = "from api import helper\ndef test_helper(): assert helper('x')\n";
    put(root, "api.py", source);
    put(root, "checks.py", test);
    let w = Workspace::new(root).unwrap();
    let args = json!({"intent":"split compound addresses"});
    let normal = fast::run(&w, args.clone()).unwrap();
    assert_eq!(
        normal["get"]["intent"]["first_page"],
        "no_direct_test_found"
    );
    assert!(normal["text"]
        .as_str()
        .unwrap()
        .contains("from=test_helper to=helper"));
    let limited = fast::run_with_limits(&w, args, 8192, source.len() * 2 + test.len()).unwrap();
    let audit = &limited["get"]["intent"];
    assert_eq!(audit["scan_complete"], true);
    assert_eq!(audit["references"]["scan_complete"], false);
    assert_eq!(audit["references"]["unresolved"]["scan_byte_budget"], 1);
    assert!(limited["continuation"].is_null());
}

#[test]
fn intent_oversized_matching_line_keeps_header_but_prevents_pair() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let source = format!("@trace\ndef render():\n    a = 1\n    b = 2\n    c = 3\n    return 'remove duplicate indentation {}'\n", "x".repeat(5000));
    put(root, "api.py", &source);
    put(
        root,
        "checks.py",
        "from api import render\ndef test_output(): assert render()\n",
    );
    let w = Workspace::new(root).unwrap();
    let page = fast::run(
        &w,
        json!({"intent":"remove duplicate indentation","max_bytes":4096}),
    )
    .unwrap();
    let text = page["text"].as_str().unwrap();
    assert_eq!(
        page["get"]["intent"]["first_page"],
        "no_usable_leading_definition"
    );
    assert_eq!(page["get"]["intent"]["fallbacks"]["line_budget"], 1);
    assert!(text.contains("@trace\ndef render():") && text.contains("gap_lines=3..5"));
    assert!(text.contains("source_omitted=true") && text.contains("lines=6..6"));
    assert!(text.contains("relation=test_reference"));
    exact_bodies(root, text);
}

#[test]
fn intent_body_call_supersedes_header_call_without_repeating_the_test() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    put(
        root,
        "api.py",
        "def wrap(value):\n    # preserve regional formatting\n    return value\n",
    );
    put(
        root,
        "checks.py",
        "from api import wrap\n@wrap('a')\ndef test_body():\n    assert wrap(1) == 1\n",
    );
    let w = Workspace::new(root).unwrap();
    let page = fast::run(&w, json!({"intent":"preserve regional formatting"})).unwrap();
    let text = page["text"].as_str().unwrap();
    assert_eq!(
        page["get"]["intent"]["first_page"],
        "implementation_and_test"
    );
    assert!(page["continuation"].is_null());
    assert!(text
        .lines()
        .any(|line| line.contains("relation_anchor") && line.contains("lines=4..4")));
    exact_bodies(root, text);
}

#[test]
fn intent_minimum_page_preserves_the_hit_and_exact_omitted_line() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let path = format!("{}ab.py", "abcdefghijklmnopqrs/".repeat(10));
    let source = format!("def f():\n    return \"saffron {}\"\n", "x".repeat(993));
    let primary = "def saffron(): return True\n";
    put(root, "a.py", primary);
    put(root, &path, &source);
    let w = Workspace::new(root).unwrap();
    let args = json!({"intent":"saffron","max_bytes":512});
    let first = fast::run(&w, args.clone()).unwrap();
    assert!(first["text"].as_str().unwrap().contains(primary));
    assert_eq!(first["details"]["deferred_results"], 1);
    assert_eq!(first["get"]["intent"]["candidates"], 2);
    assert_eq!(first["get"]["intent"]["selection_complete"], false);
    assert_eq!(first["get"]["intent"]["fallbacks"]["line_budget"], 1);
    let (_, last) = all_pages(&w, root, args);
    let text = last["text"].as_str().unwrap();
    assert!(text.contains(&format!(
        "path={} sha256={}",
        json!(path),
        workspace::digest(source.as_bytes())
    )));
    assert!(text.contains("definition_complete=false full_lines=1..2 full_bytes=0..1024"));
    assert!(text.contains("bytes=9..1024 lines=2..2 complete=false"));
    assert!(text.contains("body_bytes=0 source_omitted=true reason=line_budget"));
    assert_eq!(last["returned"], 1);
    assert!(last["continuation"].is_null());
}

#[test]
fn intent_excludes_impossible_metadata_without_losing_snapshot_or_inventing_pages() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let path = format!("{}ab.py", "abcdefghijklmnopqrs/".repeat(30));
    let source = "def saffron(): return True\n";
    put(root, &path, source);
    let w = Workspace::new(root).unwrap();
    let args = json!({"intent":"saffron","max_bytes":512});
    // The impossible path sorts first. It must not consume any of the four slots.
    for n in 0..=4 {
        if n > 0 {
            put(
                root,
                &format!("{}a.py", "subfolder/".repeat(10 + n)),
                source,
            );
        }
        let first = fast::run(&w, args.clone()).unwrap();
        let audit = &first["get"]["intent"];
        assert_eq!(audit["candidates"], n);
        assert_eq!(audit["filtered_candidates"], 1);
        assert_eq!(audit["fallbacks"]["metadata_budget"], 1);
        assert_eq!(audit["selection_complete"], false);
        assert_eq!(audit["scan_complete"], true);
        let (output, _) = all_pages(&w, root, args.clone());
        assert_eq!(output.matches(source).count(), n);
        assert!(!output.contains(&path));
        if n == 0 {
            assert_eq!(audit["status"], "unresolved");
            assert!(output.contains("selection_incomplete"));
        }
        if n < 2 {
            assert!(first["continuation"].is_null());
        } else if n == 4 {
            assert_eq!(first["details"]["deferred_results"], 3);
            let mut next = args.clone();
            next["cursor"] = first["continuation"].clone();
            put(root, &path, "def saffron(): return None\n");
            assert!(fast::run(&w, next).unwrap_err().contains("stale"));
        }
    }
}

#[test]
fn intent_unparsed_omission_needs_its_exact_metadata_budget() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let path = format!("{}notes.txt", "subfolder/".repeat(35));
    put(root, &path, &format!("saffron {}\n", "z".repeat(2048)));
    let w = Workspace::new(root).unwrap();
    let mut args = json!({"intent":"saffron","max_bytes":1024});
    let (record, _) = all_pages(&w, root, args.clone());
    assert!(record.contains("source_omitted=true reason=line_budget"));
    assert!(record.len() > 512);
    args["max_bytes"] = json!(record.len());
    assert_eq!(all_pages(&w, root, args.clone()).0, record);
    args["max_bytes"] = json!(record.len() - 1);
    let (_, short) = all_pages(&w, root, args);
    assert_eq!(short["get"]["intent"]["fallbacks"]["metadata_budget"], 1);
    assert_eq!(short["get"]["intent"]["selection_complete"], false);
    assert_eq!(short["get"]["intent"]["candidates"], 0);
    assert!(short["continuation"].is_null());
}

#[test]
fn intent_pair_keeps_both_test_edges_with_one_complete_body_across_pages() {
    for test in [
        "def test_ok():\n    assert convert()\n    assert helper()\n",
        "def test_ok(): assert convert() and helper()\n",
    ] {
        let dir = tempdir().unwrap();
        let root = dir.path();
        let source = format!("def helper():\n    return True\n\ndef convert():\n    # preserve regional formatting\n    return helper()\n\n{test}");
        put(root, "api.py", &source);
        let w = Workspace::new(root).unwrap();
        let args = json!({"intent":"preserve regional formatting"});
        let first = fast::run(&w, args.clone()).unwrap();
        assert_eq!(
            first["get"]["intent"]["first_page"],
            "implementation_and_test"
        );
        assert!(first["text"].as_str().unwrap().contains(test));
        assert!(first["continuation"].is_string());
        let (all, last) = all_pages(&w, root, args);
        assert_eq!(all.matches(test).count(), 1);
        for to in ["convert", "helper"] {
            let edge = format!("relation=test_reference status=static_source from=test_ok to={to} runtime_verified=false");
            assert_eq!(all.lines().filter(|line| *line == edge).count(), 1, "{all}");
        }
        let tail = last["text"].as_str().unwrap();
        assert!(tail.contains("from=test_ok to=helper"));
        assert!(tail.contains("source_omitted=true reason=paired_test"));
        assert!(tail.contains("relation_anchor"));
        if test.lines().count() > 1 {
            assert!(tail.contains("    assert helper()\n"));
        }
    }
}

#[test]
fn intent_shared_binding_does_not_hide_direct_calls_or_promote_indirect_ones() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let w = Workspace::new(root).unwrap();
    for (call, expected) in [
        ("convert()", "implementation_and_test"),
        ("helper()", "no_direct_test_found"),
    ] {
        let test = format!("def test_ok():\n    assert {call} is state.__class__\n");
        let source = format!("state = object()\n\ndef convert():\n    # preserve regional formatting\n    return state.__class__\n\ndef helper(): return convert()\n\n{test}");
        put(root, "api.py", &source);
        let (all, last) = all_pages(&w, root, json!({"intent":"preserve regional formatting"}));
        assert_eq!(last["get"]["intent"]["first_page"], expected, "{all}");
        assert!(
            all.contains("relation=shared_binding status=source_name_only from=convert to=test_ok")
        );
        assert_eq!(
            all.contains("relation=test_reference status=static_source from=test_ok to=convert "),
            call == "convert()"
        );
        assert_eq!(all.matches(&test).count(), 1);
    }
}

#[test]
fn intent_exact_pair_budget_and_one_byte_short_use_actual_window_coverage() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let prefix = "PREVIOUS = True\n";
    let definition = format!(
        "def convert(): return 'preserve regional formatting {}'\n",
        "x".repeat(11000)
    );
    let test = "def test_ok(): assert convert()\n";
    put(root, "api.py", &format!("{prefix}{definition}{test}"));
    let w = Workspace::new(root).unwrap();
    let mut args = json!({"intent":"preserve regional formatting"});
    let first = fast::run(&w, args.clone()).unwrap();
    let text = first["text"].as_str().unwrap();
    assert!(text.contains(&format!(
        "definition_complete=true full_lines=2..2 full_bytes={}..{}",
        prefix.len(),
        prefix.len() + definition.len()
    )));
    assert!(text.contains(&format!("{prefix}{definition}")));
    assert!(text.contains(test));
    args["max_bytes"] = json!(text.len());
    let (exact, page) = all_pages(&w, root, args.clone());
    assert_eq!(
        page["get"]["intent"]["first_page"],
        "implementation_and_test"
    );
    assert_eq!(exact, text);
    args["max_bytes"] = json!(text.len() - 1);
    let (short, last) = all_pages(&w, root, args);
    let audit = &last["get"]["intent"];
    assert_eq!(audit["first_page"], "test_budget");
    assert_eq!(audit["references"]["unresolved"]["test_page_budget"], 1);
    assert!(short.contains(&definition) && short.contains(test));
    assert!(!short.contains("source_omitted=true"));
}
