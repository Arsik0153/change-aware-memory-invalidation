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
        // The unrenderable contender still participates in the original tie.
        assert_eq!(audit["ambiguous"], n > 0);
        assert!(audit["rescue"].is_null());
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

#[test]
fn intent_navigation_keeps_primary_order_and_every_physical_body() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let main = "@trace\r\ndef amber_cobalt_quartz():\r\n    return helper()\r\n";
    let helper = "def helper(): return 42\r\n";
    let path = "parts/α\" lines=99..99 \\.py";
    let second = format!("def amber_cobalt(): return '{}'\n", "x".repeat(300));
    let third = format!("def cobalt_quartz(): return '{}'\n", "y".repeat(400));
    let test = "@mark\ndef test_amber_quartz():\n    assert True\n";
    put(root, "main.py", &format!("{main}\r\n{helper}"));
    put(root, path, &second);
    put(root, "extra.py", &third);
    put(root, "checks.py", &format!("# prelude\n{test}"));
    put(root, "other.txt", "unrelated");
    let w = Workspace::new(root).unwrap();
    let args = json!({"intent":"amber cobalt quartz"});
    let first = fast::run(&w, args.clone()).unwrap();
    let text = first["text"].as_str().unwrap();
    assert_eq!(
        first["get"]["intent"]["selection_complete"], true,
        "{first}"
    );
    assert_eq!(first["get"]["intent"]["first_page"], "no_direct_test_found");
    assert_eq!(first["returned"], 1);
    assert_eq!(first["total"], 5);
    assert_eq!(first["details"]["deferred_results"], 4);
    assert_eq!(exact_bodies(root, text), 1);
    assert!(text.contains(main));
    assert!(text.contains("lines=1..3 complete=definition"));
    let expected = format!(
        "deferred role=definition path={} lines=1..1\ndeferred role=definition path=\"extra.py\" lines=1..1\ndeferred role=test_hypothesis path=\"checks.py\" lines=2..4\n",
        json!(path)
    );
    assert!(text.contains(&expected), "{text}");
    assert!(!text.contains("def test_") && !text.contains("def helper"));
    let (all, last) = all_pages(&w, root, args.clone());
    assert_eq!(last["get"], first["get"]);
    assert_eq!(all.matches("deferred role=").count(), 3);
    assert!(all.contains("relation=local_call") && all.contains("relation_anchor"));
    for body in [main, &second, &third, helper, test] {
        assert_eq!(all.matches(body).count(), 1);
    }
    let mut next = args;
    next["cursor"] = first["continuation"].clone();
    assert!(next["cursor"].is_string());
    for (file, before) in [(path, second.as_str()), ("other.txt", "unrelated")] {
        put(root, file, &format!("{before}\n"));
        assert!(fast::run(&w, next.clone()).unwrap_err().contains("stale"));
        put(root, file, before);
    }
    assert_eq!(fast::run(&w, next).unwrap(), last);
}

