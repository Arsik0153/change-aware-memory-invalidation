"""Trusted offline grading. This directory must never enter a model workspace."""
import argparse
import contextlib
import importlib
import io
import json
import os
from pathlib import Path
import sys


PREFIX = "realdev-"
REGRESSIONS = {
    "click-color-route": [
        "tests/test_utils.py::test_echo_custom_file",
        "tests/test_utils.py::test_echo_color_flag",
    ],
    "click-context-unwind": [
        "tests/test_context.py::test_context_pushing",
        "tests/test_context.py::test_close_before_pop",
        "tests/test_context.py::test_with_resource",
    ],
    "requests-redirect-route": [
        "tests/test_requests.py::TestRequests::test_header_and_body_removal_on_redirect",
        "tests/test_requests.py::TestRequests::test_fragment_maintained_on_redirect",
    ],
    "requests-proxy-isolation": [
        "tests/test_requests.py::test_proxy_env_vars_override_default",
    ],
}
SOURCES = {
    "click-color-route": {
        "entrypoint": {"path": "src/click/utils.py", "symbol": "echo"},
        "default_lookup": {"path": "src/click/globals.py", "symbol": "resolve_color_default"},
        "current_context_lookup": {"path": "src/click/globals.py", "symbol": "get_current_context"},
        "strip_decision": {"path": "src/click/_compat.py", "symbol": "should_strip_ansi"},
    },
    "requests-redirect-route": {
        "redirect_loop": {"path": "src/requests/sessions.py", "symbol": "SessionRedirectMixin.resolve_redirects"},
        "method_policy": {"path": "src/requests/sessions.py", "symbol": "SessionRedirectMixin.rebuild_method"},
        "request_copy": {"path": "src/requests/models.py", "symbol": "PreparedRequest.copy"},
    },
}


class Checks:
    def __init__(self):
        self.executed = 0

    def require(self, condition, message):
        self.executed += 1
        if not condition:
            raise AssertionError(message)


def load_package(workspace, package):
    sys.path.insert(0, str(workspace / "src"))
    module = importlib.import_module(package)
    origin = Path(module.__file__).resolve()
    if not origin.is_relative_to(workspace / "src" / package):
        raise RuntimeError(f"wrong {package} import provenance: {origin}")
    return module


def answer_object(path):
    answers = json.loads(path.read_text())
    if not isinstance(answers, list) or not answers or not isinstance(answers[-1], str):
        raise ValueError("answers must be a nonempty JSON list of strings")
    text = answers[-1].strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("navigation answer must be a JSON object")
    return value


def check_sources(checks, key, answer):
    sources = answer.get("sources")
    checks.require(isinstance(sources, dict), "source evidence is required")
    for role, expected in SOURCES[key].items():
        supplied = sources.get(role)
        checks.require(isinstance(supplied, dict), f"source role missing: {role}")
        checks.require(supplied.get("path") == expected["path"], f"wrong source file: {role}")
        checks.require(supplied.get("symbol") == expected["symbol"], f"wrong source symbol: {role}")


def check_observable_types(checks, field, value, reference):
    if field == "ansi":
        checks.require(isinstance(value, dict) and set(value) == set(reference),
                       "ansi must contain exactly the named cases")
        checks.require(all(type(item) is bool for item in value.values()),
                       "ansi values must be JSON booleans")
    else:
        checks.require(isinstance(value, list) and len(value) == len(reference),
                       "requests must contain the three send records")
        checks.require(all(isinstance(item, dict)
                           and type(item.get("has_body")) is bool
                           and type(item.get("has_content_type")) is bool for item in value),
                       "request presence fields must be JSON booleans")


