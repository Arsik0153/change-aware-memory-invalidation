//! Exercise the opt-in catalog and tool over the same stdio transport as OpenCode.
use serde_json::{json, Value};
use std::{
    fs,
    io::{BufRead, BufReader, Write},
    os::unix::fs::symlink,
    path::Path,
    process::{Child, ChildStdout, Command, Stdio},
};
use tempfile::tempdir;

fn command(root: &Path) -> Command {
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_cami-code-tools"));
    cmd.arg("--root")
        .arg(root.join("work"))
        .arg("--history-root")
        .arg(root.join("archive"));
    cmd
}

struct Server {
    child: Child,
    out: BufReader<ChildStdout>,
}

impl Server {
    fn new(root: &Path, focus: bool) -> Self {
        fs::create_dir_all(root.join("work")).unwrap();
        let mut cmd = command(root);
        if focus {
            cmd.arg("--focus");
        }
        let mut child = cmd
            .args(["--profile", "working-set"])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let out = BufReader::new(child.stdout.take().unwrap());
        let mut server = Self { child, out };
        server.call(
            "initialize",
            json!({"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{}}),
        );
        writeln!(
            server.child.stdin.as_mut().unwrap(),
            "{}",
            json!({"jsonrpc":"2.0","method":"notifications/initialized"})
        )
        .unwrap();
        server
    }

    fn call(&mut self, method: &str, params: Value) -> Value {
        let request = json!({"jsonrpc":"2.0","id":1,"method":method,"params":params});
        writeln!(self.child.stdin.as_mut().unwrap(), "{request}").unwrap();
        let mut line = String::new();
        self.out.read_line(&mut line).unwrap();
        let response = serde_json::from_str::<Value>(&line).unwrap();
        response["result"].clone()
    }

    fn focus(&mut self, args: Value, error: bool) -> String {
        let result = self.call("tools/call", json!({"name":"code_focus","arguments":args}));
        assert_eq!(result["isError"], error, "{result}");
        result["content"][0]["text"].as_str().unwrap().to_string()
    }
}
impl Drop for Server {
    fn drop(&mut self) {
        drop(self.child.stdin.take());
        self.child.wait().unwrap();
    }
}

#[test]
fn cli_requires_explicit_mcp_working_set_and_only_appends_one_tool() {
    let d = tempdir().unwrap();
    let mut plain = Server::new(d.path(), false);
    let catalog = plain.call("tools/list", json!({}));
    assert_eq!(catalog["tools"].as_array().unwrap().len(), 4);
    assert_eq!(
        plain.focus(json!({"names":["parse"]}), true),
        "unknown tool"
    );
    let mut enabled = Server::new(d.path(), true);
    let mut extended = enabled.call("tools/list", json!({}));
    let focus = extended["tools"].as_array_mut().unwrap().pop().unwrap();
    assert_eq!(extended, catalog);
    assert_eq!(focus["name"], "code_focus");
    assert_eq!(focus["annotations"]["readOnlyHint"], true);
    assert_eq!(
        focus["inputSchema"]["properties"]["max_bytes"]["default"],
        7168
    );
    for args in [
        vec!["--focus"],
        vec!["--profile", "context", "--focus"],
        vec!["--profile", "compatibility", "--focus"],
        vec!["--profile", "working-set", "--focus", "--focus"],
        vec!["--profile", "working-set", "--retention-stdio", "--focus"],
    ] {
        let output = command(d.path()).args(&args).output().unwrap();
        assert!(!output.status.success(), "{args:?}");
    }
}

#[test]
fn finds_exact_live_scopes_stubs_and_test_calls_without_execution() {
    let d = tempdir().unwrap();
    let mut s = Server::new(d.path(), true);
    let work = d.path().join("work");
    let marker = d.path().join("executed");
    let method = "    @trace\r\n    async def send(self):\r\n        return '✓'\r\n";
    let original = format!(
        "open({marker:?}, 'w')\nclass Client:\n{method}class Other:\n    def send(self): return 'wrong scope'\ndef send_more(): return 'wrong name'\n"
    );
    fs::write(work.join("api.py"), &original).unwrap();
    fs::write(
        work.join("api.pyi"),
        "class Client:\n    async def send(self) -> str: ...\n",
    )
    .unwrap();
    fs::write(
        work.join("test_api.py"),
        "from api import Client\nassert send_more()\nassert await c.send() == '✓'\n",
    )
    .unwrap();
    let args = json!({"names":["package.Client.send","Client.send"]});
    let text = s.focus(args.clone(), false);
    assert_eq!(text.matches(method).count(), 1, "{text}");
    assert!(text.contains("async_method Client.send \"api.py\":3-5"));
    assert!(text.contains("stub Client.send \"api.pyi\":2-2"));
    assert!(text.contains("test \"test_api.py\":3\nassert await c.send()"));
    assert!(!text.contains("wrong") && !text.contains("send_more"));
    assert!(!marker.exists());
    assert_eq!(fs::read_to_string(work.join("api.py")).unwrap(), original);
    fs::write(work.join("api.py"), original.replace('✓', "new")).unwrap();
    assert!(s.focus(args, false).contains("return 'new'"));
}

#[test]
fn new_method_shows_only_direct_methods_and_unparsed_signatures_are_candidates() {
    let d = tempdir().unwrap();
    let mut s = Server::new(d.path(), true);
    let work = d.path().join("work");
    let code = format!(
        "class Foo:\n    def first(self): pass\n    class Inner:\n        def hidden(self): pass\n    def last(self): return '{}'\ndef bar():\n    return 17\n",
        "x".repeat(900)
    );
    fs::write(work.join("api.py"), code).unwrap();
    fs::write(
        work.join("api.pyi"),
        "broken = )\ndef bar(\n    x: str,\n) -> int: ...\ndef unrelated(): ...\n",
    )
    .unwrap();
    let text = s.focus(json!({"names":["Foo.new_method","api.bar"]}), false);
    assert!(
        text.contains("class Foo \"api.py\":1-5\nclass Foo:\nmethods: first:2 last:5"),
        "{text}"
    );
    assert!(text.contains("function bar \"api.py\":6-7\ndef bar():\n    return 17"));
    assert!(text.contains("candidate bar \"api.pyi\":2-4\ndef bar(\n    x: str,\n) -> int: ..."));
    assert!(!text.contains("hidden") && !text.contains("unrelated"));
}

#[test]
fn discovery_excludes_ignored_hidden_links_non_text_and_replaced_roots() {
    let d = tempdir().unwrap();
    let mut s = Server::new(d.path(), true);
    let work = d.path().join("work");
    let secret = "def target(): return 'SECRET'\n";
    fs::write(work.join(".gitignore"), "blocked.py\n!.hidden.py\n").unwrap();
    fs::write(work.join(".ignore"), "private.pyi\n").unwrap();
    for file in ["blocked.py", "private.pyi", ".hidden.py", "other.txt"] {
        fs::write(work.join(file), secret).unwrap();
    }
    fs::create_dir(work.join(".private")).unwrap();
    fs::write(work.join(".private/source.py"), secret).unwrap();
    fs::create_dir(d.path().join("outside")).unwrap();
    fs::write(d.path().join("outside/source.py"), secret).unwrap();
    symlink("../outside/source.py", work.join("linked.py")).unwrap();
    symlink("../outside", work.join("linked")).unwrap();
    for (name, byte) in [("nul.py", 0), ("invalid.pyi", 0xff)] {
        let mut bytes = secret.as_bytes().to_vec();
        bytes.push(byte);
        fs::write(work.join(name), bytes).unwrap();
    }
    fs::write(work.join("huge.py"), secret).unwrap();
    fs::OpenOptions::new()
        .write(true)
        .open(work.join("huge.py"))
        .unwrap()
        .set_len(4194305)
        .unwrap();
    let args = json!({"names":["target"]});
    let text = s.focus(args.clone(), false);
    assert!(
        text.contains("No matching source") && text.contains("\"skipped_count\":3"),
        "{text}"
    );
    assert!(!text.contains("SECRET"));
    fs::rename(&work, d.path().join("old")).unwrap();
    fs::create_dir(&work).unwrap();
    assert!(s.focus(args, true).contains("root was replaced"));
}

#[test]
fn rejects_paths_patterns_invalid_names_and_out_of_budget_requests() {
    let d = tempdir().unwrap();
    let mut s = Server::new(d.path(), true);
    for args in [
        json!({}),
        json!([["target"], 512]),
        json!({"names":[]}),
        json!({"names":vec!["f";9]}),
        json!({"names":["../target"]}),
        json!({"names":["a..b"]}),
        json!({"names":["a.*"]}),
        json!({"names":["a".repeat(257)]}),
        json!({"names":["a"],"paths":[".hidden"]}),
        json!({"names":["a"],"max_bytes":511}),
        json!({"names":["a"],"max_bytes":8193}),
    ] {
        s.focus(args, true);
    }
}

#[test]
fn work_and_output_are_bounded_with_visible_partial_fallbacks() {
    let d = tempdir().unwrap();
    let mut s = Server::new(d.path(), true);
    let work = d.path().join("work");
    let padding = format!("    # {}\n", "🕊".repeat(30)).repeat(50);
    let code = format!("def café():\n{padding}    return '末'\n");
    fs::write(work.join("a.py"), code).unwrap();
    for i in 0..25 {
        fs::write(work.join(format!("b{i}.py")), "def café(): return 1\n").unwrap();
    }
    for max in [512, 1024, 7168, 8192] {
        let text = s.focus(json!({"names":["café"],"max_bytes":max}), false);
        assert!(text.len() <= max);
        assert!(
            text.contains("def café():") && text.contains("...\n") && text.contains("return '末'"),
            "{text}"
        );
        assert!(
            text.contains("\"status\":\"partial\"")
                && text.contains("code_read")
                && text.contains("code_context")
        );
        assert!(text.contains("\"skipped_count\":2"));
    }
}

#[test]
fn selects_test_examples_per_name_and_parses_bom_and_stubs_under_tests() {
    let d = tempdir().unwrap();
    let mut s = Server::new(d.path(), true);
    let work = d.path().join("work");
    fs::create_dir(work.join("tests")).unwrap();
    fs::write(work.join("api.py"), "\u{feff}def send(): pass\n").unwrap();
    fs::write(
        work.join("test_api.pyi"),
        "\u{feff}def send() -> None: ...\n",
    )
    .unwrap();
    fs::write(work.join("tests/fixture.pyi"), "def recv() -> bytes: ...\n").unwrap();
    fs::write(
        work.join("tests/test_api.py"),
        "send(1)\nsend(2)\nsend(3)\nrecv()\n",
    )
    .unwrap();
    for names in [["send", "recv"], ["recv", "send"]] {
        let text = s.focus(json!({"names":names}), false);
        assert!(text.contains("function send \"api.py\":1-1"), "{text}");
        assert!(text.contains("stub send \"test_api.pyi\":1-1"), "{text}");
        assert!(
            text.contains("stub recv \"tests/fixture.pyi\":1-1"),
            "{text}"
        );
        assert!(
            text.contains("test \"tests/test_api.py\":1\nsend(1)"),
            "{text}"
        );
        assert!(
            text.contains("test \"tests/test_api.py\":4\nrecv()"),
            "{text}"
        );
        assert!(text.matches("test \"").count() <= 3);
    }
}

#[test]
fn refuses_indirect_or_oversized_ignore_rules_without_disclosing_files() {
    let d = tempdir().unwrap();
    let mut s = Server::new(d.path(), true);
    let work = d.path().join("work");
    let outside = d.path().join("outside");
    fs::write(&outside, "other.py\n").unwrap();
    fs::create_dir_all(work.join("sub/.git/info")).unwrap();
    fs::write(work.join("sub/api.py"), "def target(): return 'secret'\n").unwrap();
    let args = json!({"names":["target"]});
    for name in ["sub/.ignore", "sub/.gitignore", "sub/.git/info/exclude"] {
        let file = work.join(name);
        symlink(&outside, &file).unwrap();
        let err = s.focus(args.clone(), true);
        assert!(
            err.contains("cannot load") && !err.contains("secret"),
            "{err}"
        );
        fs::remove_file(file).unwrap();
    }
    symlink("sub/.git", work.join(".git")).unwrap();
    s.focus(args.clone(), true);
    fs::remove_file(work.join(".git")).unwrap();
    fs::write(work.join(".git"), "gitdir: ../outside\n").unwrap();
    assert!(s.focus(args.clone(), false).contains("secret"));
    fs::File::create(work.join(".ignore"))
        .unwrap()
        .set_len(1048577)
        .unwrap();
    assert!(s.focus(args, true).contains("1 MiB"));
}

#[test]
fn local_ignore_precedence_is_scoped_to_ancestors() {
    let d = tempdir().unwrap();
    let mut s = Server::new(d.path(), true);
    let work = d.path().join("work");
    fs::create_dir_all(work.join(".git/info")).unwrap();
    fs::create_dir_all(work.join("pkg/cache")).unwrap();
    fs::write(work.join(".git/info/exclude"), "private.py\nkeep.py\n").unwrap();
    fs::write(work.join(".gitignore"), "!keep.py\nvisible.py\n").unwrap();
    fs::write(work.join(".ignore"), "private2.py\n").unwrap();
    fs::write(
        work.join("pkg/.gitignore"),
        "!visible.py\n!private2.py\n/cache/\n",
    )
    .unwrap();
    for f in [
        "private.py",
        "pkg/private2.py",
        "pkg/cache/sensitive.py",
        "visible.py",
    ] {
        fs::write(work.join(f), "def target(): return 'secret'\n").unwrap();
    }
    for f in ["keep.py", "pkg/visible.py"] {
        fs::write(work.join(f), "def target(): return 'public'\n").unwrap();
    }
    let text = s.focus(json!({"names":["target"]}), false);
    assert_eq!(text.matches("public").count(), 2, "{text}");
    assert!(!text.contains("secret"), "{text}");
}