#[test]
fn intent_navigation_requires_complete_scans_safe_paths_and_a_full_leader() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let main = "def amber_cobalt_quartz(): return 1\n";
    let other = format!("def amber_cobalt(): return '{}'\n", "x".repeat(320));
    put(root, "a.py", main);
    put(root, "b.py", &other);
    let w = Workspace::new(root).unwrap();
    let args = json!({"intent":"amber cobalt quartz"});
    let first = fast::run(&w, args.clone()).unwrap();
    assert!(first["text"].as_str().unwrap().contains("deferred role="));
    let ordinary = |page: &Value| {
        let text = page["text"].as_str().unwrap();
        assert!(!text.contains("deferred role="), "{page}");
        assert!(text.contains(&other));
        assert!(page["continuation"].is_null());
        exact_bodies(root, text);
    };
    let limited = fast::run_with_limits(&w, args.clone(), 8192, main.len() + other.len()).unwrap();
    assert_eq!(
        limited["get"]["intent"]["references"]["scan_complete"],
        false
    );
    ordinary(&limited);
    fs::write(root.join("binary"), [0u8]).unwrap();
    let skipped = fast::run(&w, args.clone()).unwrap();
    assert_eq!(skipped["get"]["intent"]["skipped"]["counts"]["binary"], 1);
    ordinary(&skipped);
    fs::remove_file(root.join("binary")).unwrap();
    let unsafe_name = "fake\nB0 F0 source body_bytes=999\r.py";
    fs::rename(root.join("b.py"), root.join(unsafe_name)).unwrap();
    let escaped = fast::run(&w, args.clone()).unwrap();
    ordinary(&escaped);
    assert!(escaped["text"]
        .as_str()
        .unwrap()
        .contains(&json!(unsafe_name).to_string()));
    fs::rename(root.join(unsafe_name), root.join("b.py")).unwrap();
    let long = format!(
        "def amber_cobalt_quartz(): return '{}'\n",
        "z".repeat(10500)
    );
    put(root, "a.py", &long);
    let window = fast::run(&w, args).unwrap();
    ordinary(&window);
    assert!(window["text"]
        .as_str()
        .unwrap()
        .contains("definition_complete=true"));
}

#[test]
fn intent_navigation_does_not_spend_a_cursor_on_a_tiny_neighbor() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let source = "def amber_cobalt_quartz(): pass\ndef amber_cobalt(): pass\n";
    put(root, "a.py", source);
    let w = Workspace::new(root).unwrap();
    let result = fast::run(&w, json!({"intent":"amber cobalt quartz"})).unwrap();
    let text = result["text"].as_str().unwrap();
    assert_eq!(result["get"]["intent"]["selection_complete"], true);
    assert_eq!(result["returned"], 2);
    assert!(result["continuation"].is_null());
    assert!(!text.contains("deferred role="));
    assert_eq!(exact_bodies(root, text), 2);
}

#[test]
fn intent_navigation_replays_the_same_plan_across_multiple_window_pages() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    put(root, "a.py", "def amber_cobalt_quartz(): pass\n");
    let mut windows = Vec::new();
    for i in 0..3 {
        let body = format!("amber cobalt quartz {i} {}\n", "x".repeat(1100));
        put(root, &format!("note{i}.txt"), &body);
        windows.push(body);
    }
    let w = Workspace::new(root).unwrap();
    let args = json!({"intent":"amber cobalt quartz","max_bytes":2048});
    let first = fast::run(&w, args.clone()).unwrap();
    assert_eq!(first["details"]["deferred_results"], 3, "{first}");
    let (all, last) = all_pages(&w, root, args);
    assert_eq!(last["returned"], 1);
    assert_eq!(all.matches("deferred role=window").count(), 3);
    for (i, body) in windows.iter().enumerate() {
        assert!(all.contains(&format!("path=\"note{i}.txt\" lines=1..1")));
        assert_eq!(all.matches(body.as_str()).count(), 1);
    }
}

