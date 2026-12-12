"""Standalone grader helper: prepend to author-specific checks and SPECS."""
import argparse, contextlib, importlib, io, json, os, sys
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



def main(specs):
    parser=argparse.ArgumentParser()
    parser.add_argument('task_id')
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--answers')
    parser.add_argument('--reference-dir')
    args=parser.parse_args()
    workspace=args.workspace.resolve()
    os.chdir(workspace)
    spec=specs[args.task_id]
    prefix=workspace/spec['source_prefix']
    sys.path.insert(0,str(prefix.parent))
    package=importlib.import_module(spec['subject_module'])
    actual=Path(package.__file__).resolve()
    assert actual.is_relative_to(prefix.resolve()), str(actual)
    import pytest
    checks=Checks()
    result=dict(quality=False,acceptance=False,imported_source=str(actual))
    try:
        spec['acceptance'](checks,package)
        result['acceptance']=True
    except Exception as error:
        result['acceptance_error']=type(error).__name__+': '+str(error)
    reports=Reports()
    output=io.StringIO()
    with contextlib.redirect_stdout(output),contextlib.redirect_stderr(output):
        code=pytest.main(['-q','-p','no:cacheprovider',*spec['pytest_args']],plugins=[reports])
    result['acceptance_checks_executed']=checks.count
    result['regression']=dict(returncode=int(code),counts=reports.counts(),nodeids=reports.nodes,output=output.getvalue())
    result['quality']=result['acceptance'] and code==0
    print(json.dumps(result))
    return 0 if result['quality'] else 1
