"""Host-only acceptance checks plus the complete canonical upstream test suite."""
import argparse
import contextlib
import importlib
import io
import json
import os
from pathlib import Path


class Checks:
    def __init__(self):
        self.count = 0

    def require(self, condition, message):
        self.count += 1
        if not condition:
            raise AssertionError(message)

    def raises(self, kind, action):
        try:
            action()
        except Exception as error:
            self.require(type(error) is kind, 'wrong exception type')
        else:
            self.require(False, 'expected exception not raised')


class SinglePass:
    def __init__(self, values):
        self.values = values
        self.started = False

    def __iter__(self):
        if self.started:
            raise AssertionError('input iterated twice')
        self.started = True
        yield from self.values


def get_checks(c, package):
    classes = [package.Cache, package.FIFOCache, package.LFUCache, package.LRUCache, package.RRCache]
    for cls in classes:
        cache = cls(8)
        value, default = object(), object()
        cache.update(a=value, b=None)
        result = cache.get_many(SinglePass(['a', 'missing', 'a', 'b']), default)
        c.require(type(result) is list, 'get_many must return a list')
        c.require(result == [value, default, value, None], 'get order/duplicates/default')
        c.require(result[0] is value and result[1] is default, 'value identity')
        c.require(cache.get_many(['missing']) == [None], 'implicit default')
        c.require(cache.get_many([]) == [], 'empty iterable')
        c.require(dict(cache) == {'a': value, 'b': None}, 'get mutated entries')
        c.raises(TypeError, lambda: cache.get_many([[]]))
    class Missing(package.Cache):
        def __missing__(self, key):
            raise AssertionError('get_many invoked missing hook')
    c.require(Missing(8).get_many(['absent'], 9) == [9], 'missing hook must be avoided')
    class Override(package.Cache):
        def __init__(self):
            super().__init__(8)
            self.calls = []
        def get(self, key, default=None):
            self.calls.append((key, default))
            if key == 'error':
                raise RuntimeError('custom get failure')
            return (key, default)
    cache = Override()
    c.require(cache.get_many(SinglePass(['x', 'x']), 7) == [('x', 7), ('x', 7)], 'override result')
    c.require(cache.calls == [('x', 7), ('x', 7)], 'override sequence')
    c.raises(RuntimeError, lambda: cache.get_many(['first', 'error', 'never']))
    c.require([k for k, _ in cache.calls][-2:] == ['first', 'error'], 'exception short circuit')
    def broken():
        yield 'first'
        raise ValueError('iterator failed')
    c.raises(ValueError, lambda: cache.get_many(broken()))
    lru = package.LRUCache(2)
    lru.update(a=1, b=2)
    lru.get_many(['a'])
    lru['c'] = 3
    c.require(set(lru) == {'a', 'c'}, 'LRU recency not preserved')
    now = [0]
    ttl = package.TTLCache(3, ttl=2, timer=lambda: now[0])
    ttl['x'] = 1
    now[0] = 3
    c.require(ttl.get_many(['x'], 'expired') == ['expired'], 'expired entry returned')
    c.require(isinstance(package.Cache.get_many.__doc__, str) and bool(package.Cache.get_many.__doc__.strip()), 'method docstring missing')


def pop_checks(c, package):
    for cls in [package.Cache, package.FIFOCache, package.LFUCache, package.LRUCache, package.RRCache]:
        cache = cls(12, getsizeof=len)
        value, default = [1, 2], object()
        cache.update(a=value, b=[3])
        result = cache.pop_many(SinglePass(['a', 'a', 'absent', 'b']), default)
        c.require(type(result) is list, 'pop_many must return a list')
        c.require(result == [value, default, default, [3]], 'pop order/duplicates/default')
        c.require(result[0] is value and result[1] is default, 'pop identity')
        c.require(len(cache) == 0 and cache.currsize == 0, 'size accounting')
        c.require(cache.pop_many([]) == [], 'empty iterable')
        c.require(cache.pop_many(['missing'], None) == [None], 'explicit None default')
        cache.update(a=[1], b=[2])
        c.raises(KeyError, lambda: cache.pop_many(['a', 'missing', 'b']))
        c.require('a' not in cache and 'b' in cache, 'prefix removals must persist')
        c.raises(TypeError, lambda: cache.pop_many([[]], None))
    class Override(package.Cache):
        def __init__(self):
            super().__init__(8)
            self.calls = []
        def pop(self, key, *default):
            self.calls.append((key, default))
            if key == 'error':
                raise RuntimeError('custom pop failure')
            return key
    cache = Override()
    c.require(cache.pop_many(SinglePass(['x', 'y'])) == ['x', 'y'], 'override pop output')
    c.require(cache.calls == [('x', ()), ('y', ())], 'omitted default forwarded incorrectly')
    c.require(cache.pop_many(['z'], None) == ['z'] and cache.calls[-1] == ('z', (None,)), 'explicit default override')
    c.raises(RuntimeError, lambda: cache.pop_many(['first', 'error', 'never']))
    c.require([key for key, _ in cache.calls][-2:] == ['first', 'error'], 'pop exception short circuit')
    def broken():
        yield 'first'
        raise ValueError('iterator failed')
    c.raises(ValueError, lambda: cache.pop_many(broken()))
    class Missing(package.Cache):
        def __missing__(self, key):
            raise AssertionError('pop_many invoked missing hook')
    c.require(Missing(2).pop_many(['absent'], 9) == [9], 'pop missing hook')
    now = [0]
    ttl = package.TTLCache(3, ttl=2, timer=lambda: now[0])
    ttl['x'] = 1
    now[0] = 3
    c.require(ttl.pop_many(['x'], 'expired') == ['expired'], 'expired pop')
    c.require(isinstance(package.Cache.pop_many.__doc__, str) and bool(package.Cache.pop_many.__doc__.strip()), 'method docstring missing')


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
            calls = [r for r in group if r.when == 'call']
            result['executed'] += bool(calls)
            if any(r.failed and r.when != 'call' for r in group):
                result['error'] += 1
            elif any(r.failed for r in calls):
                result['failed'] += 1
            elif any(r.skipped and hasattr(r, 'wasxfail') for r in group):
                result['xfailed'] += 1
            elif any(r.skipped for r in group):
                result['skipped'] += 1
            elif any(r.passed and hasattr(r, 'wasxfail') for r in calls):
                result['xpassed'] += 1
            elif calls and calls[-1].passed:
                result['passed'] += 1
        return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('task_id')
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--answers')
    parser.add_argument('--reference-dir')
    args = parser.parse_args()
    os.chdir(args.workspace)
    import pytest
    package = importlib.import_module('cachetools')
    assert Path(package.__file__).resolve().is_relative_to(args.workspace / 'src/cachetools')
    checks = Checks()
    result = dict(quality=False, acceptance=False)
    try:
        get_checks(checks, package)
        if args.task_id.endswith('-t2'):
            pop_checks(checks, package)
        result['acceptance'] = True
    except Exception as error:
        result['acceptance_error'] = type(error).__name__ + ': ' + str(error)
    reports = Reports()
    output = io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
        code = pytest.main(['-q', '-p', 'no:cacheprovider', 'tests'], plugins=[reports])
    result['acceptance_checks_executed'] = checks.count
    result['regression'] = dict(returncode=int(code), counts=reports.counts(), nodeids=reports.nodes, output=output.getvalue())
    result['quality'] = result['acceptance'] and code == 0
    print(json.dumps(result))
    return 0 if result['quality'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
