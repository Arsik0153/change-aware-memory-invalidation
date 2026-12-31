use super::*;
use std::fs;
use tempfile::tempdir;
fn put(root: &std::path::Path, path: &str, text: &str) {
    let path = root.join(path);
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    fs::write(path, text).unwrap();
}
fn run(w: &Workspace, names: &[&str]) -> Value {
    named_context::run(w, json!({"names":names,"max_bytes":16000})).unwrap()
}
#[test]
fn scoped_discovery_keeps_ancestors_and_applies_their_ignores_in_both_profiles() {
    let d = tempdir().unwrap();
    let root = d.path();
    put(root, ".gitignore", "/src/pkg/ignored.py\n");
    put(root, "src/.ignore", "/pkg/excluded/\n!/pkg/.git/\n");
    put(root, "src/pkg/sub/one.py", "def first(): return 1\n");
    put(root, "lib/two.py", "def second(): return 2\n");
    for path in [
        "src/pkg/ignored.py",
        "src/pkg/excluded/three.py",
        "src/pkg/.hidden.py",
        "src/pkg/.git/hidden.py",
        "src/pkg_extra/duplicate.py",
        "src/other.py",
        "lib/two.py.bak",
        "lib/other.py",
    ] {
        put(root, path, "def first(): return 0\n");
    }
    std::os::unix::fs::symlink(root.join("lib"), root.join("src/pkg/link")).unwrap();
    let w = Workspace::new(root).unwrap();
    let paths = json!([
        "./src/pkg/",
        "src/pkg/sub",
        root.join("lib/two.py"),
        "src/pkg/ignored.py",
        "src/pkg/excluded"
    ]);
    let found = tools::find(&w, json!({"paths":paths})).unwrap();
    assert_eq!(found["total"], 2);
    let text = found["text"].as_str().unwrap();
    assert!(text.contains("src/pkg/sub/one.py") && text.contains("lib/two.py"));
    let context =
        named_context::run(&w, json!({"names":["first","second"],"paths":paths})).unwrap();
    assert_eq!(context["context"]["statuses"]["resolved_static"], 2);
}
fn discover(w: &Workspace, paths: Value) -> [Result<Value>; 2] {
    [
        tools::find(w, json!({"paths":paths})),
        named_context::run(w, json!({"names":["first"],"paths":paths})),
    ]
}
#[test]
fn scoped_discovery_preserves_filename_errors_until_a_directory_is_pruned() {
    use std::{ffi::OsStr, os::unix::ffi::OsStrExt};
    let d = tempdir().unwrap();
    let root = d.path();
    put(root, "src/pkg/one.py", "def first(): return 1\n");
    let invalid = OsStr::from_bytes(b"bad-\xff.py");
    fs::create_dir(root.join("src/pkg_more")).unwrap();
    fs::write(root.join("src/pkg_more").join(invalid), "").unwrap();
    let w = Workspace::new(root).unwrap();
    // Filtering just the files would hide the bad name but still walk the sibling tree.
    let sibling = root.join("src/pkg_more");
    assert!(w
        .search_walk(&["src/pkg".into()])
        .unwrap()
        .all(|entry| entry.unwrap().path() != sibling));
    for paths in [json!(["src/pkg"]), json!(["src/pkg/one.py"])] {
        for result in discover(&w, paths) {
            result.unwrap();
        }
    }
    for paths in [json!(["src/pkg_more"]), json!(["src/pkg", ""]), json!([])] {
        for result in discover(&w, paths) {
            assert_eq!(result.unwrap_err(), "non UTF-8 filename");
        }
    }
    // A regular file beside the selection is still seen while enumerating src.
    let bad = root.join("src").join(invalid);
    fs::write(&bad, "").unwrap();
    for result in discover(&w, json!(["src/pkg"])) {
        assert_eq!(result.unwrap_err(), "non UTF-8 filename");
    }
    // As before, a non-UTF-8 directory only fails once it contributes a regular file.
    fs::remove_file(&bad).unwrap();
    fs::create_dir(&bad).unwrap();
    for result in discover(&w, json!(["src/pkg"])) {
        result.unwrap();
    }
    fs::write(bad.join("child.txt"), "").unwrap();
    for result in discover(&w, json!(["src/pkg"])) {
        assert_eq!(result.unwrap_err(), "non UTF-8 filename");
    }
}
#[test]
fn scoped_discovery_preserves_directory_open_errors_but_skips_descendants_and_ignores() {
    use std::os::unix::fs::PermissionsExt;
    let d = tempdir().unwrap();
    let root = d.path();
    put(root, "src/pkg/one.py", "def first(): return 1\n");
    let nested = root.join("src/pkg_more/blocked");
    fs::create_dir_all(&nested).unwrap();
    fs::set_permissions(&nested, fs::Permissions::from_mode(0)).unwrap();
    // Privileged test runners can read mode-000 directories.
    if fs::read_dir(&nested).is_ok() {
        fs::set_permissions(&nested, fs::Permissions::from_mode(0o700)).unwrap();
        return;
    }
    let w = Workspace::new(root).unwrap();
    for result in discover(&w, json!(["src/pkg"])) {
        result.unwrap();
    }
    for paths in [
        json!(["src/pkg_more"]),
        json!([".", "src/pkg_more/blocked"]),
        json!([]),
    ] {
        for result in discover(&w, paths) {
            assert!(result.unwrap_err().contains("src/pkg_more/blocked"));
        }
    }
    fs::set_permissions(&nested, fs::Permissions::from_mode(0o700)).unwrap();
    let sibling = root.join("src/blocked");
    fs::create_dir(&sibling).unwrap();
    fs::set_permissions(&sibling, fs::Permissions::from_mode(0)).unwrap();
    for result in discover(&w, json!(["src/pkg"])) {
        assert!(result.unwrap_err().contains("src/blocked"));
    }
    put(root, "src/.ignore", "/blocked/\n");
    for result in discover(&w, json!(["src/pkg"])) {
        result.unwrap();
    }
    fs::set_permissions(&sibling, fs::Permissions::from_mode(0o700)).unwrap();
}
#[test]
#[cfg(target_os = "linux")]
fn scoped_discovery_preserves_overlong_sibling_directory_errors() {
    let d = tempdir().unwrap();
    let w = Workspace::new(d.path()).unwrap();
    let mut parent = w.root.clone();
    let sibling = "x".repeat(255);
    // Move the subtree into place so the walker can see a directory entry
    // whose full path is too long to pass to read_dir.
    while parent.join(&sibling).as_os_str().len() < libc::PATH_MAX as usize {
        parent.push("p".repeat(200));
    }
    fs::create_dir_all(parent.parent().unwrap()).unwrap();
    let stage = w.root.join("stage");
    put(&stage, "pkg/one.py", "def first(): return 1\n");
    fs::create_dir(stage.join(&sibling)).unwrap();
    fs::rename(&stage, &parent).unwrap();
    let results = discover(&w, json!([parent.join("pkg")]));
    fs::rename(&parent, &stage).unwrap();
    for result in results {
        let error = result.unwrap_err();
        assert!(error.contains(&sibling));
        assert!(error.contains(&format!("os error {}", libc::ENAMETOOLONG)));
    }
}
#[test]
fn root_scope_does_not_bypass_other_path_checks() {
    let d = tempdir().unwrap();
    put(d.path(), "a.py", "def first(): return 1\n");
    std::os::unix::fs::symlink("a.py", d.path().join("link.py")).unwrap();
    std::os::unix::fs::symlink(".", d.path().join("alias")).unwrap();
    let w = Workspace::new(d.path()).unwrap();
    for bad in [
        "missing",
        "link.py",
        "alias",
        "alias/a.py",
        ".git",
        "../outside",
    ] {
        for result in discover(&w, json!([".", bad])) {
            assert!(result.is_err(), "{bad}");
        }
    }
}
#[test]
fn natural_package_alias_and_declared_class_method_return_exact_source_without_execution() {
    let d = tempdir().unwrap();
    let marker = d.path().join("executed");
    put(
        d.path(),
        "src/sample/__init__.py",
        "from .api import Task as Public, work as run\n",
    );
    put(d.path(),"src/sample/api.py",&format!("open({:?}, 'w').write('executed')\n\n@trace\ndef work(value):\n    return value + 1\n\nclass Task:\n    @classmethod\n    async def send(cls, value):\n        return value\n",marker.to_str().unwrap()));
    let w = Workspace::new(d.path()).unwrap();
    let r = run(
        &w,
        &["sample.run", "sample.Public.send", "Task.send", "work"],
    );
    let text = r["text"].as_str().unwrap();
    assert_eq!(r["context"]["statuses"]["resolved_static"], 4);
    assert_eq!(r["context"]["runtime_verified"], false);
    assert!(text.contains("from .api import Task as Public, work as run"));
    assert!(text.contains("definition=work"));
    assert!(text.contains("definition=Task.send kind=async_method"));
    assert!(text.contains("@trace\ndef work(value):\n    return value + 1"));
    assert!(text.contains("language=python"));
    assert!(!marker.exists());
}
#[test]
fn named_order_ignores_unrelated_dynamics_but_never_uses_shadowed_import() {
    let d = tempdir().unwrap();
    put(d.path(), "sample/api.py", "def target():\n    return 7\n");
    let w = Workspace::new(d.path()).unwrap();
    for (source, status, reason) in [
        (
            "from .api import target as public\ndef __getattr__(name): return 1\n",
            "resolved_static",
            "",
        ),
        (
            "from .api import target as public\nif condition:\n    unrelated = 1\n",
            "resolved_static",
            "",
        ),
        (
            "from .api import *\nfrom .api import target as public\n",
            "resolved_static",
            "",
        ),
        (
            "if condition:\n    public = 1\nfrom .api import target as public\n",
            "resolved_static",
            "",
        ),
        (
            "from .api import target as public\nfrom .api import *\n",
            "ambiguous",
            "conditional_or_namespace_write_after_binding",
        ),
        (
            "from .api import target as public\nif condition:\n    public = 1\n",
            "ambiguous",
            "conditional_or_namespace_write_after_binding",
        ),
        (
            "from .api import target as public\npublic = other\n",
            "unresolved",
            "assignment_binding",
        ),
        (
            "from .api import target as public\ndel public\n",
            "unresolved",
            "deleted_binding",
        ),
        (
            "def __getattr__(name): return 1\n",
            "unresolved",
            "dynamic_export_not_resolved",
        ),
    ] {
        put(d.path(), "sample/__init__.py", source);
        let r = run(&w, &["sample.public"]);
        let text = r["text"].as_str().unwrap();
        assert!(
            text.contains(&format!("status={status}")),
            "{source}\n{text}"
        );
        if !reason.is_empty() {
            assert!(text.contains(reason), "{text}");
        }
        if status != "resolved_static" {
            assert!(!text.contains("status=resolved_static"));
        }
    }
}
#[test]
fn redefined_classes_do_not_inherit_old_body_and_inherited_methods_are_unresolved() {
    let d = tempdir().unwrap();
    put(
        d.path(),
        "sample/__init__.py",
        "from .api import Child, Repeated\n",
    );
    put(d.path(),"sample/api.py","class Base:\n    def send(self): return 1\nclass Child(Base):\n    pass\nclass Repeated:\n    def send(self): return 2\nclass Repeated:\n    def other(self): return 3\n");
    let w = Workspace::new(d.path()).unwrap();
    let r = run(&w, &["sample.Child.send", "sample.Repeated.send"]);
    let text = r["text"].as_str().unwrap();
    assert!(text.contains("inherited_member_not_resolved"));
    assert!(text.contains("member_not_declared"));
    assert!(!text.contains("status=resolved_static"));
    assert!(!text.contains("definition=Base.send"));
}
#[test]
fn exact_roots_module_aliases_namespace_and_cycles_have_honest_status() {
    let d = tempdir().unwrap();
    put(
        d.path(),
        "sample/__init__.py",
        "import sample.api as impl\nfrom . import api\ndef __getattr__(name): return 1\n",
    );
    put(
        d.path(),
        "sample/api.py",
        "def target():\n    return 'root'\n",
    );
    put(d.path(), "namespace/api.py", "def target(): return 2\n");
    put(d.path(), "cycle/__init__.py", "from .other import target\n");
    put(d.path(), "cycle/other.py", "from . import target\n");
    let w = Workspace::new(d.path()).unwrap();
    let r = run(
        &w,
        &[
            "sample.impl.target",
            "sample.api.target",
            "namespace.api.target",
            "cycle.target",
            "unknown.target",
        ],
    );
    let text = r["text"].as_str().unwrap();
    assert_eq!(r["context"]["statuses"]["resolved_static"], 3, "{text}");
    assert!(text.contains("binding_cycle"), "{text}");
    assert!(text.contains("requested=unknown.target status=unresolved"));
    put(
        d.path(),
        "src/sample/__init__.py",
        "def target(): return 'src'\n",
    );
    let r = run(&w, &["sample.api.target"]);
    assert!(r["text"]
        .as_str()
        .unwrap()
        .contains("source_root_ambiguity"));
    let r = named_context::run(&w, json!({"names":["sample.target"],"paths":["src"]})).unwrap();
    assert_eq!(r["context"]["statuses"]["resolved_static"], 1);
    assert!(r["text"].as_str().unwrap().contains("return 'src'"));
}
#[test]
fn budgets_apply_to_entire_call_and_never_promote_candidates_to_unique() {
    let d = tempdir().unwrap();
    for i in 0..18 {
        put(d.path(), &format!("m{i:02}.py"), "def target(): return 1\n");
    }
    let w = Workspace::new(d.path()).unwrap();
    let r = run(&w, &["target", "m17.target"]);
    let text = r["text"].as_str().unwrap();
    assert!(text.contains("requested=target status=candidate"), "{text}");
    assert!(text.contains("requested=m17.target status=deferred reason=module_budget"));
    assert_eq!(r["context"]["loaded_modules"], 16);
    assert!(!text.contains("status=resolved_static"));
}
#[test]
fn partial_source_pagination_and_link_freshness_remain_explicit() {
    let d = tempdir().unwrap();
    put(
        d.path(),
        "sample/__init__.py",
        "from .api import target as public\n",
    );
    put(
        d.path(),
        "sample/api.py",
        &format!("def target():\n{}", "    value = 1\n".repeat(100)),
    );
    put(
        d.path(),
        "other.py",
        &format!(
            "def tiny():\n    value = '{}'\n    return 2\n",
            "x".repeat(300)
        ),
    );
    let w = Workspace::new(d.path()).unwrap();
    let args = json!({"names":["sample.public","other.tiny"],"max_bytes":1024});
    let r = named_context::run(&w, args.clone()).unwrap();
    let text = r["text"].as_str().unwrap();
    assert!(text.contains("definition_complete=false"), "{text}");
    assert!(text.contains("source_omitted=true"));
    assert!(text.contains("sha256="));
    assert_eq!(r["returned"], 1);
    assert_eq!(r["total"], 2);
    let mut next = args.clone();
    next["cursor"] = r["continuation"].clone();
    let second = named_context::run(&w, next.clone()).unwrap();
    assert!(second["text"].as_str().unwrap().contains("return 2"));
    assert!(second["continuation"].is_null());
    // Same-size change to a binding proof invalidates the plan despite unchanged target body.
    put(
        d.path(),
        "sample/__init__.py",
        "from .apI import target as public\n",
    );
    assert!(named_context::run(&w, next).unwrap_err().contains("stale"));
    put(d.path(), "broken.py", "def broken(:\n");
    let r = run(&w, &["broken.broken"]);
    assert!(r["text"].as_str().unwrap().contains("parse_error"));
    assert!(!r["text"]
        .as_str()
        .unwrap()
        .contains("status=resolved_static"));
}
#[test]
fn class_mutations_and_assignments_are_conservative_but_annotations_do_not_bind() {
    let d = tempdir().unwrap();
    let w = Workspace::new(d.path()).unwrap();
    for (suffix, status) in [
        ("Task: object\n", "resolved_static"),
        ("Task.send = replacement\n", "unresolved"),
        ("del Task.send\n", "unresolved"),
        ("del Task.send, other\n", "unresolved"),
        ("Task = replacement\n", "unresolved"),
        ("if condition:\n    Task = replacement\n", "ambiguous"),
    ] {
        put(
            d.path(),
            "api.py",
            &format!("class Task:\n    def send(self): return 1\n{suffix}"),
        );
        let r = run(&w, &["api.Task.send"]);
        assert!(
            r["text"]
                .as_str()
                .unwrap()
                .contains(&format!("status={status}")),
            "{r}"
        );
    }
}

#[test]
fn comment_only_suite_is_not_claimed_as_a_complete_definition() {
    let d = tempdir().unwrap();
    put(
        d.path(),
        "invalid.py",
        "def target():\n    # no statement\n",
    );
    let w = Workspace::new(d.path()).unwrap();
    let r = run(&w, &["invalid.target"]);
    assert!(r["text"].as_str().unwrap().contains("unresolved_body"));
    assert!(!r["text"]
        .as_str()
        .unwrap()
        .contains("definition_complete=true"));
}

#[test]
fn replaced_root_fails_before_context_discovery() {
    let d = tempdir().unwrap();
    let root = d.path().join("root");
    fs::create_dir(&root).unwrap();
    put(&root, "api.py", "def target(): return 1\n");
    let w = Workspace::new(&root).unwrap();
    fs::rename(&root, d.path().join("old")).unwrap();
    fs::create_dir(&root).unwrap();
    put(&root, "replacement.py", "def replacement(): return 2\n");
    assert!(named_context::run(&w, json!({"names":["replacement"]}))
        .unwrap_err()
        .contains("root"));
}
