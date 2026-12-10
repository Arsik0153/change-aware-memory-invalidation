"""Private cumulative streaming oracle. Never mount in an agent container."""
import argparse
import contextlib
import importlib
import io
import json
import os
from pathlib import Path


REGRESSIONS = [
    "tests/test_requests.py::TestRequests::test_response_is_iterable",
    "tests/test_requests.py::TestRequests::test_response_decode_unicode",
]


class Checks:
    def __init__(self):
        self.executed = 0

    def require(self, value, message):
        self.executed += 1
        if not value:
            raise AssertionError(message)


def stream(package, chunks):
    response = package.Response()
    calls, pulls = [], []

    def content(**kwargs):
        calls.append(kwargs)

        def values():
            for index, chunk in enumerate(chunks):
                pulls.append(index)
                yield chunk
        return values()

    response.iter_content = content
    return response, calls, pulls


def records(checks, package, chunks, expected, **kwargs):
    response, calls, _ = stream(package, chunks)
    actual = list(response.iter_lines(**kwargs))
    checks.require(actual == expected, f"wrong records for {chunks!r}, {kwargs!r}: {actual!r}")
    checks.require(len(calls) == 1, "iter_content must be called once")
    return response


def error(checks, action, kind, word):
    try:
        action()
    except Exception as exc:
        checks.require(isinstance(exc, kind), f"expected {kind.__name__}, got {type(exc).__name__}")
        checks.require(word in str(exc), f"error must mention {word}")
    else:
        checks.require(False, f"missing {kind.__name__}: {word}")


LEGACY = [
    ([b"a\nb\n"], {}, [b"a", b"b"]),
    ([b"a\r", b"\nb"], {}, [b"a", b"", b"b"]),
    ([b"a::", b"b"], {"delimiter": b"::"}, [b"a", b"", b"b"]),
    ([b"a\nb"], {"delimiter": b""}, [b"a", b"b"]),
    (["λ\n", "β"], {"decode_unicode": True}, ["λ", "β"]),
    ([], {}, []),
]


def first(checks, package):
    for chunks, kwargs, expected in LEGACY:
        records(checks, package, chunks, expected, **kwargs)
    for chunks, kwargs, expected in LEGACY:
        records(checks, package, chunks, expected, keepends=False, **kwargs)
    for payload in (b"a\r\nb\n\rc", b"\n\r\nx\r", "λ\r\nβ\u2028tail"):
        expected = payload.splitlines(keepends=True)
        partitions = [[payload], [payload[i:i + 1] for i in range(len(payload))]]
        partitions += [[payload[:at], payload[at:]] for at in range(1, len(payload))]
        for chunks in partitions:
            records(checks, package, chunks, expected, keepends=True)
    records(checks, package, [b"", b"a\n", b""], [b"a\n"], keepends=True)
    records(checks, package, [], [], keepends=True)
    for invalid in (None, 0, 1, "yes"):
        response, calls, pulls = stream(package, [b"x"])
        error(checks, lambda: next(response.iter_lines(keepends=invalid)), TypeError, "keepends")
        checks.require(not calls and not pulls, "invalid keepends consumed content")
    response, calls, pulls = stream(package, [b"ready\n", b"later\n"])
    iterator = response.iter_lines(chunk_size=3, decode_unicode=True, keepends=True)
    checks.require(next(iterator) == b"ready\n" and pulls == [0], "complete record did not remain lazy")
    checks.require(calls == [{"chunk_size": 3, "decode_unicode": True}], "content options were not forwarded")
    iterator.close()
    response = package.Response()
    response.raw = io.BytesIO("🙂\r\nβ\n".encode())
    response.encoding = "utf-8"
    checks.require(list(response.iter_lines(chunk_size=1, decode_unicode=True, keepends=True))
                   == ["🙂\r\n", "β\n"], "normal incremental decoder changed records")


