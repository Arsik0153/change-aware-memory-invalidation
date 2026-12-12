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
        omitted: None,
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
    assert_eq!(r["text"].as_str().unwrap().matches("sha256=").count(), 1);
    assert_eq!(
        source_bodies(r["text"].as_str().unwrap()).join(""),
        "λ\r\n".repeat(4)
    );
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

fn intent_page(w: &Workspace) -> Value {
    fast::run(w, json!({"intent":"restore missing delimiters"})).unwrap()
}

const IMPLEMENTATION: &str =
    "def rebuild(data):\n    # restore missing delimiters\n    return data\n";

#[test]
fn intent_discovery_proves_late_alias_and_keeps_caller_under_module_pressure() {
    for (path, import, call) in [
        (
            "zz/deep/checks.py",
            "from parcel.codec import rebuild as apply",
            "apply",
        ),
        (
            "tests/deep/test_codec.py",
            "import parcel.codec as subject",
            "subject.rebuild",
        ),
        (
            "src/parcel/checks/tests.py",
            "from ..codec import (\n    rebuild as repair,\n)",
            "repair",
        ),
        (
            "zz/check_facade.py",
            "from parcel import rebuild as run",
            "run",
        ),
    ] {
        let d = tempdir().unwrap();
        let root = d.path();
        put(root, "src/parcel/codec.py", IMPLEMENTATION);
        put(
            root,
            "src/parcel/__init__.py",
            "from .codec import rebuild\n",
        );
        let caller = "from parcel.codec import rebuild as run\ndef consume(): return run(3)\n";
        put(root, "zz/client.py", caller);
        let decoy =
            "from absent.codec import rebuild as apply\ndef test_other(): return apply(0)\n";
        for i in 0..32 {
            put(root, &format!("a/{i:02}.py"), "# rebuild\n");
            put(root, &format!("a/tests/test_{i:02}.py"), decoy);
            put(
                root,
                &format!("a/tests/test_shadow_{i:02}.py"),
                "from parcel.codec import rebuild as f\ndef test_fake(f): return f(0)\n",
            );
            put(
                root,
                &format!("a/tests/test_unused_{i:02}.py"),
                "from parcel.codec import rebuild\ndef test_other(): return 'rebuild(0)'\n",
            );
        }
        let hidden = "from parcel.codec import rebuild\ndef test_hidden(): return rebuild(0)\n";
        put(root, ".hidden/test_codec.py", hidden);
        put(root, "ignored/test_codec.py", hidden);
        put(root, ".gitignore", "ignored/\n");
        let test = format!(
            "{import}\nclass Cases:\n    def test_roundtrip(self):\n        assert {call}(3) == 3\n"
        );
        put(root, path, &test);
        let w = Workspace::new(root).unwrap();
        let page = intent_page(&w);
        let audit = &page["get"]["intent"];
        assert_eq!(audit["first_page"], "implementation_and_test", "{page}");
        assert_eq!(audit["references"]["scan_complete"], false);
        assert!(audit["references"]["unresolved"]["module_budget"].is_number());
        let text = page["text"].as_str().unwrap();
        assert!(text.contains(path) && text.contains(import), "{text}");
        assert!(text.contains("from=Cases.test_roundtrip to=rebuild"));
        assert!(!text.contains("test_hidden"));
        assert_eq!(page, intent_page(&w));
        let next = json!({"intent":"restore missing delimiters","cursor":page["continuation"]});
        assert!(next["cursor"].is_string());
        let tail = fast::run(&w, next.clone()).unwrap();
        assert!(tail["text"]
            .as_str()
            .unwrap()
            .contains("from=consume to=rebuild"));
        // A non-selected ranking input changes without changing file size.
        put(
            root,
            "a/tests/test_31.py",
            &decoy.replace("absent", "parcel"),
        );
        assert!(fast::run(&w, next).unwrap_err().contains("stale"));
    }
}