def click_color(checks, click):
    class Sink(io.StringIO):
        def isatty(self):
            return False

    def emitted(color=None):
        sink = Sink()
        click.echo(click.style("RED", fg="red"), file=sink, nl=False, color=color)
        return "\x1b[" in sink.getvalue()

    ansi = {"outside_auto": emitted()}
    with click.Context(click.Command("outer"), color=True):
        ansi["outer_auto"] = emitted()
        with click.Context(click.Command("inner"), color=False):
            ansi["inner_auto"] = emitted()
            ansi["inner_force"] = emitted(True)
        ansi["outer_again"] = emitted()
    ansi["outside_force_false"] = emitted(False)
    expected = dict(zip(ansi, [False, True, False, True, True, False]))
    checks.require(ansi == expected, "pinned Click runtime differs from the verified color reference")
    return {"ansi": ansi, "sources": SOURCES["click-color-route"]}


def click_unwind(checks, click):
    globals_module = importlib.import_module("click.globals")
    try:
        ctx = click.Context(click.Command("single"))
        seen = []
        failure = RuntimeError("close-failed")

        def record(label):
            seen.append((label, click.get_current_context(silent=True) is ctx))

        def fail():
            record("failure")
            raise failure

        caught = None
        try:
            with ctx:
                ctx.call_on_close(lambda: record("first"))
                ctx.call_on_close(fail)
                ctx.call_on_close(lambda: record("last"))
        except RuntimeError as error:
            caught = error
        checks.require(caught is failure, "cleanup exception must propagate")
        checks.require(seen == [("last", True), ("failure", True), ("first", True)],
                       "cleanup must remain LIFO with the closing Context current")
        checks.require(click.get_current_context(silent=True) is None,
                       "failed cleanup left the closed Context current")
        reused = []
        with ctx:
            ctx.call_on_close(lambda: reused.append(click.get_current_context() is ctx))
        checks.require(reused == [True] and click.get_current_context(silent=True) is None,
                       "Context reuse after failed cleanup is broken")

        outer = click.Context(click.Command("outer"))
        inner = click.Context(click.Command("inner"), parent=outer)
        resource_seen = []
        resource_error = RuntimeError("resource-close-failed")

        class Resource:
            def __enter__(self):
                return "resource"

            def __exit__(self, *_):
                resource_seen.append(click.get_current_context(silent=True) is inner)
                raise resource_error

        with outer:
            caught = None
            try:
                with inner:
                    checks.require(inner.with_resource(Resource()) == "resource", "resource enter changed")
            except RuntimeError as error:
                caught = error
            checks.require(caught is resource_error and resource_seen == [True], "resource cleanup semantics changed")
            checks.require(click.get_current_context(silent=True) is outer, "outer Context was not restored")
        checks.require(click.get_current_context(silent=True) is None, "outer Context leaked")

        deferred = click.Context(click.Command("deferred"))
        called = []
        deferred.call_on_close(lambda: called.append("closed"))
        with deferred.scope(cleanup=False):
            checks.require(click.get_current_context() is deferred, "temporary scope did not become current")
        checks.require(not called and click.get_current_context(silent=True) is None, "cleanup=False changed")
        with deferred:
            pass
        checks.require(called == ["closed"], "deferred cleanup was lost or repeated")
    finally:
        while click.get_current_context(silent=True) is not None:
            globals_module.pop_context()


def request_redirects(checks, requests):
    records = []

    class Adapter(requests.adapters.BaseAdapter):
        def send(self, request, **_):
            records.append({"method": request.method, "url": request.url,
                            "has_body": bool(request.body),
                            "has_content_type": "Content-Type" in request.headers})
            response = requests.Response()
            response.request = request
            response.url = request.url
            response.status_code = [302, 307, 200][len(records) - 1]
            if len(records) < 3:
                response.headers["Location"] = ["/middle", "../final#done"][len(records) - 1]
            response._content = b""
            response._content_consumed = True
            response.raw = io.BytesIO()
            return response

        def close(self):
            pass

    with requests.Session() as session:
        session.trust_env = False
        session.mount("https://", Adapter())
        session.post("https://example.test/one/start#frag", data=b"payload",
                     headers={"Content-Type": "application/octet-stream"}, allow_redirects=True)
    expected = [
        {"method": "POST", "url": "https://example.test/one/start#frag", "has_body": True, "has_content_type": True},
        {"method": "GET", "url": "https://example.test/middle#frag", "has_body": False, "has_content_type": False},
        {"method": "GET", "url": "https://example.test/final#done", "has_body": False, "has_content_type": False},
    ]
    checks.require(records == expected, "pinned Requests runtime differs from the verified redirect reference")
    return {"requests": records, "sources": SOURCES["requests-redirect-route"]}