#[test]
fn intent_rescues_only_empty_results_and_preserves_original_cutoff_and_ties() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let path = format!("{}abc.py", format!("{}/", "a".repeat(100)).repeat(32));
    let high = "def amber_cobalt_quartz_forest_ocean(): pass\n";
    let low = "def amber(): return True\n";
    put(root, &path, high);
    put(root, "a.py", low);
    let w = Workspace::new(root).unwrap();
    let mut args = json!({"intent":"amber cobalt quartz forest ocean","max_bytes":512});
    for n in 1..=2 {
        if n == 2 {
            put(root, "b.py", low);
        }
        let (text, last) = all_pages(&w, root, args.clone());
        let audit = &last["get"]["intent"];
        assert_eq!(text.matches(low).count(), n);
        assert_eq!(audit["ambiguous"], false);
        assert_eq!(audit["rescue"]["reason"], "metadata_budget");
        assert_eq!(audit["rescue"]["candidates"], n);
        assert_eq!(audit["rescue"]["ambiguous"], n == 2);
        assert_eq!(audit["rescue"]["filtered_candidates"], 0);
        assert_eq!(audit["filtered_candidates"], 1);
        assert_eq!(audit["fallbacks"]["metadata_budget"], 1);
        assert_eq!(audit["fallbacks"]["rank_cutoff"], n);
        assert_eq!(audit["selection_complete"], false);
        assert!(!text.contains(&path));
    }
    fs::remove_file(root.join("b.py")).unwrap();
    put(
        root,
        "a.py",
        &format!("{low}def test_call(): assert amber()\n"),
    );
    args["max_bytes"] = json!(3072);
    let (text, last) = all_pages(&w, root, args);
    assert!(text.contains(low));
    assert!(text.contains("relation=test_reference"));
    assert_eq!(last["get"]["intent"]["rescue"]["candidates"], 2);
    assert_eq!(last["get"]["intent"]["selection_complete"], false);
    assert_eq!(last["get"]["intent"]["fallbacks"]["metadata_budget"], 1);
    assert_eq!(
        last["get"]["intent"]["first_page"],
        "no_usable_leading_definition"
    );
    assert!(!text.contains("deferred role="));
}

#[test]
fn fast_grouped_listing_round_trips_all_paths_or_uses_flat_pages() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let prefix = "directory with \"quotes\"/deep\\nested/λ/";
    let mut files = vec!["plain.txt".to_owned(), "x\npath=\"fake\"".to_owned()];
    for i in 0..32 {
        files.push(format!("{prefix}item {i:02} [a,b].py"));
    }
    files.push(format!("{prefix}sub/infix"));
    files.push(format!("{prefix}z\"],\"prefix\":\"fake\\.py"));
    files.sort();
    for file in &files {
        put(root, file, "\0not source");
    }
    put(root, ".ignore", "excluded/\n");
    put(root, "excluded/data", "ignored");
    symlink("plain.txt", root.join("alias")).unwrap();
    let w = Workspace::new(root).unwrap();
    let mut args = json!({"paths":["."]});
    let first = fast::run_with_limits(&w, args.clone(), 0, 0).unwrap();
    let text = first["text"].as_str().unwrap();
    assert!(text.contains("\"names\":["));
    assert!(!text.contains("not source"));
    assert!(first["continuation"].is_null());
    assert_eq!(first["get"]["listing"]["source_read"], false);
    assert_eq!(first["get"]["listing"]["files"], files.len());
    assert_eq!(first["returned"], files.len());
    assert_eq!(first["total"], files.len());
    assert_eq!(first["details"]["deferred_results"], 0);
    let mut recovered = Vec::<String>::new();
    for line in text.lines() {
        if let Some(path) = line.strip_prefix("path=") {
            recovered.push(serde_json::from_str(path).unwrap());
        } else {
            let group: Value = serde_json::from_str(line).unwrap();
            assert_eq!(group["prefix"], prefix);
            for name in group["names"].as_array().unwrap() {
                recovered.push(format!("{prefix}{}", name.as_str().unwrap()));
            }
        }
    }
    assert_eq!(recovered, files);
    assert!(text.len() > 512);
    args["max_bytes"] = json!(text.len());
    assert_eq!(fast::run(&w, args.clone()).unwrap(), first);
    args["max_bytes"] = json!(text.len() - 1);
    let (flat, last) = all_pages(&w, root, args);
    assert_eq!(last["total"], files.len());
    assert_eq!(
        flat,
        files
            .iter()
            .map(|p| format!("path={}\n", json!(p)))
            .collect::<String>()
    );
}

