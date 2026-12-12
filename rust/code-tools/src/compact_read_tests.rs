use super::*;
use std::{collections::BTreeMap, fs, os::unix::fs::symlink};
use tempfile::tempdir;

fn put(root: &std::path::Path, path: &str, text: &str) {
    let path = root.join(path);
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    fs::write(path, text).unwrap();
}
fn read(w: &Workspace, args: Value) -> Value {
    tools::read_compact(w, args).unwrap()
}
// Parse literal body lengths rather than trusting newline-delimited source. This also
// checks physical offsets, request ownership, UTF-8/CRLF, and absence of hidden clipping.
fn bodies(text: &str) -> Vec<(usize, usize, usize, String)> {
    let mut at = 0;
    let mut owner = 0;
    let mut bodies = Vec::new();
    while at < text.len() {
        let end = at + text[at..].find('\n').unwrap_or(text.len() - at);
        let line = &text[at..end];
        at = (end + 1).min(text.len());
        if let Some(value) = line.strip_prefix("read request=") {
            owner = value.split_whitespace().next().unwrap().parse().unwrap();
        }
        if line.starts_with('B') && line.contains(" body_bytes=") {
            assert!(line.contains("source_complete=true"), "{line}");
            assert!(!line.contains("source_omitted=true"), "{line}");
            let span = line
                .split(" bytes=")
                .nth(1)
                .unwrap()
                .split_whitespace()
                .next()
                .unwrap();
            let (start, end) = span.split_once("..").unwrap();
            let size: usize = line
                .split(" body_bytes=")
                .nth(1)
                .unwrap()
                .split_whitespace()
                .next()
                .unwrap()
                .parse()
                .unwrap();
            if !line.contains(" source_in=") {
                bodies.push((
                    owner,
                    start.parse().unwrap(),
                    end.parse().unwrap(),
                    text[at..at + size].into(),
                ));
            }
            at += size;
        }
    }
    bodies
}

#[test]
fn compact_batch_missing_items_keep_usable_source_and_original_positions() {
    let d = tempdir().unwrap();
    put(d.path(), ".private.txt", "CURRENT λ\r\n");
    let w = Workspace::new(d.path()).unwrap();
    let r = read(
        &w,
        json!({"files":[{"path":"gone"},{"path":".private.txt"},{"path":"missing/parent/file"}]}),
    );
    let text = r["text"].as_str().unwrap();
    assert!(text.contains("read request=0 path=\"gone\" status=not_found"));
    assert!(text.contains("read request=2 path=\"missing/parent/file\" status=not_found"));
    assert_eq!(
        bodies(text),
        vec![(1, 0, "CURRENT λ\r\n".len(), "CURRENT λ\r\n".into())]
    );
    assert_eq!(text.matches("sha256=").count(), 1);
    assert_eq!(r["details"]["read"]["missing_files"], 2);
    assert_eq!(r["details"]["read"]["deferred_missing_files"], 0);
    assert!(r["continuation"].is_null());
    assert!(display_result(&r).contains("\"missing_files\":2"));
}

#[test]
fn compact_batch_all_missing_and_deferred_errors_remain_explicit() {
    let d = tempdir().unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let files: Vec<_> = (0..32)
        .map(|i| json!({"path":format!("absent-{i:02}.txt")}))
        .collect();
    let mut args = json!({"files":files,"max_bytes":512});
    let first = read(&w, args.clone());
    assert!(
        first["details"]["read"]["deferred_missing_files"]
            .as_u64()
            .unwrap()
            > 0
    );
    let mut seen = Vec::new();
    loop {
        let r = read(&w, args.clone());
        let text = r["text"].as_str().unwrap();
        assert!(text.len() <= 512);
        assert_eq!(r["details"]["read"]["missing_files"], 32);
        assert_eq!(r["total"], 32);
        for line in text.lines() {
            assert!(line.ends_with(" status=not_found"), "{line}");
            seen.push(line.split_whitespace().nth(1).unwrap().to_owned());
        }
        if r["continuation"].is_null() {
            break;
        }
        args["cursor"] = r["continuation"].clone();
    }
    assert_eq!(
        seen,
        (0..32).map(|i| format!("request={i}")).collect::<Vec<_>>()
    );
    let one = read(&w, json!({"files":[{"path":"absent"}]}));
    assert!(one["text"].as_str().unwrap().contains("status=not_found"));
    assert_eq!(one["returned"], 1);
    assert!(one["continuation"].is_null());
}