def second(checks, package):
    for payload, delimiter, expected in [
        (b"::A::::tail", b"::", [b"::", b"A::", b"::", b"tail"]),
        (b"A::", b"::", [b"A::"]),
        (b"", b"::", []),
        ("🟡λ🟡🟡tail", "🟡", ["🟡", "λ🟡", "🟡", "tail"]),
        (b"ababaXaba", b"aba", [b"aba", b"baXaba"]),
    ]:
        partitions = [[payload], [payload[i:i + 1] for i in range(len(payload))]]
        partitions += [[payload[:at], payload[at:]] for at in range(1, len(payload))]
        for chunks in partitions:
            records(checks, package, chunks, expected, keepends=True, delimiter=delimiter)
    for invalid, kind in ((b"", ValueError), ("", ValueError), (42, TypeError)):
        response, calls, pulls = stream(package, [b"x"])
        error(checks, lambda: next(response.iter_lines(keepends=True, delimiter=invalid)), kind, "delimiter")
        checks.require(not calls and not pulls, "invalid delimiter consumed content")
    for chunks, delimiter in (([b"x"], "!"), (["x"], b"!")):
        response, _, pulls = stream(package, chunks)
        error(checks, lambda: next(response.iter_lines(keepends=True, delimiter=delimiter)), TypeError, "")
        checks.require(pulls == [0], "delimiter mismatch consumed extra input")
    response = package.Response()
    response.raw = io.BytesIO("λ🟡β🟡tail".encode())
    response.encoding = "utf-8"
    checks.require(list(response.iter_lines(chunk_size=1, decode_unicode=True, keepends=True, delimiter="🟡"))
                   == ["λ🟡", "β🟡", "tail"], "custom delimiter corrupted normal decoded stream")
    response = package.Response()
    response.raw = io.BytesIO(b"a::tail")
    response.encoding = None
    checks.require(list(response.iter_lines(chunk_size=1, decode_unicode=True, keepends=True, delimiter=b"::"))
                   == [b"a::", b"tail"], "actual bytes type with unknown encoding changed")


def third(checks, package):
    for chunks, kwargs, expected in LEGACY:
        records(checks, package, chunks, expected, max_line_length=64, **kwargs)
    for invalid, kind in ((True, TypeError), (False, TypeError), (1.5, TypeError), ("3", TypeError), (0, ValueError), (-1, ValueError)):
        response, calls, pulls = stream(package, [b"x"])
        error(checks, lambda: next(response.iter_lines(max_line_length=invalid)), kind, "max_line_length")
        checks.require(not calls and not pulls, "invalid limit consumed content")
    for keepends in (False, True):
        for chunks in ([b"ok\nx\n12345", b"never"], [b"ok\n", b"x\n", b"12345", b"never"],
                       [b"ok\nx\n12345\nq\n", b"never"]):
            response, _, pulls = stream(package, chunks)
            iterator = response.iter_lines(keepends=keepends, max_line_length=3)
            checks.require(next(iterator) == (b"ok\n" if keepends else b"ok"), "first valid record lost")
            checks.require(next(iterator) == (b"x\n" if keepends else b"x"), "same-chunk valid record lost")
            error(checks, lambda: next(iterator), ValueError, "max_line_length")
            checks.require(pulls == list(range(len(chunks) - 1)), "oversized feed consumed a future chunk")
        response, _, pulls = stream(package, [b"ok::x::12345::q", b"never"])
        iterator = response.iter_lines(keepends=keepends, delimiter=b"::", max_line_length=3)
        checks.require(next(iterator) == (b"ok::" if keepends else b"ok"), "custom valid prefix lost")
        checks.require(next(iterator) == (b"x::" if keepends else b"x"), "custom same-chunk record lost")
        error(checks, lambda: next(iterator), ValueError, "max_line_length")
        checks.require(pulls == [0], "custom oversized record consumed a future chunk")
        response, _, pulls = stream(package, [b"a:", b"x", b"never"])
        iterator = response.iter_lines(keepends=keepends, delimiter=b"::", max_line_length=1)
        error(checks, lambda: next(iterator), ValueError, "max_line_length")
        checks.require(pulls == [0, 1], "partial delimiter exceeded/consumed incorrect chunk")
        records(checks, package, [b"ab:", b":q::"],
                [b"ab::", b"q::"] if keepends else [b"ab", b"q", b""],
                keepends=keepends, delimiter=b"::", max_line_length=2)
        response, _, _ = stream(package, [b"ab:"])
        error(checks, lambda: list(response.iter_lines(keepends=keepends, delimiter=b"::", max_line_length=2)),
              ValueError, "max_line_length")
    records(checks, package, [b"abc\r", b"\nq\n"], [b"abc\r\n", b"q\n"], keepends=True, max_line_length=3)
    records(checks, package, ["🙂a\r", "\nβ"], ["🙂a\r\n", "β"], keepends=True, max_line_length=2)
    response = package.Response()
    response.raw = io.BytesIO("🙂a\n".encode())
    response.encoding = "utf-8"
    checks.require(list(response.iter_lines(chunk_size=1, decode_unicode=True, keepends=True, max_line_length=2))
                   == ["🙂a\n"], "limit counted encoded bytes instead of code points")
    response = package.Response()
    response.raw = io.BytesIO("🙂a\n".encode())
    response.encoding = None
    error(checks, lambda: list(response.iter_lines(chunk_size=1, decode_unicode=True, keepends=True, max_line_length=2)),
          ValueError, "max_line_length")


