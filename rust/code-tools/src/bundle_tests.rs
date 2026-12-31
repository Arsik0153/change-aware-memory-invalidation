use super::*;
use std::fs;
use tempfile::tempdir;
fn put(root: &std::path::Path, path: &str, text: &str) {
    let p = root.join(path);
    fs::create_dir_all(p.parent().unwrap()).unwrap();
    fs::write(p, text).unwrap();
}
fn run(w: &Workspace, names: &[&str]) -> Value {
    named_context::run(w, json!({"names":names,"max_bytes":16000})).unwrap()
}
#[test]
fn compact_aliases_keep_both_requests_but_one_source_and_hash_per_file() {
    let d = tempdir().unwrap();
    put(
        d.path(),
        "pkg/__init__.py",
        "from .api import work as first, work as second\n",
    );
    put(d.path(), "pkg/api.py", "def work():\n    return 'λ'\n");
    let w = Workspace::new(d.path()).unwrap();
    let r = run(&w, &["pkg.first", "pkg.second"]);
    let text = r["text"].as_str().unwrap();
    assert!(text.contains("requested=pkg.first status=resolved_static"));
    assert!(text.contains("requested=pkg.second status=resolved_static"));
    assert_eq!(text.matches("def work():").count(), 1, "{text}");
    assert_eq!(text.matches("sha256=").count(), 2, "{text}");
    assert!(text.contains("source_in="));
}
#[test]
fn lexical_shadowing_is_whole_function_and_class_namespace_is_not_closure() {
    let d = tempdir().unwrap();
    put(d.path(),"api.py","def helper(): return 'GLOBAL'\ndef parameter(helper): return helper()\ndef later():\n    helper()\n    helper = other\ndef outer(helper):\n    def nested(): return helper()\n    return nested()\nclass C:\n    helper = other\n    def run(self): return helper()\ndef header(helper=helper()): return helper()\n");
    let w = Workspace::new(d.path()).unwrap();
    let r = run(&w, &["api.parameter", "api.later", "api.outer"]);
    let text = r["text"].as_str().unwrap();
    assert!(!text.contains("to=helper"), "{text}");
    let r = run(&w, &["api.C.run"]);
    assert!(r["text"].as_str().unwrap().contains("to=helper"), "{r}");
    let r = run(&w, &["api.header"]);
    let text = r["text"].as_str().unwrap();
    assert!(text.contains("relation=header_call"), "{text}");
    assert!(!text.contains("relation=local_call status=static_source from=header to=helper"));
    assert!(
        r["context"]["relations"]["unresolved"]["lexical_local_or_parameter"]
            .as_u64()
            .unwrap()
            > 0
    );
}
#[test]
fn shared_source_binding_never_unifies_parameters_or_self_instances() {
    let d = tempdir().unwrap();
    put(d.path(),"api.py","STATE = object()\ndef first(): return STATE.value\ndef second(): STATE.value = 2\ndef third(STATE): return STATE.value\nclass C:\n    def a(self): return self.value\n    def b(self): self.value = 3\n");
    let w = Workspace::new(d.path()).unwrap();
    let r = run(&w, &["api.first"]);
    let text = r["text"].as_str().unwrap();
    assert!(
        text.contains("relation=shared_binding status=source_name_only from=first to=second"),
        "{text}"
    );
    assert!(!text.contains("to=third"));
    let r = run(&w, &["api.C.a"]);
    assert!(!r["text"]
        .as_str()
        .unwrap()
        .contains("relation=shared_binding"));
    assert_eq!(r["context"]["relations"]["semantic_closure"], false);
}
#[test]
fn test_binding_and_dynamic_member_candidates_are_distinguished() {
    let d = tempdir().unwrap();
    put(
        d.path(),
        "api.py",
        "def work(): return 1\nclass Sender:\n    def send(self): return 2\n",
    );
    put(d.path(),"tests/test_api.py","from api import work as invoke\ndef test_exact(): return invoke()\ndef test_shadow(invoke): return invoke()\ndef test_member(receiver): return receiver.send()\n");
    let w = Workspace::new(d.path()).unwrap();
    let r = run(&w, &["api.work", "api.Sender.send"]);
    let text = r["text"].as_str().unwrap();
    assert!(
        text.contains("relation=test_reference status=static_source from=test_exact to=work"),
        "{text}"
    );
    assert!(!text.contains("from=test_shadow"));
    assert!(text.contains("relation=test_candidate status=dynamic_receiver_unresolved from=test_member to=Sender.send"),"{text}");
    assert!(!text.contains("relation=test_reference status=static_source from=test_member"));
}
#[test]
fn seeds_precede_clipped_related_source_and_total_budget_is_shared() {
    let d = tempdir().unwrap();
    put(
        d.path(),
        "api.py",
        &format!(
            "def first(): return huge()\ndef second(): return 'SECOND'\ndef huge():\n{}",
            "    value = 123456\n".repeat(500)
        ),
    );
    let w = Workspace::new(d.path()).unwrap();
    let r = named_context::run(
        &w,
        json!({"names":["api.first","api.second"],"max_bytes":4096}),
    )
    .unwrap();
    let text = r["text"].as_str().unwrap();
    assert!(
        text.find("return 'SECOND'").unwrap() < text.find("relation=").unwrap(),
        "{text}"
    );
    assert!(text.contains("source_omitted=true reason=related_budget"));
    assert!(
        r["context"]["relations"]["secondary_charged_bytes"]
            .as_u64()
            .unwrap()
            <= 4096 / 3
    );
}
#[test]
fn reverse_budget_is_not_exhaustive_and_same_size_caller_change_stales_cursor() {
    let d = tempdir().unwrap();
    put(
        d.path(),
        "api.py",
        &format!(
            "def work(): return 1\ndef extra(): return '{}'\n",
            "x".repeat(500)
        ),
    );
    for i in 0..18 {
        put(
            d.path(),
            &format!("tests/test_{i:02}.py"),
            &format!("from api import work\ndef test_{i:02}(): return work()\n"),
        );
    }
    let w = Workspace::new(d.path()).unwrap();
    let args = json!({"names":["api.work","api.extra"],"max_bytes":1024});
    let first = named_context::run(&w, args.clone()).unwrap();
    assert_eq!(first["context"]["relations"]["reverse_exhaustive"], false);
    assert_eq!(
        first["context"]["relations"]["candidate_scan_complete"],
        false
    );
    assert!(!first["continuation"].is_null(), "{first}");
    let mut next = args;
    next["cursor"] = first["continuation"].clone();
    put(
        d.path(),
        "tests/test_00.py",
        "from api import work\ndef test_99(): return work()\n",
    );
    assert!(named_context::run(&w, next).unwrap_err().contains("stale"));
}
#[test]
fn compact_pages_are_self_contained_and_bind_fallback_plan() {
    let block = |path: &str| crate::evidence::Block {
        path: path.into(),
        hash: "a".repeat(64),
        start: 0,
        end: 4,
        first_line: 1,
        last_line: 1,
        file_lines: 1,
        whole_file: true,
        eof: true,
        label: "source".into(),
        definition: false,
        source: "λ\r\n".into(),
        omitted: false,
    };
    let units = vec![
        crate::evidence::Unit {
            label: format!("seed={}\n", "x".repeat(100)),
            blocks: vec![block("one/a.py")],
        },
        crate::evidence::Unit {
            label: format!("seed={}\n", "y".repeat(100)),
            blocks: vec![block("two/a.py")],
        },
    ];
    let first = crate::evidence::page(&units, None, 600, "key", "same-source").unwrap();
    assert_eq!(first["returned"], 1);
    let cursor = first["continuation"].as_str().unwrap();
    let second = crate::evidence::page(&units, Some(cursor), 600, "key", "same-source").unwrap();
    let text = second["text"].as_str().unwrap();
    assert!(text.contains("F0 path=\"two/a.py\" sha256="));
    assert!(text.contains("λ\r\n"));
    assert_eq!(text.matches("sha256=").count(), 1);
    let mut changed = units.clone();
    changed[1].label.push_str("fallback=parse_timeout\n");
    assert!(
        crate::evidence::page(&changed, Some(cursor), 600, "key", "same-source")
            .unwrap_err()
            .contains("stale")
    );
}