#[test]
fn intent_forward_import_fanout_leaves_room_for_test_bindings() {
    let d = tempdir().unwrap();
    let mut imports = String::new();
    let mut calls = String::new();
    for i in 0..32 {
        put(d.path(), &format!("stage{i}.py"), "def step(): return 1\n");
        imports.push_str(&format!("from stage{i} import step as step{i}\n"));
        calls.push_str(&format!("    step{i}()\n"));
    }
    put(
        d.path(),
        "codec.py",
        &format!("{imports}def rebuild():\n    # restore missing delimiters\n{calls}"),
    );
    put(
        d.path(),
        "zz/test_output.py",
        "from codec import rebuild as invoke\ndef test_result(): invoke()\n",
    );
    let w = Workspace::new(d.path()).unwrap();
    let page = intent_page(&w);
    let intent = &page["get"]["intent"];
    assert_eq!(intent["first_page"], "implementation_and_test", "{page}");
    assert_eq!(intent["references"]["scan_complete"], false);
    assert!(intent["references"]["unresolved"]["forward_discovery_reserve"].is_number());
    assert!(page["text"]
        .as_str()
        .unwrap()
        .contains("from=test_result to=rebuild"));
}

#[test]
fn intent_early_heavy_callers_cannot_starve_a_cached_body_call() {
    let d = tempdir().unwrap();
    let root = d.path();
    put(
        root,
        "z.py",
        &format!("{IMPLEMENTATION}\ndef test_local(): assert rebuild(1)\n"),
    );
    for i in 0..10 {
        let mut source = String::from("from z import rebuild\n");
        for j in 0..100 {
            source.push_str(&format!(
                "def caller{j}(): return rebuild(a,b,c,d,e,f,g,h,i)\n"
            ));
        }
        put(root, &format!("a{i}.py"), &source);
    }
    let w = Workspace::new(root).unwrap();
    let page = intent_page(&w);
    assert_eq!(
        page["get"]["intent"]["first_page"],
        "implementation_and_test"
    );
    assert!(page["text"]
        .as_str()
        .unwrap()
        .contains("from=test_local to=rebuild"));
    assert!(page["get"]["intent"]["references"]["unresolved"]["candidate_budget"].is_number());
}

#[test]
fn intent_lookalikes_cannot_become_pairs_under_pressure() {
    let d = tempdir().unwrap();
    let root = d.path();
    put(root, "src/codec.py", IMPLEMENTATION);
    for i in 0..20 {
        put(root, &format!("a/{i}.py"), "# rebuild\n");
    }
    let w = Workspace::new(root).unwrap();
    for source in [
        "from codec import rebuild as run\ndef test_shadow(run): return run(0)\n",
        "from codec import rebuild as run\ndef test_header(x=run(0)): pass\n",
        "from codec import rebuild\ndef helper(): return rebuild(0)\ndef test_wrap(): helper()\n",
        "from codec import rebuild\ndef test_dynamic(obj): return obj.rebuild(0)\n",
        "from codec import rebuild\nif flag: rebuild = other\ndef test_uncertain(): rebuild(0)\n",
    ] {
        put(root, "tests/test_codec.py", source);
        let page = intent_page(&w);
        assert_eq!(
            page["get"]["intent"]["first_page"], "no_direct_test_found",
            "{page}"
        );
    }
    put(root, "codec.py", "def rebuild(data): return None\n");
    put(
        root,
        "tests/test_codec.py",
        "from codec import rebuild as run\ndef test_ambiguous(): run(1)\n",
    );
    let page = intent_page(&w);
    let intent = &page["get"]["intent"];
    assert_eq!(intent["first_page"], "no_direct_test_found", "{page}");
    assert!(intent["references"]["unresolved"]["import_module_missing_or_ambiguous"].is_number());
}

fn bounded_discovery(
    w: &Workspace,
    read_limit: usize,
    scan_limit: usize,
    allowance: usize,
) -> named_context::PhysicalRelated {
    discover_seed(
        w,
        w.read("codec.py").unwrap().hash,
        syntax::Resolver::default(),
        read_limit,
        scan_limit,
        allowance,
    )
    .unwrap()
}

fn discover_seed(
    w: &Workspace,
    hash: String,
    parser: syntax::Resolver,
    read_limit: usize,
    scan_limit: usize,
    allowance: usize,
) -> workspace::Result<named_context::PhysicalRelated> {
    let seed = named_context::PhysicalSeed {
        path: "codec.py".into(),
        hash,
        qualname: "rebuild".into(),
        start_line: 0,
        signature_end: 1,
        end_line: 3,
    };
    named_context::related_from_physical(
        w,
        &[],
        &[seed],
        parser,
        named_context::IntentPlan {
            first_is_leader: true,
            primary: &[evidence::Unit::default()],
            tests: &[],
            max_bytes: 16000,
            score: &|_, _| 0,
        },
        allowance,
        read_limit,
        scan_limit,
    )
}