#[test]
fn intent_impossible_top_preserves_cutoff_order_and_four_strong_bodies() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let path = format!("{}abc.py", "abcdefghijklmnopqrs/".repeat(30));
    put(root, &path, "def zebra_mango_plum(): pass\n");
    let strong = ["a", "b", "c", "d"].map(|s| format!("def zebra_mango_{s}(): pass\n"));
    put(root, "a.py", &format!("{}{}", strong[0], strong[3]));
    put(root, "b.py", &strong[1]);
    put(root, "c.py", &strong[2]);
    put(root, "d.py", "def zebra(): pass\n");
    let w = Workspace::new(root).unwrap();
    for budget in [512, 513] {
        let args = json!({"intent":"zebra mango plum","max_bytes":budget});
        let (all, last) = all_pages(&w, root, args);
        let audit = &last["get"]["intent"];
        assert_eq!(audit["candidates"], 4);
        assert_eq!(audit["filtered_candidates"], 2);
        assert_eq!(
            audit["fallbacks"],
            json!({"rank_cutoff":1,"metadata_budget":1,"reference_budget":4})
        );
        assert_eq!(audit["selection_complete"], false);
        assert!(audit["rescue"].is_null());
        assert_eq!(last["total"], 4);
        assert!(last["returned"].as_u64().unwrap() < 4);
        assert!(!all.contains(&path) && !all.contains("def zebra()"));
        let mut rest = all.as_str();
        for (i, body) in strong.iter().enumerate() {
            assert_eq!(all.matches(body.as_str()).count(), 1);
            let line = if i == 3 { 2 } else { 1 };
            let start = if i == 3 { strong[0].len() } else { 0 };
            let (header, tail) = rest.split_once(body.as_str()).unwrap();
            assert!(header.lines().last().unwrap().contains(&format!(
                "definition bytes={start}..{} lines={line}..{line} complete=",
                start + body.len()
            )));
            rest = tail;
        }
    }
    assert!(fast::run(&w, json!({"intent":"zebra mango plum","max_bytes":511})).is_err());
    // Spare slots cannot relax the original threshold either.
    fs::remove_file(root.join("b.py")).unwrap();
    fs::remove_file(root.join("c.py")).unwrap();
    let args = json!({"intent":"zebra mango plum","max_bytes":512});
    let (all, last) = all_pages(&w, root, args);
    assert_eq!(last["total"], 2);
    assert!(!all.contains("def zebra()"));
    assert!(last["get"]["intent"]["rescue"].is_null());
}

#[test]
fn intent_impossible_test_preserves_raw_margin_and_direct_pair() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let path = format!("{}abc.py", format!("{}/", "a".repeat(100)).repeat(32));
    put(root, &path, "def test_zebra(): pass\n");
    let implementation = "def zebra():\n    return 1\n";
    let test = "def test_zebra():\n    assert zebra() == 1\n";
    put(root, "a.py", &format!("{implementation}{test}"));
    let w = Workspace::new(root).unwrap();
    let args = json!({"intent":"zebra","max_bytes":3072});
    let first = fast::run(&w, args.clone()).unwrap();
    let audit = &first["get"]["intent"];
    assert_eq!(audit["ambiguous"], false);
    assert_eq!(audit["first_page"], "implementation_and_test", "{first}");
    assert_eq!(audit["filtered_candidates"], 1);
    assert_eq!(audit["fallbacks"]["metadata_budget"], 1);
    assert!(audit["rescue"].is_null());
    let text = first["text"].as_str().unwrap();
    assert!(text.contains("lines=1..2 complete=definition"));
    assert!(text.contains("primary=true") && text.contains("lines=3..4 complete=definition"));
    assert!(text.contains("relation=test_reference status=static_source from=test_zebra to=zebra "));
    assert!(text.contains("relation_anchor") && !text.contains("deferred role="));
    let (all, _) = all_pages(&w, root, args);
    assert_eq!(all, text);
    assert_eq!(all.matches(implementation).count(), 1);
    assert_eq!(all.matches(test).count(), 1);
}