#[test]
fn typed_splats_and_outer_default_walrus_do_not_create_module_calls() {
    let d = tempdir().unwrap();
    put(d.path(),"api.py","def helper(): return 1\ndef star(*helper: object): return helper()\ndef double(**helper: object): return helper()\ndef outer():\n    def nested(value=(helper := other)): return value\n    return helper()\n");
    let w = Workspace::new(d.path()).unwrap();
    let r = run(&w, &["api.star", "api.double", "api.outer"]);
    let text = r["text"].as_str().unwrap();
    assert!(!text.contains("to=helper"), "{text}");
}

#[test]
fn class_headers_are_not_method_body_global_lookup() {
    let d = tempdir().unwrap();
    put(d.path(),"api.py","def helper(): return 1\nclass C:\n    helper = replacement\n    @helper()\n    def run(value=helper()): return helper()\n");
    let w = Workspace::new(d.path()).unwrap();
    let r = run(&w, &["api.C.run"]);
    let text = r["text"].as_str().unwrap();
    assert!(!text.contains("relation=header_call"), "{text}");
    assert!(text.contains("relation=local_call status=static_source from=C.run to=helper"));
    assert!(
        r["context"]["relations"]["unresolved"]["class_header_binding_not_followed"]
            .as_u64()
            .unwrap()
            >= 2
    );
}
fn source_bodies(text: &str) -> Vec<String> {
    let raw = text.as_bytes();
    let mut at = 0;
    let mut output = Vec::new();
    while at < raw.len() {
        let end = raw[at..]
            .iter()
            .position(|b| *b == b'\n')
            .map(|n| at + n)
            .unwrap_or(raw.len());
        let header = std::str::from_utf8(&raw[at..end]).unwrap();
        at = (end + 1).min(raw.len());
        if header.starts_with('B') {
            if let Some((_, tail)) = header.split_once(" body_bytes=") {
                let n = tail
                    .split_whitespace()
                    .next()
                    .unwrap()
                    .parse::<usize>()
                    .unwrap();
                output.push(std::str::from_utf8(&raw[at..at + n]).unwrap().into());
                at += n;
            }
        }
    }
    output
}
#[test]
fn compact_read_reconstructs_raw_unicode_crlf_and_preserves_hash_freshness() {
    let d = tempdir().unwrap();
    let original = format!("{}NO_FINAL", "λ\r\n".repeat(150));
    put(d.path(), "a.txt", &original);
    let w = Workspace::new(d.path()).unwrap();
    let mut args = json!({"files":[{"path":"a.txt","raw":true}],"max_bytes":512});
    let mut all = String::new();
    let mut first_cursor = None;
    loop {
        let r = tools::read_compact(&w, args.clone()).unwrap();
        let text = r["text"].as_str().unwrap();
        assert_eq!(text.matches("sha256=").count(), 1);
        assert_eq!(r["returned"], text.matches(" file_lines=151 ").count());
        assert!(!text.contains("source_omitted=true"));
        all.push_str(&source_bodies(text).join(""));
        if r["continuation"].is_null() {
            break;
        }
        if first_cursor.is_none() {
            first_cursor = Some(r["continuation"].clone());
        }
        args["cursor"] = r["continuation"].clone();
    }
    assert_eq!(all, original);
    put(d.path(), "a.txt", &original.replace("NO_FINAL", "CHANGED!"));
    args["cursor"] = first_cursor.unwrap();
    assert!(tools::read_compact(&w, args).unwrap_err().contains("stale"));
    let r=tools::read_compact(&w,json!({"files":[{"path":"a.txt","start_line":1,"end_line":2},{"path":"a.txt","start_line":3,"end_line":4}]})).unwrap();
    let text = r["text"].as_str().unwrap();
    assert_eq!(text.matches("sha256=").count(), 1);
    assert_eq!(text.matches(" file_lines=151 ").count(), 2);
    assert_eq!(source_bodies(text).join(""), "λ\r\n".repeat(4));
    put(d.path(), "empty.txt", "");
    let r = tools::read_compact(&w, json!({"files":[{"path":"empty.txt"}]})).unwrap();
    assert!(r["text"]
        .as_str()
        .unwrap()
        .contains("complete_file=true eof=true file_lines=0 body_bytes=0"));
}

#[test]
fn header_does_not_bind_to_later_module_redefinition() {
    let d = tempdir().unwrap();
    put(d.path(),"api.py","def helper(): return 'BEFORE'\ndef entry(value=helper()): return value\ndef helper(): return 'AFTER'\n");
    let w = Workspace::new(d.path()).unwrap();
    let r = run(&w, &["api.entry"]);
    assert!(!r["text"].as_str().unwrap().contains("relation=header_call"));
    assert_eq!(
        r["context"]["relations"]["unresolved"]["header_binding_missing_or_changed_later"],
        1
    );
}