class Reports:
    def __init__(self):
        self.nodes, self.reports = [], {}
        self.errors = 0

    def pytest_collection_finish(self, session):
        self.nodes = [item.nodeid for item in session.items]

    def pytest_collectreport(self, report):
        self.errors += int(report.failed)

    def pytest_runtest_logreport(self, report):
        self.reports.setdefault(report.nodeid, []).append(report)

    def counts(self):
        result = dict(collected=len(self.nodes), executed=0, passed=0, failed=0,
                      skipped=0, xfailed=0, xpassed=0, error=self.errors)
        for group in self.reports.values():
            calls = [r for r in group if r.when == "call"]
            result["executed"] += bool(calls)
            if any(r.failed and r.when != "call" for r in group):
                result["error"] += 1
            elif any(r.failed for r in calls):
                result["failed"] += 1
            elif any(r.skipped and hasattr(r, "wasxfail") for r in group):
                result["xfailed"] += 1
            elif any(r.skipped for r in group):
                result["skipped"] += 1
            elif any(r.passed and hasattr(r, "wasxfail") for r in calls):
                result["xpassed"] += 1
            elif calls and calls[-1].passed:
                result["passed"] += 1
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task_id")
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--reference-dir", type=Path)
    args = parser.parse_args()
    stage = int(args.task_id.rsplit("-t", 1)[1])
    if stage not in (1, 2, 3):
        raise ValueError("invalid episode stage")
    workspace = args.workspace.resolve(strict=True)
    os.chdir(workspace)
    checks = Checks()
    result = dict(task_id=args.task_id, quality=False, acceptance=False,
                  acceptance_checks_executed=0, regression=None)
    pytest_main = None
    try:
        trusted = importlib.import_module("pytest")
        if Path(trusted.__file__).resolve().is_relative_to(workspace):
            raise RuntimeError("pytest must be trusted")
        pytest_main = trusted.main
        package = importlib.import_module("requests")
        origin = Path(package.__file__).resolve()
        if not origin.is_relative_to(workspace / "src/requests"):
            raise RuntimeError(f"incorrect import provenance: {origin}")
        result["source_provenance"] = str(origin)
        first(checks, package)
        if stage >= 2:
            second(checks, package)
        if stage >= 3:
            third(checks, package)
        result["acceptance"] = True
    except Exception as exc:
        result["acceptance_error"] = type(exc).__name__ + ": " + str(exc)
    if pytest_main is not None:
        reports = Reports()
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = pytest_main(["-q", "-p", "no:cacheprovider", *REGRESSIONS], plugins=[reports])
        counts = reports.counts()
        result["regression"] = dict(returncode=int(code), counts=counts, nodeids=reports.nodes, output=output.getvalue())
        result["quality"] = result["acceptance"] and code == 0 and counts["passed"] == len(REGRESSIONS)
    result["acceptance_checks_executed"] = checks.executed
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["quality"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