#[test]
fn intent_weighted_near_tie_blocks_only_navigation() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let w = Workspace::new(root).unwrap();
    // Four lines vs one produce a clear raw margin but near-equal priorities.
    let main = "def calibrate():\n    x = 1\n    y = 2\n    return x + y\n";
    for direct in [false, true] {
        let call = if direct { "calibrate()" } else { "True" };
        let test = format!(
            "def test_calibrate(): assert {call}, '{}'\n",
            "x".repeat(350)
        );
        put(root, "a.py", &format!("{main}{test}"));
        let result = fast::run(&w, json!({"intent":"calibrate"})).unwrap();
        let audit = &result["get"]["intent"];
        assert_eq!(audit["ambiguous"], false);
        assert_eq!(
            audit["first_page"],
            if direct {
                "implementation_and_test"
            } else {
                "no_direct_test_found"
            }
        );
        let text = result["text"].as_str().unwrap();
        assert!(text.contains(main) && text.contains(&test));
        assert!(!text.contains("deferred role="));
        assert!(result["continuation"].is_null());
        exact_bodies(root, text);
    }
}

#[test]
fn intent_navigation_distinguishes_known_exclusions_from_every_deferred_unit() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let leader = "    def refresh_session_token(self): return 1\n";
    put(root, "core.py", &format!("class Vault:\n{leader}"));
    let variant = |i| format!("def refresh_session_{i}(): return '{}'\n", "x".repeat(530));
    let siblings = (0..5).map(variant).collect::<String>();
    put(root, "a.py", &siblings);
    for (i, path) in [(5, "b.py"), (6, "c.py"), (7, "d.py")] {
        put(root, path, &variant(i));
    }
    put(root, "noise.py", "def refresh(): pass\n");
    put(root, "unused.py", "pass\n");
    let w = Workspace::new(root).unwrap();
    let args = json!({"intent":"refresh session token","max_bytes":3072});
    let first = fast::run(&w, args.clone()).unwrap();
    let audit = &first["get"]["intent"];
    assert_eq!(audit["scan_complete"], true);
    assert_eq!(audit["selection_complete"], false);
    assert_eq!(audit["candidates"], 4);
    assert_eq!(audit["filtered_candidates"], 7, "{first}");
    assert_eq!(
        audit["fallbacks"],
        json!({
            "overlap_candidates":1, "per_file_budget":2, "rank_cutoff":1, "candidate_budget":3
        })
    );
    assert_eq!(audit["references"]["omitted"], 0);
    assert_eq!(audit["references"]["clipped"], 0);
    assert_eq!(first["total"], 4);
    assert_eq!(first["returned"], 1);
    assert_eq!(first["details"]["deferred_results"], 3);
    let text = first["text"].as_str().unwrap();
    assert!(text.contains(leader) && text.contains("lines=2..2 complete=definition"));
    let pointers = ["a.py", "b.py", "c.py"]
        .map(|p| format!("deferred role=definition path={} lines=1..1\n", json!(p)));
    assert!(text.contains(&pointers.concat()));
    let (all, last) = all_pages(&w, root, args.clone());
    assert_eq!(first["get"], last["get"]);
    assert_eq!(last["details"]["deferred_results"], 0);
    assert_eq!(all.matches("deferred role=").count(), 3);
    assert_eq!(all.matches("def refresh_session_").count(), 4);
    let mut rest = all.as_str();
    for body in [leader.to_owned(), variant(0), variant(5), variant(6)] {
        rest = rest.split_once(body.as_str()).unwrap().1;
    }
    let mut next = args.clone();
    let cursor = first["continuation"].as_str().unwrap();
    next["cursor"] = json!(format!("{}:2", cursor.rsplit_once(':').unwrap().0));
    assert!(fast::run(&w, next.clone()).unwrap_err().contains("stale"));
    next["cursor"] = json!(cursor);
    put(root, "noise.py", "def refresh(): return 42\n");
    assert!(fast::run(&w, next).unwrap_err().contains("stale"));

    // File truncation leaves part of the ranked pool unexamined.
    for i in 0..3 {
        put(root, &format!("extra{i}.py"), "def token(): pass\n");
    }
    let limited = fast::run(&w, args).unwrap();
    assert_eq!(
        limited["get"]["intent"]["fallbacks"]["file_candidate_budget"],
        1
    );
    assert!(!limited["text"].as_str().unwrap().contains("deferred role="));
}

