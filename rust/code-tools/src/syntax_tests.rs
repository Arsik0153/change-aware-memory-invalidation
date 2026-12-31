use super::*;
use crate::syntax::{Resolution, Resolver};
use std::fs;
use tempfile::tempdir;
fn call(w: &Workspace, name: &str, args: Value) -> Result<Value> {
    match name {
        "find" => tools::find(w, args),
        "read" => tools::read(w, args),
        _ => unreachable!(),
    }
}

#[test]
fn python_spans_cover_decorators_async_methods_nested_and_exact_end() {
    let source="@outer(\n    'λ',\n)\nclass Container:\n    @classmethod\n    @decorate\n    async def method(\n        cls, value,\n    ):\n        def nested():\n            return value\n        return nested()\n\ndef after():\n    return 'outside'";
    let mut resolver = Resolver::default();
    let Resolution::Parsed(defs) = resolver.resolve("module.py", source) else {
        panic!("Python parse failed")
    };
    let class = defs.iter().find(|d| d.qualname == "Container").unwrap();
    assert_eq!(class.kind, "class");
    assert!(source[class.start_byte..class.end_byte].starts_with("@outer("));
    assert!(!source[class.start_byte..class.end_byte].contains("def after"));
    let method = defs
        .iter()
        .find(|d| d.qualname == "Container.method")
        .unwrap();
    assert_eq!(method.kind, "async_method");
    let exact = &source[method.start_byte..method.end_byte];
    assert!(exact.starts_with("    @classmethod\n    @decorate\n    async def method("));
    assert!(exact.ends_with("        return nested()\n"));
    assert_eq!(method.start_line, 4);
    assert_eq!(method.end_line, 12);
    let nested = defs
        .iter()
        .find(|d| d.qualname == "Container.method.nested")
        .unwrap();
    assert_eq!(nested.kind, "function");
    assert_eq!(
        &source[nested.start_byte..nested.end_byte],
        "        def nested():\n            return value\n"
    );
    let after = defs.iter().find(|d| d.qualname == "after").unwrap();
    assert_eq!(
        &source[after.start_byte..after.end_byte],
        "def after():\n    return 'outside'"
    );
}
#[test]
fn auto_delivers_complete_definition_from_large_file_and_defers_other_matches() {
    let d = tempdir().unwrap();
    let target =
        "@decorate\ndef compute(\n    value,\n):\n    answer = value + 1\n    return answer\n";
    fs::write(
        d.path().join("module.py"),
        format!(
            "{}\n{target}\ndef test_compute():\n    return compute(1)\n",
            "# padding\n".repeat(400)
        ),
    )
    .unwrap();
    fs::write(
        d.path().join("guide.rst"),
        "Use compute(value) in examples.\n",
    )
    .unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let args = json!({"queries":["compute"],"max_bytes":4096});
    let r = call(&w, "find", args.clone()).unwrap();
    let text = r["text"].as_str().unwrap();
    assert!(text.contains(target));
    assert!(text.contains("definition=compute kind=function"));
    assert!(text.contains("definition_complete=true"));
    assert!(!text.contains("def test_compute"));
    assert!(!text.contains("guide.rst"));
    assert!(r["details"]["deferred_results"].as_u64().unwrap() > 0);
    assert!(!r["continuation"].is_null());
    let mut input = args.clone();
    let mut tail = String::new();
    let mut cursor = r["continuation"].clone();
    while !cursor.is_null() {
        input["cursor"] = cursor;
        let r = call(&w, "find", input.clone()).unwrap();
        tail.push_str(r["text"].as_str().unwrap());
        cursor = r["continuation"].clone();
    }
    assert!(tail.contains("def test_compute"));
    assert!(tail.contains("guide.rst"));
    let lines = call(
        &w,
        "find",
        json!({"view":"lines","queries":["def compute("],"context":0}),
    )
    .unwrap();
    assert!(!lines["text"].as_str().unwrap().contains("return answer"));
}
#[test]
fn nested_hits_keep_query_sets_and_priority_order_across_find_pages() {
    let d = tempdir().unwrap();
    let source = "@mark
class C:
    def hidden(self):
        return inner_hit
    def chosen(self):
        return own_hit
    trailing = tail_hit
@mark
def later():
    pass
outside_hit = 1
";
    fs::write(d.path().join("nested.py"), source).unwrap();
    let w = Workspace::new(d.path()).unwrap();
    for (view, expected) in [
        (
            "auto",
            vec![
                "{1, 4}\ndefinition=C.chosen ",
                "{2, 3, 5}\ndefinition=C ",
                "{2}\ndefinition=later ",
                "{6}\nview=lines definition_complete=false reason=non_declaration_match",
            ],
        ),
        (
            "definition",
            vec![
                "{1, 4}\ndefinition=C.chosen ",
                "{2, 5}\ndefinition=C ",
                "{3}\ndefinition=C.hidden ",
                "{2}\ndefinition=later ",
                "{6}\nview=lines definition_complete=false reason=non_declaration_match",
            ],
        ),
    ] {
        let mut args = json!({
            "view":view, "max_results":1, "context":0,
            "queries":["chosen", "@mark", "inner_hit", "own_hit", "tail_hit", "outside_hit"]
        });
        for (page, prefix) in expected.iter().enumerate() {
            let result = call(&w, "find", args.clone()).unwrap();
            let text = result["text"].as_str().unwrap();
            assert!(
                text.starts_with(&format!("queries={prefix}")),
                "{view}: {text}"
            );
            assert_eq!(result["details"]["matched_lines"], 7);
            assert_eq!(result["total"], expected.len());
            args["cursor"] = result["continuation"].clone();
            assert_eq!(args["cursor"].is_null(), page + 1 == expected.len());
        }
    }
}
#[test]
fn body_hits_remain_lines_in_auto_and_expand_only_in_definition_view() {
    let d = tempdir().unwrap();
    let body = format!(
        "def owner():\n{}    target_call()\n{}",
        "    # before\n".repeat(30),
        "    # after\n".repeat(30)
    );
    fs::write(d.path().join("large.py"), &body).unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let auto = call(&w, "find", json!({"queries":["target_call"],"context":0})).unwrap();
    assert!(auto["text"]
        .as_str()
        .unwrap()
        .contains("reason=non_declaration_match"));
    assert!(!auto["text"]
        .as_str()
        .unwrap()
        .contains("definition_complete=true"));
    let explicit = call(
        &w,
        "find",
        json!({"view":"definition","queries":["target_call"],"context":0}),
    )
    .unwrap();
    assert!(explicit["text"]
        .as_str()
        .unwrap()
        .contains("definition=owner"));
    assert!(explicit["text"]
        .as_str()
        .unwrap()
        .contains("definition_complete=true"));
}
#[test]
fn malformed_unsupported_and_over_budget_are_exact_partial_fallbacks() {
    let d = tempdir().unwrap();
    fs::write(d.path().join("bad.py"), "def broken(\n  pass\n").unwrap();
    fs::write(
        d.path().join("foreign.ts"),
        "function broken() { return 1; }\n",
    )
    .unwrap();
    fs::write(
        d.path().join("big.py"),
        format!("def big():\n{}", "    result = 1\n".repeat(100)),
    )
    .unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let bad = call(
        &w,
        "find",
        json!({"queries":["def broken"],"paths":["bad.py"]}),
    )
    .unwrap();
    assert!(bad["text"].as_str().unwrap().contains("reason=parse_error"));
    assert!(!bad["text"]
        .as_str()
        .unwrap()
        .contains("definition_complete=true"));
    let unsupported = call(
        &w,
        "find",
        json!({"queries":["broken"],"paths":["foreign.ts"]}),
    )
    .unwrap();
    assert!(unsupported["text"]
        .as_str()
        .unwrap()
        .contains("reason=unsupported_language"));
    let big = call(
        &w,
        "find",
        json!({"queries":["def big"],"max_bytes":1024,"context":0}),
    )
    .unwrap();
    assert!(big["text"]
        .as_str()
        .unwrap()
        .contains("reason=definition_over_budget"));
    assert!(big["text"].as_str().unwrap().contains("definition=big"));
    assert!(!big["text"]
        .as_str()
        .unwrap()
        .contains("definition_complete=true"));
    assert!(big["text"].as_str().unwrap().contains("def big():"));
}
#[test]
fn read_expansion_is_explicit_hash_guarded_and_cursor_modes_are_bound() {
    let d = tempdir().unwrap();
    fs::write(
        d.path().join("a.py"),
        "@deco\ndef f(\n    value,\n):\n    return value\n\ndef g():\n    return 2\n",
    )
    .unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let lines = call(
        &w,
        "read",
        json!({"files":[{"path":"a.py","start_line":2,"end_line":2}]}),
    )
    .unwrap();
    assert!(!lines["text"].as_str().unwrap().contains("return value"));
    let full = call(
        &w,
        "read",
        json!({"view":"definition","files":[{"path":"a.py","start_line":3}]}),
    )
    .unwrap();
    let text = full["text"].as_str().unwrap();
    assert!(text.contains("@deco\ndef f("));
    assert!(text.contains("    return value\n"));
    assert!(!text.contains("def g"));
    assert!(text.contains("definition_complete=true"));
    let cross = call(
        &w,
        "read",
        json!({"view":"definition","files":[{"path":"a.py","start_line":2,"end_line":8}]}),
    )
    .unwrap();
    assert!(cross["text"]
        .as_str()
        .unwrap()
        .contains("reason=range_crosses_definition"));
    assert!(cross["text"].as_str().unwrap().contains("def g"));
    let hash = w.read("a.py").unwrap().hash;
    fs::write(d.path().join("a.py"), "def changed(): pass\n").unwrap();
    assert!(call(
        &w,
        "read",
        json!({"view":"definition","files":[{"path":"a.py","expected_sha256":hash}]})
    )
    .is_err());
    let d = tempdir().unwrap();
    fs::write(
        d.path().join("a.py"),
        "def f(): return 1\ndef test_f(): return f()\n",
    )
    .unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let first = call(&w, "find", json!({"queries":["f"]})).unwrap();
    assert!(!first["continuation"].is_null());
    assert!(call(
        &w,
        "find",
        json!({"view":"lines","queries":["f"],"cursor":first["continuation"]})
    )
    .unwrap_err()
    .contains("mismatched"));
}