def requests_proxies(checks, requests):
    sessions = importlib.import_module("requests.sessions")
    from unittest.mock import patch

    with requests.Session() as session:
        session.proxies = {"all": "http://session.invalid", "https": "http://session-tls.invalid"}
        original_session = dict(session.proxies)
        caller = {"http": "http://caller.invalid", "https": None, "no_proxy": "example.test"}
        original = dict(caller)
        environment = {"http": "http://env.invalid", "https": "http://env-tls.invalid", "ftp": "http://env-ftp.invalid"}
        with patch.object(sessions, "get_environ_proxies", return_value=environment) as resolver:
            merged = session.merge_environment_settings("http://example.test/path", caller, True, False, "client.pem")
        checks.require(caller == original, "environment merging mutated the caller proxy dict")
        checks.require(session.proxies == original_session, "environment merging mutated session proxies")
        resolver.assert_called_once_with("http://example.test/path", no_proxy="example.test")
        checks.require(merged["proxies"] == {"all": "http://session.invalid", "http": "http://caller.invalid",
                                             "no_proxy": "example.test", "ftp": "http://env-ftp.invalid"},
                       "proxy precedence or None deletion changed")
        checks.require((merged["stream"], merged["verify"], merged["cert"]) == (True, False, "client.pem"),
                       "non-proxy settings changed")
        merged["proxies"]["new"] = "http://other.invalid"
        checks.require(caller == original, "returned mapping aliases caller state")

        empty = {}
        with patch.object(sessions, "get_environ_proxies", return_value={"http": "http://env.invalid"}):
            session.merge_environment_settings("http://example.test/path", empty, None, False, None)
        checks.require(empty == {}, "empty caller proxy dict was mutated")

        session.trust_env = False
        caller = {"https": None}
        with patch.object(sessions, "get_environ_proxies", side_effect=AssertionError("environment consulted")):
            merged = session.merge_environment_settings("http://example.test/path", caller, None, False, None)
        checks.require(caller == {"https": None} and merged["proxies"] == {"all": "http://session.invalid"},
                       "trust_env=False or None deletion changed")

        session.stream = True
        session.verify = "/session-ca.pem"
        session.cert = ("session-cert.pem", "session-key.pem")
        with patch.object(sessions, "get_environ_proxies", side_effect=AssertionError("environment consulted")):
            inherited = session.merge_environment_settings("http://example.test/path", {}, None, None, None)
        checks.require((inherited["stream"], inherited["verify"], inherited["cert"])
                       == (True, "/session-ca.pem", ("session-cert.pem", "session-key.pem")),
                       "None request values no longer inherit custom session settings")

        session.trust_env = True
        with patch.dict(os.environ, {"REQUESTS_CA_BUNDLE": "/environment-ca.pem",
                                     "CURL_CA_BUNDLE": "/curl-ca.pem"}, clear=True), \
                patch.object(sessions, "get_environ_proxies", return_value={}):
            inherited = session.merge_environment_settings("http://example.test/path", {}, None, None, None)
        checks.require((inherited["stream"], inherited["verify"], inherited["cert"])
                       == (True, "/environment-ca.pem", ("session-cert.pem", "session-key.pem")),
                       "environment CA selection or inherited settings changed")