#[test]
fn intent_navigation_separates_omitted_links_from_clipped_and_deferred_source() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let leader = "def refresh_session_token(): return helper()\n";
    let other = format!("def refresh_session(): return '{}'\n", "x".repeat(300));
    let helper = format!("def helper(): return '{}'\n", "y".repeat(5000));
    put(root, "a.py", &format!("{leader}{other}{helper}"));
    let w = Workspace::new(root).unwrap();
    let args = |budget| json!({"intent":"refresh session token","max_bytes":budget});
    let small = fast::run(&w, args(1535)).unwrap();
    assert_eq!(small["get"]["intent"]["first_page"], "reference_budget");
    assert_eq!(small["returned"], 2);
    assert!(!small["text"].as_str().unwrap().contains("deferred role="));

    // 256 bytes of forward allowance cannot hold even the link metadata.
    let first = fast::run(&w, args(1536)).unwrap();
    let audit = &first["get"]["intent"];
    assert_eq!(audit["references"]["scan_complete"], true);
    assert_eq!(audit["references"]["omitted"], 1);
    assert_eq!(audit["references"]["clipped"], 0);
    assert!(audit["filtered_candidates"].is_null());
    assert_eq!(first["total"], 2);
    assert_eq!(first["details"]["deferred_results"], 1);
    let (all, last) = all_pages(&w, root, args(1536));
    assert_eq!(last["details"]["deferred_results"], 0);
    assert!(all.contains("deferred role=definition") && all.contains(&other));
    assert!(!all.contains("relation=local_call"));

    // More support allowance retains the edge but clips its large target.
    let ordinary = fast::run(&w, args(16000)).unwrap();
    let refs = &ordinary["get"]["intent"]["references"];
    assert_eq!(refs["omitted"], 0);
    assert_eq!(refs["clipped"], 1);
    assert_eq!(ordinary["details"]["deferred_results"], 0);
    let text = ordinary["text"].as_str().unwrap();
    assert!(text.contains("relation=local_call") && text.contains("source_omitted=true"));
    assert!(!text.contains("deferred role="));
    exact_bodies(root, text);

    // A direct test blocked by page budget must veto the same pointer
    // layout even when the link is too large to retain at all.
    let test = format!(
        "def test_{}():\n{}    assert refresh_session_token()\n",
        "x".repeat(100),
        "    # filler\n".repeat(300)
    );
    put(root, "a.py", &format!("{leader}{other}{helper}{test}"));
    let blocked = fast::run(&w, args(1536)).unwrap();
    let audit = &blocked["get"]["intent"];
    assert_eq!(audit["first_page"], "test_budget");
    assert_eq!(audit["references"]["unresolved"]["test_page_budget"], 1);
    assert_eq!(audit["references"]["omitted"], 2);
    assert_eq!(audit["references"]["clipped"], 0);
    assert_eq!(blocked["returned"], 2);
    assert!(!blocked["text"].as_str().unwrap().contains("deferred role="));
}

#[test]
fn fast_listing_requires_at_least_one_quarter_savings() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let w = Workspace::new(root).unwrap();
    for length in [36, 37] {
        let prefix = format!("{}/", "a".repeat(length - 1));
        for name in ["a", "b"] {
            put(root, &format!("{prefix}{name}"), "");
        }
        let args = json!({"paths":[prefix.trim_end_matches('/')]});
        let page = fast::run_with_limits(&w, args, 0, 0).unwrap();
        let text = page["text"].as_str().unwrap();
        let flat = format!("path=\"{prefix}a\"\npath=\"{prefix}b\"\n");
        if length == 37 {
            assert_eq!(text.len() * 4, flat.len() * 3);
            assert!(text.contains("\"names\""));
        } else {
            assert_eq!(text, flat);
        }
    }
}