#[test]
fn intent_reuse_requires_a_fresh_accepted_seed_read() {
    let d = tempdir().unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let size = IMPLEMENTATION.len();
    for (byte, reason) in [
        (b'X', "source changed between intent declaration and references"),
        (0xff, "not UTF-8"),
        (0, "binary NUL content"),
    ] {
        put(d.path(), "codec.py", IMPLEMENTATION);
        let source = w.read("codec.py").unwrap();
        let mut parser = syntax::Resolver::default();
        let defs = parser.resolve_ranked("codec.py", &source, true).unwrap();
        assert_eq!(defs[0].name, "rebuild");
        let mut changed = IMPLEMENTATION.as_bytes().to_vec();
        changed[0] = byte;
        fs::write(d.path().join("codec.py"), changed).unwrap();
        let (result, attempts, hits) = syntax::reuse_tests::trace(None, || {
            discover_seed(&w, source.hash, parser, size, size, 4096)
        });
        assert!(result.err().unwrap().contains(reason));
        assert_eq!((attempts, hits), (0, 0));
    }
}

#[test]
fn intent_discovery_accounts_for_one_scan_and_exact_source_and_support_limits() {
    let d = tempdir().unwrap();
    let test = "from codec import rebuild as call\ndef test_use(): assert call(1)\n";
    let large = format!("# rebuild {}\n", "x".repeat(512));
    put(d.path(), "codec.py", IMPLEMENTATION);
    put(d.path(), "a.py", &large);
    put(d.path(), "z.py", test);
    let w = Workspace::new(d.path()).unwrap();
    let needed = IMPLEMENTATION.len() + test.len();
    let total = needed + large.len();
    let exact = bounded_discovery(&w, needed, total, 4096);
    assert!(exact.selected_test.is_some());
    assert_eq!(exact.read_bytes, needed);
    assert_eq!(exact.scan_bytes, total);
    assert_eq!(exact.audit["candidate_scan_complete"], false);
    assert_eq!(exact.audit["unresolved"]["source_byte_budget"], 1);
    let cost = exact.audit["secondary_charged_bytes"].as_u64().unwrap() as usize;
    assert!((1..=4096).contains(&cost));
    let limited = bounded_discovery(&w, needed, needed, cost);
    assert!(limited.selected_test.is_some());
    assert_eq!(limited.scan_bytes, needed);
    assert_eq!(limited.audit["unresolved"]["scan_byte_budget"], 1);
    let short = bounded_discovery(&w, needed, total, cost - 1);
    assert!(short.selected_test.is_none());
    assert_eq!(short.audit["unresolved"]["test_support_budget"], 1);
    let short = bounded_discovery(&w, needed - 1, total, 4096);
    assert!(short.selected_test.is_none());
    assert_eq!(short.read_bytes, IMPLEMENTATION.len());
    let short = bounded_discovery(&w, needed, needed - 1, 4096);
    assert!(short.selected_test.is_none());
    assert_eq!(short.scan_bytes, IMPLEMENTATION.len());
    put(d.path(), "a.py", &large.replace('x', "y"));
    let updated = bounded_discovery(&w, needed, total, 4096);
    assert_eq!(exact.audit, updated.audit);
    assert_ne!(exact.identity, updated.identity);
}

#[test]
fn intent_reference_work_is_shared_with_late_test_and_remains_bounded() {
    let d = tempdir().unwrap();
    put(d.path(), "codec.py", IMPLEMENTATION);
    for i in 0..10 {
        let source = format!(
            "from codec import rebuild\ndef consume(): return rebuild({}1)\n",
            "value, ".repeat(1000)
        );
        put(d.path(), &format!("a{i}.py"), &source);
    }
    put(
        d.path(),
        "zz.py",
        "from codec import rebuild as check\ndef test_late(): check(1)\n",
    );
    let w = Workspace::new(d.path()).unwrap();
    let result = bounded_discovery(&w, 1 << 20, 1 << 20, 4096);
    assert!(result.selected_test.is_some());
    assert_eq!(result.audit["reference_work"], 8192);
    assert_eq!(result.audit["unresolved"]["reference_work_budget"], 1);
    assert_eq!(result.audit["candidate_scan_complete"], false);
    assert!(result.audit["secondary_charged_bytes"].as_u64().unwrap() <= 4096);
    assert!(result.units.len() <= 32);
}