class RegressionReports:
    def __init__(self):
        self.nodes = []
        self.reports = {}
        self.collection_errors = 0

    def pytest_collection_finish(self, session):
        self.nodes = [item.nodeid for item in session.items]

    def pytest_collectreport(self, report):
        self.collection_errors += int(report.failed)

    def pytest_runtest_logreport(self, report):
        self.reports.setdefault(report.nodeid, []).append(report)

    def counts(self):
        result = dict(collected=len(self.nodes), executed=0, passed=0, failed=0,
                      skipped=0, xfailed=0, xpassed=0, error=self.collection_errors)
        for reports in self.reports.values():
            calls = [r for r in reports if r.when == "call"]
            result["executed"] += bool(calls)
            if any(r.failed and r.when != "call" for r in reports):
                result["error"] += 1
            elif any(r.failed for r in calls):
                result["failed"] += 1
            elif any(r.skipped and hasattr(r, "wasxfail") for r in reports):
                result["xfailed"] += 1
            elif any(r.skipped for r in reports):
                result["skipped"] += 1
            elif any(r.passed and hasattr(r, "wasxfail") for r in calls):
                result["xpassed"] += 1
            elif calls and calls[-1].passed:
                result["passed"] += 1
        return result


def regressions(workspace, key, pytest_main):
    reports = RegressionReports()
    capture = io.StringIO()
    with contextlib.redirect_stdout(capture), contextlib.redirect_stderr(capture):
        code = pytest_main(["-q", "-p", "no:cacheprovider", *REGRESSIONS[key]], plugins=[reports])
    counts = reports.counts()
    return {"returncode": int(code), "counts": counts, "nodeids": reports.nodes,
            "output": capture.getvalue(), "workspace": str(workspace)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task_id")
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--reference-dir", type=Path)
    parser.add_argument("--emit-reference", action="store_true")
    args = parser.parse_args()
    key = args.task_id.removeprefix(PREFIX).removesuffix("-v1")
    if key not in REGRESSIONS:
        raise ValueError("unknown development task")
    workspace = args.workspace.resolve(strict=True)
    os.chdir(workspace)
    checks = Checks()
    result = {"task_id": args.task_id, "quality": False, "acceptance": False,
              "acceptance_checks_executed": 0, "regression": None}
    pytest_main = None
    try:
        trusted_pytest = importlib.import_module("pytest")
        if Path(trusted_pytest.__file__).resolve().is_relative_to(workspace):
            raise RuntimeError("pytest must come from the trusted grader environment")
        pytest_main = trusted_pytest.main
        package = load_package(workspace, "click" if key.startswith("click-") else "requests")
        if key == "click-context-unwind":
            click_unwind(checks, package)
        elif key == "requests-proxy-isolation":
            requests_proxies(checks, package)
        else:
            reference = click_color(checks, package) if key == "click-color-route" else request_redirects(checks, package)
            if args.emit_reference:
                result["reference"] = reference
            else:
                if args.answers is None:
                    raise ValueError("navigation grading requires answers")
                answer = answer_object(args.answers)
                field = "ansi" if key == "click-color-route" else "requests"
                check_observable_types(checks, field, answer.get(field), reference[field])
                checks.require(answer.get(field) == reference[field], "runtime observables do not match")
                check_sources(checks, key, answer)
        result["acceptance"] = True
    except Exception as error:
        result["acceptance_error"] = {"type": type(error).__name__, "message": str(error)}
    result["acceptance_checks_executed"] = checks.executed
    try:
        if pytest_main is None:
            raise RuntimeError("trusted pytest was not loaded")
        result["regression"] = regressions(workspace, key, pytest_main)
        counts = result["regression"]["counts"]
        result["quality"] = (result["acceptance"] and checks.executed > 0
                             and result["regression"]["returncode"] == 0
                             and counts["collected"] > 0 and counts["passed"] == counts["collected"]
                             and not any(counts[k] for k in ("failed", "skipped", "xfailed", "xpassed", "error")))
    except Exception as error:
        result["regression_error"] = {"type": type(error).__name__, "message": str(error)}
    print(json.dumps(result, sort_keys=True))
    return 0 if result["quality"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