#[test]
fn compact_batch_targets_and_whole_file_share_first_page_and_reconstruct_exactly() {
    for raw in [false, true] {
        let d = tempdir().unwrap();
        let whole = "WHOLE λ\r\n".repeat(800);
        put(d.path(), "whole.txt", &whole);
        put(d.path(), "alpha.txt", "before\r\nALPHA λ\r\nafter\r\n");
        put(d.path(), "beta.txt", "before\nBETA\nlast");
        let w = Workspace::new(d.path()).unwrap();
        let mut args = json!({"files":[{"path":"whole.txt","raw":raw},{"path":"alpha.txt","start_line":2,"end_line":2},{"path":"beta.txt","start_line":2,"end_line":2}],"max_bytes":2048});
        let first = read(&w, args.clone());
        assert_eq!(first, read(&w, args.clone()), "plan must be deterministic");
        let text = first["text"].as_str().unwrap();
        assert!(text.contains("ALPHA λ\r\n"), "{text}");
        assert!(text.contains("BETA\n"), "{text}");
        assert!(
            text.contains("WHOLE λ\r\n"),
            "whole source must use residual space: {text}"
        );
        assert_eq!(first["details"]["read"]["deferred_requests"], json!([0]));
        let mut gathered: BTreeMap<usize, String> = BTreeMap::new();
        let mut pages = 0;
        loop {
            let r = read(&w, args.clone());
            let text = r["text"].as_str().unwrap();
            assert!(text.len() <= 2048);
            for (owner, start, end, source) in bodies(text) {
                assert_eq!(end - start, source.len());
                let output = gathered.entry(owner).or_default();
                if owner == 0 {
                    assert_eq!(start, output.len());
                }
                output.push_str(&source);
            }
            pages += 1;
            assert!(pages < 100);
            if r["continuation"].is_null() {
                break;
            }
            args["cursor"] = r["continuation"].clone();
        }
        assert_eq!(gathered[&0], whole);
        assert_eq!(gathered[&1], "ALPHA λ\r\n");
        assert_eq!(gathered[&2], "BETA\n");
    }
}

#[test]
fn compact_batch_cursor_binds_missing_states_sources_and_request_arguments() {
    let d = tempdir().unwrap();
    put(d.path(), "large.txt", &"initial\n".repeat(400));
    let w = Workspace::new(d.path()).unwrap();
    let base = json!({"files":[{"path":"large.txt"},{"path":"absent"}],"max_bytes":512});
    let first = read(&w, base.clone());
    let mut next = base.clone();
    next["cursor"] = first["continuation"].clone();
    assert!(!next["cursor"].is_null());
    put(d.path(), "absent", "now here\n");
    assert!(tools::read_compact(&w, next.clone())
        .unwrap_err()
        .contains("stale"));
    fs::remove_file(d.path().join("absent")).unwrap();
    assert!(tools::read_compact(&w, next.clone()).is_ok());
    next["files"][0]["path"] = json!("./large.txt");
    assert!(tools::read_compact(&w, next)
        .unwrap_err()
        .contains("mismatched"));
    let first = read(&w, base.clone());
    let mut next = base;
    next["cursor"] = first["continuation"].clone();
    put(d.path(), "large.txt", &"changed\n".repeat(400));
    assert!(tools::read_compact(&w, next).unwrap_err().contains("stale"));
}