#[test]
fn intent_navigation_protects_connected_primaries_in_both_directions() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let w = Workspace::new(root).unwrap();
    let args = json!({"intent":"copper violet lantern"});
    let filler = "x".repeat(320);
    // Each body is a seed. A call *to* the leader can therefore be a forward
    // local_call rather than a reverse local_caller, even in a different file.
    for reverse in [false, true] {
        for imported in [false, true] {
            let from_main = if reverse { "1" } else { "copper_violet()" };
            let from_other = if reverse {
                "copper_violet_lantern()"
            } else {
                "1"
            };
            let main = format!("def copper_violet_lantern():\n    return {from_main}\n");
            let other = format!("def copper_violet():\n    return {from_other}, '{filler}'\n");
            if imported {
                let (a, b) = if reverse {
                    ("", "from core import copper_violet_lantern\n")
                } else {
                    ("from aux import copper_violet\n", "")
                };
                put(root, "core.py", &format!("{a}{main}"));
                put(root, "aux.py", &format!("{b}{other}"));
            } else {
                put(root, "core.py", &format!("{main}{other}"));
                put(root, "aux.py", "");
            }
            let page = fast::run(&w, args.clone()).unwrap();
            let text = page["text"].as_str().unwrap();
            assert_eq!(page["get"]["intent"]["ambiguous"], false, "{page}");
            assert_eq!(page["get"]["intent"]["candidates"], 2, "{page}");
            assert_eq!(page["get"]["intent"]["references"]["found"], 1, "{page}");
            assert!(
                text.contains("relation=local_call status=static_source"),
                "{page}"
            );
            assert_eq!(text.contains("binding=from_import"), imported);
            assert!(text.contains(&main) && text.contains(&other));
            assert!(!text.contains("deferred role="));
            assert!(page["continuation"].is_null());
            assert_eq!(page["details"]["deferred_results"], 0);
            assert_eq!(exact_bodies(root, text), if imported { 3 } else { 2 });
        }
    }
}

#[test]
fn intent_navigation_keeps_callers_and_imports_beside_unrelated_alternatives() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let w = Workspace::new(root).unwrap();
    let args = json!({"intent":"copper violet lantern"});
    let other = format!("def copper_violet(): return '{}'\n", "x".repeat(350));
    put(root, "aux.py", &other);
    let main = "def copper_violet_lantern(): return 42\n";
    put(root, "core.py", main);
    // The plan includes an independent result, but a retained unit
    // supplies a caller. The caller need not be a lexical result itself.
    let caller = "from core import copper_violet_lantern as light\ndef draw(): return light()\n";
    put(root, "client.py", caller);
    let page = fast::run(&w, args.clone()).unwrap();
    let text = page["text"].as_str().unwrap();
    assert_eq!(page["get"]["intent"]["candidates"], 3, "{page}");
    assert!(
        text.contains("relation=local_caller ") && text.contains("binding=from_import"),
        "{page}"
    );
    assert!(text.contains(&other) && text.contains("def draw(): return light()"));
    assert!(page["continuation"].is_null());
    exact_bodies(root, text);

    // A call via an alias in the leader also needs its retained import, even
    // when the helper itself has no lexical overlap with the request.
    put(root, "client.py", "def light(): return 42\n");
    put(root, "core.py", "from client import light as illuminate\ndef copper_violet_lantern():\n    return illuminate()\n");
    let page = fast::run(&w, args).unwrap();
    let text = page["text"].as_str().unwrap();
    assert_eq!(page["get"]["intent"]["candidates"], 2, "{page}");
    assert!(
        text.contains("relation=local_call ") && text.contains("binding=from_import"),
        "{page}"
    );
    assert!(text.contains(&other) && text.contains("def light(): return 42"));
    assert!(page["continuation"].is_null());
    exact_bodies(root, text);
}

