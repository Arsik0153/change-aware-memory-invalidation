use super::*;
use std::{fs, os::unix::fs::symlink};
use tempfile::tempdir;
fn call(w: &Workspace, name: &str, args: Value) -> Result<Value> {
    match name {
        "read" => tools::read(w, args),
        "find" => tools::find(w, args),
        "apply" => tools::apply(w, args),
        _ => unreachable!(),
    }
}
fn edit(path: &str, hash: &str, old: &str, new: &str) -> Value {
    json!({"path":path,"expected_sha256":hash,"replacements":[{"old":old,"new":new}]})
}
#[test]
fn dirty_rename_ignore_and_merged_multiquery() {
    let d = tempdir().unwrap();
    fs::create_dir(d.path().join(".git")).unwrap();
    fs::write(d.path().join(".gitignore"), "ignored.py\n").unwrap();
    fs::write(
        d.path().join("a.py"),
        "one\nneedle\nother\nneedle_two\nlast",
    )
    .unwrap();
    fs::write(d.path().join("ignored.py"), "needle").unwrap();
    fs::write(d.path().join(".hidden"), "needle").unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let a = json!({"queries":["needle","other"],"context":1});
    let r = call(&w, "find", a.clone()).unwrap();
    assert_eq!(r["total"], 1);
    let text = r["text"].as_str().unwrap();
    assert!(text.contains("queries={1, 2}"));
    assert!(!text.contains("ignored.py"));
    fs::rename(d.path().join("a.py"), d.path().join("moved.py")).unwrap();
    fs::write(d.path().join("moved.py"), "dirty needle\n").unwrap();
    let r = call(&w, "find", a).unwrap();
    assert!(r["text"].as_str().unwrap().contains("dirty needle"));
    assert!(r["text"].as_str().unwrap().contains("moved.py"));
    assert!(call(&w, "read", json!({"files":[{"path":"ignored.py"}]})).is_ok());
}
#[test]
fn descriptor_boundary_rejects_symlink_components_and_traversal() {
    let d = tempdir().unwrap();
    let outside = tempdir().unwrap();
    fs::write(outside.path().join("secret"), "outside").unwrap();
    symlink(outside.path(), d.path().join("dir")).unwrap();
    symlink(outside.path().join("secret"), d.path().join("link")).unwrap();
    let w = Workspace::new(d.path()).unwrap();
    for path in [
        "../secret",
        "/etc/passwd",
        "dir/secret",
        "link",
        ".git/config",
    ] {
        assert!(w.read(path).is_err(), "{path}");
    }
    fs::write(d.path().join("live"), "old").unwrap();
    let hash = w.read("live").unwrap().hash;
    fs::remove_file(d.path().join("live")).unwrap();
    symlink(outside.path().join("secret"), d.path().join("live")).unwrap();
    assert!(call(
        &w,
        "apply",
        json!({"files":[edit("live",&hash,"old","new")]})
    )
    .is_err());
    assert_eq!(
        fs::read_to_string(outside.path().join("secret")).unwrap(),
        "outside"
    );
}
#[test]
fn stale_batch_preconditions_never_change_valid_first_file() {
    let d = tempdir().unwrap();
    for name in ["a", "b"] {
        fs::write(d.path().join(name), "old").unwrap();
    }
    let w = Workspace::new(d.path()).unwrap();
    let hash = w.read("a").unwrap().hash;
    fs::write(d.path().join("b"), "dirty").unwrap();
    assert!(call(
        &w,
        "apply",
        json!({"files":[edit("a",&hash,"old","new"),edit("b",&hash,"old","new")]})
    )
    .unwrap_err()
    .contains("stale"));
    assert_eq!(fs::read_to_string(d.path().join("a")).unwrap(), "old");
    assert_eq!(fs::read_dir(d.path()).unwrap().count(), 2);
}
#[test]
fn exact_batch_edit_preserves_mode_and_returns_current_windows() {
    use std::os::unix::fs::PermissionsExt;
    let d = tempdir().unwrap();
    fs::write(d.path().join("a"), "alpha\nbeta\nlast").unwrap();
    fs::set_permissions(d.path().join("a"), fs::Permissions::from_mode(0o751)).unwrap();
    fs::write(d.path().join("b"), "other").unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let a = w.read("a").unwrap();
    let b = w.read("b").unwrap();
    let r = call(
        &w,
        "apply",
        json!({"files":[edit("a",&a.hash,"beta","new\nline"),edit("b",&b.hash,"other","done")]}),
    )
    .unwrap();
    assert_eq!(
        fs::read_to_string(d.path().join("a")).unwrap(),
        "alpha\nnew\nline\nlast"
    );
    assert_eq!(w.read("a").unwrap().mode, 0o751);
    assert!(r["text"].as_str().unwrap().contains("new\nline"));
    assert!(call(
        &w,
        "apply",
        json!({"files":[edit("a",&a.hash,"alpha","bad")]})
    )
    .is_err());
}
#[test]
fn ambiguous_and_overlapping_replacements_rejected() {
    let d = tempdir().unwrap();
    fs::write(d.path().join("a"), "abc abc").unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let h = w.read("a").unwrap().hash;
    assert!(call(&w, "apply", json!({"files":[edit("a",&h,"abc","x")]})).is_err());
    assert!(call(&w,"apply",json!({"files":[{"path":"a","expected_sha256":h,"replacements":[{"old":"abc a","new":"x"},{"old":"bc abc","new":"y"}]}]})).is_err());
    assert_eq!(w.read("a").unwrap().text, "abc abc");
}
#[test]
fn pagination_complete_and_stale_cursor_rejected() {
    let d = tempdir().unwrap();
    let source = (0..100)
        .map(|i| format!("line {i}: needle and payload\n"))
        .collect::<String>();
    fs::write(d.path().join("a"), &source).unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let args = json!({"files":[{"path":"a"}],"max_bytes":512});
    let mut input = args.clone();
    let mut all = String::new();
    let mut cursor = None;
    loop {
        let r = call(&w, "read", input).unwrap();
        all.push_str(r["text"].as_str().unwrap());
        if r["continuation"].is_null() {
            break;
        }
        cursor = Some(r["continuation"].as_str().unwrap().to_owned());
        input = args.clone();
        input["cursor"] = r["continuation"].clone();
    }
    for i in 0..100 {
        assert!(all.contains(&format!("line {i}: needle and payload\n")));
    }
    fs::write(d.path().join("a"), "changed").unwrap();
    let mut a = args;
    a["cursor"] = json!(cursor.unwrap());
    assert!(call(&w, "read", a).unwrap_err().contains("stale"));
}
#[test]
fn raw_handles_long_unicode_line_and_expected_hash() {
    let d = tempdir().unwrap();
    let source = "λ".repeat(500);
    fs::write(d.path().join("a"), &source).unwrap();
    let w = Workspace::new(d.path()).unwrap();
    assert!(call(&w, "read", json!({"files":[{"path":"a"}],"max_bytes":512})).is_err());
    let args = json!({"files":[{"path":"a","raw":true}],"max_bytes":512});
    let mut input = args.clone();
    let mut recovered = String::new();
    loop {
        let r = call(&w, "read", input).unwrap();
        let text = r["text"].as_str().unwrap();
        let (_, body) = text.split_once('\n').unwrap();
        recovered.push_str(body);
        if r["continuation"].is_null() {
            break;
        }
        input = args.clone();
        input["cursor"] = r["continuation"].clone();
    }
    assert_eq!(recovered, source);
    assert!(call(
        &w,
        "read",
        json!({"files":[{"path":"a","expected_sha256":"bad"}]})
    )
    .is_err());
}
#[test]
fn staged_partial_publication_has_no_rollback_or_temp_leak() {
    let d = tempdir().unwrap();
    fs::write(d.path().join("a"), "old").unwrap();
    fs::write(d.path().join("b"), "old").unwrap();
    let w = Workspace::new(d.path()).unwrap();
    {
        let mut a = w.stage("a", b"new", 0o644, 20).unwrap();
        let mut b = w.stage("b", b"new", 0o644, 21).unwrap();
        fs::remove_file(d.path().join("b")).unwrap();
        fs::create_dir(d.path().join("b")).unwrap();
        a.publish().unwrap();
        assert!(b.publish().is_err());
    }
    assert_eq!(w.read("a").unwrap().text, "new");
    assert!(d.path().join("b").is_dir());
    assert_eq!(fs::read_dir(d.path()).unwrap().count(), 2);
}
#[test]
fn mcp_catalog_and_error_lifecycle() {
    let d = tempdir().unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let mut phase = 0;
    assert!(dispatch(&w, &mut phase, &json!({"method":"tools/list"})).is_err());
    let init=dispatch(&w,&mut phase,&json!({"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"test"}}})).unwrap();
    assert_eq!(init["protocolVersion"], "2025-06-18");
    phase = 2;
    assert_eq!(
        dispatch(&w, &mut phase, &json!({"method":"tools/list"})).unwrap()["tools"]
            .as_array()
            .unwrap()
            .len(),
        3
    );
    let result=dispatch(&w,&mut phase,&json!({"method":"tools/call","params":{"name":"code_read","arguments":{"files":[{"path":"../escape"}]}}})).unwrap();
    assert_eq!(result["isError"], true);
}

#[test]
fn dense_search_pages_complete_lines_and_detects_dirty_cursor() {
    let d = tempdir().unwrap();
    let source = (0..100)
        .map(|i| format!("needle {i}\n"))
        .collect::<String>();
    fs::write(d.path().join("a"), source).unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let args = json!({"queries":["needle"],"context":0,"max_bytes":512});
    let first = call(&w, "find", args.clone()).unwrap();
    assert!(!first["continuation"].is_null());
    let mut input = args.clone();
    let mut collected = String::new();
    loop {
        let page = call(&w, "find", input).unwrap();
        collected.push_str(page["text"].as_str().unwrap());
        if page["continuation"].is_null() {
            break;
        }
        input = args.clone();
        input["cursor"] = page["continuation"].clone();
    }
    for i in 0..100 {
        assert_eq!(collected.matches(&format!("needle {i}\n")).count(), 1);
    }
    fs::write(d.path().join("a"), "needle changed\n").unwrap();
    let mut stale = args;
    stale["cursor"] = first["continuation"].clone();
    assert!(call(&w, "find", stale).unwrap_err().contains("stale"));
}
#[test]
fn overlapping_occurrences_and_hardlinks_are_not_unique_edit_targets() {
    let d = tempdir().unwrap();
    fs::write(d.path().join("a"), "aaa").unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let hash = w.read("a").unwrap().hash;
    assert!(
        call(&w, "apply", json!({"files":[edit("a",&hash,"aa","x")]}))
            .unwrap_err()
            .contains("exactly once")
    );
    fs::hard_link(d.path().join("a"), d.path().join("alias")).unwrap();
    assert!(
        call(&w, "apply", json!({"files":[edit("a",&hash,"aaa","x")]}))
            .unwrap_err()
            .contains("hard-linked")
    );
}

#[test]
fn absolute_inside_paths_work_for_find_read_apply_and_aliases_are_duplicates() {
    let d = tempdir().unwrap();
    fs::create_dir(d.path().join("src")).unwrap();
    fs::write(d.path().join("src/a"), "timeout = 5\n").unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let absolute = d.path().join("src/a").to_str().unwrap().to_owned();
    for prefix in [
        d.path().to_str().unwrap(),
        ".",
        "",
        "src",
        "./src",
        d.path().join("src").to_str().unwrap(),
    ] {
        let result = call(&w, "find", json!({"queries":["timeout"],"paths":[prefix]})).unwrap();
        assert_eq!(result["total"], 1, "{prefix}");
        assert!(result["text"].as_str().unwrap().contains("src/a:"));
    }
    let r = call(&w, "read", json!({"files":[{"path":absolute}]})).unwrap();
    assert!(r["text"].as_str().unwrap().starts_with("src/a:"));
    let hash = w.read("src/a").unwrap().hash;
    assert!(call(
        &w,
        "apply",
        json!({"files":[edit("src/a",&hash,"5","6"),edit(&absolute,&hash,"5","6")]})
    )
    .unwrap_err()
    .contains("duplicate"));
    call(
        &w,
        "apply",
        json!({"files":[edit(&absolute,&hash,"5","6")]}),
    )
    .unwrap();
    assert_eq!(w.read("src/a").unwrap().text, "timeout = 6\n");
}
#[test]
fn natural_paths_still_reject_outside_traversal_and_symlinks_for_every_operation() {
    let d = tempdir().unwrap();
    let outside = tempdir().unwrap();
    fs::write(outside.path().join("a"), "secret").unwrap();
    fs::write(d.path().join("a"), "local").unwrap();
    symlink(outside.path(), d.path().join("alias")).unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let hash = w.read("a").unwrap().hash;
    let prefix_sibling = format!("{}-other/a", d.path().display());
    for path in [
        outside.path().join("a").display().to_string(),
        format!("{}/../a", d.path().display()),
        format!("{}/alias/a", d.path().display()),
        prefix_sibling,
        "alias/a".into(),
        format!("{}/.git/config", d.path().display()),
    ] {
        assert!(
            call(&w, "find", json!({"paths":[path]})).is_err(),
            "find {path}"
        );
        assert!(
            call(&w, "read", json!({"files":[{"path":path}]})).is_err(),
            "read {path}"
        );
        assert!(
            call(
                &w,
                "apply",
                json!({"files":[edit(&path,&hash,"local","new")]})
            )
            .is_err(),
            "apply {path}"
        );
    }
    assert_eq!(
        fs::read_to_string(outside.path().join("a")).unwrap(),
        "secret"
    );
    assert_eq!(w.read("a").unwrap().text, "local");
}
#[test]
fn plain_display_keeps_literal_source_and_explicit_dynamic_metadata() {
    let source = "a:1-2 sha256=example bytes=22 final_newline=true\nvalue = \"quoted\"\nnext\n";
    let value = json!({"text":source,"returned":1,"total":3,"continuation":"cursor-value","details":{"scanned_bytes":22,"skipped_count":2,"skipped_first_10":[{"path":"bin","reason":"NUL"}]}});
    let displayed = display_result(&value);
    assert!(displayed.starts_with(source));
    assert!(!displayed.contains("\\\"quoted\\\""));
    let footer = displayed
        .lines()
        .last()
        .unwrap()
        .strip_prefix("[cami ")
        .unwrap()
        .strip_suffix(']')
        .unwrap();
    let metadata: Value = serde_json::from_str(footer).unwrap();
    assert_eq!(metadata["continuation"], "cursor-value");
    assert_eq!(metadata["skipped_count"], 2);
    assert_eq!(metadata["returned"], 1);
}

#[test]
fn matching_small_file_expands_to_complete_source_without_reread() {
    let d = tempdir().unwrap();
    let source="from module import needle\n\nclass Test:\n    def test_behavior(self):\n        assert needle() == 1\n";
    fs::write(d.path().join("test.py"), source).unwrap();
    fs::write(d.path().join("unmatched.py"), "not selected\n").unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let r = call(&w, "find", json!({"queries":["needle"],"context":0})).unwrap();
    let text = r["text"].as_str().unwrap();
    assert_eq!(r["total"], 1);
    assert!(text.contains(source));
    assert!(text.contains("complete_file=true eof=true file_lines=5"));
    assert!(!text.contains("unmatched.py"));
    let list = call(&w, "find", json!({"queries":[]})).unwrap();
    assert!(!list["text"].as_str().unwrap().contains("class Test"));
}
#[test]
fn broad_search_expansion_is_global_bounded_and_pages_are_complete() {
    let d = tempdir().unwrap();
    let body = format!(
        "needle\n{}\n",
        (0..20)
            .map(|i| format!("extra context line {i}\n"))
            .collect::<String>()
    );
    for i in 0..10 {
        fs::write(d.path().join(format!("f{i}")), &body).unwrap();
    }
    let w = Workspace::new(d.path()).unwrap();
    let args = json!({"queries":["needle"],"context":0,"max_bytes":1024,"max_results":1});
    let mut request = args.clone();
    let mut expanded = 0;
    let mut pages = 0;
    let mut complete_files = 0;
    loop {
        let page = call(&w, "find", request).unwrap();
        pages += 1;
        let text = page["text"].as_str().unwrap();
        assert!(text.len() <= 1024);
        if text.contains("complete_file=true") {
            complete_files += 1;
            expanded += body.len() - "needle\n".len();
        }
        assert_eq!(text.matches("needle\n").count(), 1);
        if page["continuation"].is_null() {
            break;
        }
        request = args.clone();
        request["cursor"] = page["continuation"].clone();
    }
    assert_eq!(pages, 10);
    assert!(complete_files > 0 && complete_files < 10);
    assert!(expanded <= 512, "{expanded}");
}
#[test]
fn large_files_remain_partial_and_eof_markers_are_exact() {
    let d = tempdir().unwrap();
    let source = format!("needle\n{}\nlast\n", "x".repeat(2050));
    fs::write(d.path().join("large"), source).unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let r = call(&w, "find", json!({"queries":["needle"],"context":0})).unwrap();
    let text = r["text"].as_str().unwrap();
    assert!(text.contains("complete_file=false eof=false file_lines=3"));
    assert!(!text.contains("last\n"));
    let tail = call(
        &w,
        "read",
        json!({"files":[{"path":"large","start_line":3}]}),
    )
    .unwrap();
    assert!(tail["text"]
        .as_str()
        .unwrap()
        .contains("complete_file=false eof=true file_lines=3"));
    let full = call(&w, "read", json!({"files":[{"path":"large"}]})).unwrap();
    assert!(full["text"]
        .as_str()
        .unwrap()
        .contains("complete_file=true eof=true file_lines=3"));
}
#[test]
fn small_file_upgrade_respects_page_fit_and_versioned_cursors() {
    let d = tempdir().unwrap();
    let source = format!("needle\n{}\n", "tail\n".repeat(80));
    fs::write(d.path().join("a"), source).unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let r = call(
        &w,
        "find",
        json!({"queries":["needle"],"context":0,"max_bytes":512}),
    )
    .unwrap();
    assert!(r["text"].as_str().unwrap().contains("complete_file=false"));
    let args = json!({"files":[{"path":"a"}],"max_bytes":512});
    let first = call(&w, "read", args.clone()).unwrap();
    assert!(!first["continuation"].is_null());
    let mut old_args = args.clone();
    let old_key = workspace::digest(args.to_string().as_bytes());
    let old_cursor = first["continuation"].as_str().unwrap();
    let (_, rest) = old_cursor.split_once(':').unwrap();
    old_args["cursor"] = json!(format!("{old_key}:{rest}"));
    assert!(call(&w, "read", old_args)
        .unwrap_err()
        .contains("mismatched"));
}