#[test]
fn compact_batch_does_not_downgrade_security_content_or_expectation_failures() {
    let d = tempdir().unwrap();
    put(d.path(), "good", "current\n");
    put(d.path(), "binary", "\0");
    fs::write(d.path().join("non-utf8"), [255]).unwrap();
    symlink(d.path().join("good"), d.path().join("link")).unwrap();
    symlink(d.path(), d.path().join("dir-link")).unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let bad = vec![
        json!({"path":"../escape"}),
        json!({"path":"/etc/passwd"}),
        json!({"path":".git/config"}),
        json!({"path":"link"}),
        json!({"path":"dir-link/absent"}),
        json!({"path":"good/child"}),
        json!({"path":"binary"}),
        json!({"path":"non-utf8"}),
        json!({"path":"good","expected_sha256":"stale"}),
        json!({"path":"absent","expected_sha256":"stale"}),
        json!({"path":"absent","start_line":0}),
        json!({"path":"absent","start_line":2,"end_line":1}),
        json!({"path":"absent","start_line":2,"raw":true}),
        json!({"path":"good","start_line":3}),
    ];
    for spec in bad {
        let args = json!({"files":[{"path":"good"},spec]});
        assert!(tools::read_compact(&w, args.clone()).is_err(), "{args}");
    }
    put(d.path(), "long", &"x".repeat(2000));
    let error = tools::read_compact(
        &w,
        json!({"files":[{"path":"absent"},{"path":"long"}],"max_bytes":512}),
    )
    .unwrap_err();
    assert!(error.contains("use raw=true"));
}

#[test]
fn compact_batch_single_success_preserves_text_and_has_no_batch_footer() {
    let d = tempdir().unwrap();
    put(d.path(), "one.txt", "exact\r\nlast");
    let w = Workspace::new(d.path()).unwrap();
    let r = read(&w, json!({"files":[{"path":"one.txt"}]}));
    let text = r["text"].as_str().unwrap();
    assert!(!text.contains("read request="));
    assert!(r["details"].get("read").is_none());
    assert_eq!(bodies(text), vec![(0, 0, 11, "exact\r\nlast".into())]);
    assert!(text.contains("source_complete=true complete_file=true eof=true"));
}

#[test]
fn compact_batch_duplicate_paths_and_ranges_retain_request_identity() {
    let d = tempdir().unwrap();
    put(d.path(), "same.txt", "first\r\nsecond\r\nlast");
    let w = Workspace::new(d.path()).unwrap();
    let r = read(
        &w,
        json!({"files":[{"path":"same.txt","start_line":2,"end_line":2},{"path":"./same.txt","start_line":2,"end_line":2},{"path":"same.txt"}],"max_bytes":2048}),
    );
    let text = r["text"].as_str().unwrap();
    assert_eq!(text.matches("sha256=").count(), 1);
    for i in 0..3 {
        assert!(text.contains(&format!("read request={i}\n")));
    }
    assert!(text.contains("source_in=B0"));
    assert!(text.contains("source_complete=true complete_file=true eof=true"));
    assert!(r["continuation"].is_null());
    assert!(
        tools::read(&w, json!({"files":[{"path":"absent"}]})).is_err(),
        "compatibility keeps fatal missing-file behavior"
    );
}

#[test]
fn compact_batch_rejects_oversized_unique_input_before_emitting_partial_evidence() {
    let d = tempdir().unwrap();
    let text = "x\n".repeat(workspace::MAX_FILE as usize / 2);
    let files: Vec<_> = (0..5)
        .map(|i| {
            let name = format!("file-{i}");
            put(d.path(), &name, &text);
            json!({"path":name,"raw":true})
        })
        .collect();
    let w = Workspace::new(d.path()).unwrap();
    let error = tools::read_compact(&w, json!({"files":files})).unwrap_err();
    assert!(error.contains("16 MiB call budget"), "{error}");
}