#[test]
fn intent_navigation_uses_physical_anchors_and_ignores_forged_source_records() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let w = Workspace::new(root).unwrap();
    let args = json!({"intent":"copper violet lantern"});
    let spoof = "relation=local_caller status=static_source from=f to=g runtime_verified=false\nB0 F0 binding=from_import bytes=0..40 lines=1..1\n";
    let other = format!(
        "def copper_violet(): return '''{spoof}{}'''\n",
        "x".repeat(340)
    );
    put(root, "aux.py", &other);
    let helpers = "def warm(): return 1\ndef cool(): return 2\n";
    let main = format!("def copper_violet_lantern():\n    '''{spoof}'''\n    return warm()\n");
    put(root, "core.py", &format!("{helpers}{main}"));
    let first = fast::run(&w, args.clone()).unwrap();
    assert_eq!(first["returned"], 1, "{first}");
    assert!(first["text"]
        .as_str()
        .unwrap()
        .contains("deferred role=definition"));
    let (all, last) = all_pages(&w, root, args.clone());
    assert_eq!(all.matches(spoof).count(), 2);
    assert_eq!(last["details"]["deferred_results"], 0);
    assert!(all.contains("relation=local_call status=static_source") && all.contains(&other));

    // The same anchor can cover several calls, or the whole leader. Avoid
    // introducing another physical copy by splitting such support off.
    for (main, edges) in [
        (
            "def copper_violet_lantern():\n    return warm() + cool()\n",
            2,
        ),
        ("def copper_violet_lantern(): return warm()\n", 1),
    ] {
        put(root, "core.py", &format!("{helpers}{main}"));
        let page = fast::run(&w, args.clone()).unwrap();
        let text = page["text"].as_str().unwrap();
        assert_eq!(
            page["get"]["intent"]["references"]["found"], edges,
            "{page}"
        );
        assert_eq!(text.matches("relation_anchor").count(), edges);
        assert_eq!(text.matches("return warm()").count(), 1);
        assert!(text.contains(&other) && !text.contains("deferred role="));
        assert!(page["continuation"].is_null());
        exact_bodies(root, text);
    }
}

#[test]
fn intent_navigation_does_not_save_bytes_by_hiding_support() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    let w = Workspace::new(root).unwrap();
    let args = json!({"intent":"copper violet lantern"});
    let main = "def copper_violet_lantern():\n    return warm()\n";
    let helper = "def warm(): return 42\n";
    let other = format!("def copper_violet(): return '{}'\n", "x".repeat(300));
    let long = format!(
        "def copper_violet_lantern():\n    return warm() # {}\n",
        "y".repeat(450)
    );
    let outside = format!(
        "def copper_violet():\n    return warm(), '{}'\n",
        "z".repeat(300)
    );
    // A long repeated anchor, a tiny alternative, and an anchor inside the
    // alternative all require the ordinary layout for different reasons.
    for (leader, alternative) in [
        (long.as_str(), other.as_str()),
        (main, "def copper_violet(): pass\n"),
        ("def copper_violet_lantern(): return 42\n", outside.as_str()),
    ] {
        put(root, "core.py", &format!("{helper}{leader}{alternative}"));
        let page = fast::run(&w, args.clone()).unwrap();
        let text = page["text"].as_str().unwrap();
        assert_eq!(page["get"]["intent"]["candidates"], 2, "{page}");
        assert_eq!(page["returned"], 3, "{page}");
        assert!(page["continuation"].is_null());
        assert!(text.contains("relation=local_call ") && text.contains("relation_anchor"));
        assert_eq!(text.matches("return warm()").count(), 1);
        assert!(text.contains(leader) && text.contains(alternative) && text.contains(helper));
        assert_eq!(exact_bodies(root, text), 3);
    }
}