#[test]
fn changed_fallback_plan_invalidates_continuation_on_identical_source() {
    let first = vec![
        "view=lines reason=parser_time_limit\npartial source\n".to_owned(),
        "later source\n".to_owned(),
    ];
    let page = tools::page(
        &first,
        &[2, 2],
        None,
        1,
        1024,
        "same-request",
        "same-source-hash",
        json!({}),
    )
    .unwrap();
    let cursor = page["continuation"].as_str().unwrap();
    let changed = vec![
        "definition=f definition_complete=true\ncomplete source\n".to_owned(),
        "later source\n".to_owned(),
    ];
    assert!(tools::page(
        &changed,
        &[0, 2],
        Some(cursor),
        1,
        1024,
        "same-request",
        "same-source-hash",
        json!({})
    )
    .unwrap_err()
    .contains("stale"));
    let next = tools::page(
        &first,
        &[2, 2],
        Some(cursor),
        1,
        1024,
        "same-request",
        "same-source-hash",
        json!({}),
    )
    .unwrap();
    assert_eq!(next["text"], "later source\n");
}

#[test]
fn crlf_and_missing_final_newline_are_preserved_and_parse_size_is_bounded() {
    let source = "@deco\r\nasync def unicode_name():\r\n    return 'λ'";
    let Resolution::Parsed(defs) = Resolver::default().resolve("module.py", source) else {
        panic!("CRLF parse failed")
    };
    assert_eq!(defs.len(), 1);
    assert_eq!(defs[0].start_byte, 0);
    assert_eq!(defs[0].end_byte, source.len());
    assert_eq!(defs[0].end_line, 3);
    let large = format!(
        "def candidate():\n    return 1\n{}",
        "# padding\n".repeat(110000)
    );
    assert!(matches!(
        Resolver::default().resolve("module.py", &large),
        Resolution::Fallback("parser_size_limit")
    ));
}
