use super::*;
use crate::workspace::Workspace;
use std::cell::Cell;
use std::fs;
use tempfile::tempdir;

#[derive(Clone, Copy, Default)]
struct Trace {
    attempts: usize,
    reused: usize,
    timeout_at: Option<usize>,
}

thread_local! {
    static TRACE: Cell<Option<Trace>> = const { Cell::new(None) };
}

pub(crate) fn trace<T>(timeout_at: Option<usize>, run: impl FnOnce() -> T) -> (T, usize, usize) {
    TRACE.with(|slot| {
        assert!(slot.get().is_none());
        slot.set(Some(Trace {
            timeout_at,
            ..Default::default()
        }));
        let result = run();
        let trace = slot.take().unwrap();
        (result, trace.attempts, trace.reused)
    })
}

// Inject the same None returned by a parser deadline without relying on timing.
pub(super) fn parse(parser: &mut Parser, text: &str) -> Option<Tree> {
    let timeout = TRACE.with(|slot| {
        let Some(mut trace) = slot.get() else {
            return false;
        };
        trace.attempts += 1;
        slot.set(Some(trace));
        trace.timeout_at == Some(trace.attempts)
    });
    if timeout {
        return None;
    }
    parser.parse(text, None)
}

pub(super) fn record_reuse() {
    TRACE.with(|slot| {
        if let Some(mut trace) = slot.get() {
            trace.reused += 1;
            slot.set(Some(trace));
        }
    });
}

#[test]
fn ranked_parse_requires_both_path_and_current_bytes_and_is_consumed_once() {
    let dir = tempdir().unwrap();
    let w = Workspace::new(dir.path()).unwrap();
    let original = "def alpha(): return 1\r\n";
    for path in ["a.py", "b.py"] {
        fs::write(dir.path().join(path), original).unwrap();
    }
    let mut parser = Resolver::default();
    let rank = w.read("a.py").unwrap();
    let defs = parser.resolve_ranked("a.py", &rank, true).unwrap();
    assert_eq!(defs[0].name, "alpha");
    let mut analyze = |path| {
        let source = w.read(path).unwrap();
        trace(None, || {
            let analysis = parser.analyze(path, &source).unwrap();
            analysis.definitions[0].name.clone()
        })
    };
    assert_eq!(analyze("b.py"), ("alpha".to_owned(), 1, 0));
    fs::write(dir.path().join("a.py"), original.replace("alpha", "bravo")).unwrap();
    assert_eq!(analyze("a.py"), ("bravo".to_owned(), 1, 0));
    fs::write(dir.path().join("a.py"), original).unwrap();
    assert_eq!(analyze("a.py"), ("alpha".to_owned(), 0, 1));
    assert_eq!(analyze("a.py"), ("alpha".to_owned(), 1, 0));
}

#[test]
fn ranked_parse_caps_are_aggregate_and_leave_ordinary_analysis_available() {
    let dir = tempdir().unwrap();
    let w = Workspace::new(dir.path()).unwrap();
    let small = "def one(): pass\n";
    let cases = [
        vec![small.to_owned(); MAX_RANKED_TREES],
        vec![
            small.to_owned(),
            format!("#{}", "x".repeat(MAX_RANKED_BYTES - small.len() - 1)),
        ],
        vec![small.to_owned(), small.repeat(MAX_RANKED_DEFINITIONS - 1)],
    ];
    for inputs in cases {
        let mut parser = Resolver::default();
        for (i, text) in inputs.iter().enumerate() {
            let path = format!("p{i}.py");
            fs::write(dir.path().join(&path), text).unwrap();
            let source = w.read(&path).unwrap();
            let defs = parser.resolve_ranked(&path, &source, true).unwrap();
            assert!(matches!(defs, Cow::Borrowed(_)));
        }
        fs::write(dir.path().join("last.py"), small).unwrap();
        let last = w.read("last.py").unwrap();
        let defs = parser.resolve_ranked("last.py", &last, true).unwrap();
        assert!(matches!(defs, Cow::Owned(_)));
        assert_eq!(parser.ranked.len(), inputs.len());
        let (analysis, attempts, reused) = trace(None, || parser.analyze("last.py", &last));
        assert_eq!(analysis.unwrap().definitions[0].name, "one");
        assert_eq!((attempts, reused), (1, 0));
    }
}

#[test]
fn ranked_parse_failures_never_supply_syntax_to_the_planner() {
    let dir = tempdir().unwrap();
    let w = Workspace::new(dir.path()).unwrap();
    let mut parser = Resolver::default();
    for (text, reason) in [
        ("def broken(:\n", "parse_error"),
        ("def empty():\n    # comment only\n", "unresolved_body"),
    ] {
        fs::write(dir.path().join("m.py"), text).unwrap();
        let source = w.read("m.py").unwrap();
        assert_eq!(
            parser.resolve_ranked("m.py", &source, true).unwrap_err(),
            reason
        );
        assert!(parser.ranked.is_empty());
        assert_eq!(parser.analyze("m.py", &source).err(), Some(reason));
    }
    fs::write(dir.path().join("m.py"), "def good(): pass\n").unwrap();
    let source = w.read("m.py").unwrap();
    let (reason, attempts, reused) = trace(Some(1), || {
        parser.resolve_ranked("m.py", &source, true).unwrap_err()
    });
    assert_eq!((reason, attempts, reused), ("parser_time_limit", 1, 0));
    assert!(parser.ranked.is_empty());
    let analysis = parser.analyze("m.py", &source).unwrap();
    assert_eq!(analysis.definitions[0].name, "good");
}
