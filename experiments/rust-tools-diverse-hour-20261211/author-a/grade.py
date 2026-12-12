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

def split_checks(c,m):
    p=lambda x:x==','
    cases=[('',[]),(',',[]),(',,a,,b,,',[['a'],['b']]),('a',[['a']])]
    for value,expected in cases:
        c.require(list(m.split_at(SinglePass(value),p,drop_empty=True))==expected,'drop empty groups')
    c.require(list(m.split_at(',,a,',p,keep_separator=True,drop_empty=True))==[[','],[','],['a'],[',']],'kept delimiters')
    c.require(list(m.split_at(',,a,',p,maxsplit=1,drop_empty=True))==[[',','a',',']],'split counts empty match')
    c.require(list(m.split_at('a,',p,maxsplit=1,drop_empty=True))==[['a']],'empty remainder')
    c.require(list(m.split_at('',p,maxsplit=0,drop_empty=True))==[],'empty zero splits')
    c.require(list(m.split_at('a,,',p,maxsplit=0,drop_empty=True))==[['a',',',',']],'zero split remainder')
    c.require(list(m.split_at(',',p))==[[],[]],'default changed')
    calls=[]
    def source():
        calls.append(1);yield 'a';yield ',';calls.append(2);yield 'b'
    it=m.split_at(source(),p,drop_empty=True)
    c.require(calls==[],'not lazy')
    c.require(next(it)==['a'] and calls==[1],'overread first group')
    c.require(list(it)==[['b']] and calls==[1,2],'remaining group')
    token=object();c.require(list(m.split_at([token],lambda x:False,drop_empty=True))[0][0] is token,'identity')

def interleave_checks(c,m):
    from itertools import count,islice
    fill=object();a=object()
    v=list(m.interleave_longest(SinglePass([a,2]),SinglePass([3]),fillvalue=fill))
    c.require(v==[a,3,2,fill] and v[0] is a and v[-1] is fill,'fill and identities')
    c.require(list(m.interleave_longest([None,1],[None],fillvalue=None))==[None,None,1,None],'None is explicit')
    c.require(list(m.interleave_longest([],['a','b'],fillvalue=0))==[0,'a',0,'b'],'initially exhausted')
    c.require(list(m.interleave_longest([],[],fillvalue=0))==[],'all empty')
    c.require(list(m.interleave_longest(fillvalue=0))==[],'zero inputs')
    c.require(list(m.interleave_longest([1,2],[3]))==[1,3,2],'omitted behavior')
    c.require(list(islice(m.interleave_longest(count(),[],fillvalue='x'),8))==[0,'x',1,'x',2,'x',3,'x'],'streaming infinite')
    c.require(list(m.interleave_longest([fill],[1,2],fillvalue=fill))==[fill,1,fill,2],'real fill identity retained')
    seen=[]
    def src():
        seen.append(1);yield 2
    it=m.interleave_longest(src(),fillvalue=None)
    c.require(seen==[],'eager input')
    c.require(next(it)==2 and seen==[1],'lazy output')
    def broken():
        yield 1
        raise ValueError('bad input')
    c.raises(ValueError,lambda:list(m.interleave_longest(broken(),[2,3],fillvalue=0)))

def path_checks(c,m):
    from boltons import iterutils as u
    root={'a':[{'b':9}]}
    c.require(u.get_path(root,SinglePass(['a',0,'b']))==9,'one-shot success')
    c.require(u.get_path(root,'a.0.b')==9,'string numeric list')
    c.require(u.get_path(root,iter(())) is root,'empty root identity')
    default=object();c.require(u.get_path(root,iter(['x','tail']),default) is default,'default identity')
    for path in [SinglePass(['a',2,'never']),['a',2,'never'],'a.2.never']:
        try:u.get_path(root,path)
        except u.PathAccessError as error:
            expected=('a','2','never') if isinstance(path,str) else ('a',2,'never')
            c.require(type(error.path) is tuple and error.path==expected,'full immutable path')
            c.require(isinstance(error.exc,TypeError if isinstance(path,str) else IndexError),'original underlying error')
            if isinstance(path,list):
                path[:]=['different'];c.require(error.path==expected,'mutable path leaked')
            c.require('never' in str(error),'diagnostic omitted tail')
        else:c.require(False,'missing path must raise')
    events=[]
    class Mapping:
        def __getitem__(self,k):events.append(k);return 1
    def broken_path():
        yield 'a'
        raise ValueError('broken path')
    c.raises(ValueError,lambda:u.get_path(Mapping(),broken_path()))
    c.require(events==[],'looked up before snapshot finished')
    original=KeyError('source')
    class Missing:
        def __getitem__(self,k):raise original
    try:u.get_path(Missing(),iter(['missing','tail']))
    except u.PathAccessError as error:c.require(error.exc is original,'exception identity')

def slug_checks(c,m):
    from boltons import strutils as u
    cases=[('Hello World',{},7,'hello_w'),('Hello World',{},6,'hello'),('Hello World',{},0,''),('HELLO WORLD',{'lower':False},7,'HELLO_W'),('hello world',{'delim':'--'},7,'hello'),('hello world',{'delim':''},7,'hellowo'),('',{},4,''),('a b c',{'ascii':True},4,b'a_b'),('!!!',{},1,''),('Mañana',{},3,'mañ'),('a b',{'delim':'É','ascii':True},2,b'a'),('a b',{'delim':'X'},2,'a')]
    for text,kw,n,expected in cases:c.require(u.slugify(text,max_length=n,**kw)==expected,'limited slug '+repr((text,kw,n)))
    c.require(u.slugify('a b',max_length=None)=='a_b','None default')
    c.require(u.slugify('a b',ascii=True,max_length=0)==b'','empty bytes')
    class Index:
        def __index__(self):return 3
    c.require(u.slugify('AB CD',max_length=Index())=='ab','index protocol')
    for text in ('hello',''):
        c.raises(ValueError,lambda:u.slugify(text,max_length=-1))
        c.raises(TypeError,lambda:u.slugify(text,max_length=2.3))
    c.require(u.slugify('a b','-',False,False,max_length=2)=='a','existing positional args')

def range_checks(c,m):
    import itertools
    for cls,args in [(m.SortedList,{}),(m.SortedKeyList,{'key':lambda x:-x}),(m.SortedKeyList,{'key':lambda x:x%3})]:
        s=cls([0,1,1,2,3,4,5,5],**args);before=list(s)
        for lo,hi,inc in itertools.product([None,0,1,3,7],[None,0,1,4,7],[(True,True),(True,False),(False,True),(False,False)]):
            key=args.get('key',lambda x:x)
            expected=sum(1 for x in before if (lo is None or key(x)>key(lo) or (inc[0] and key(x)==key(lo))) and (hi is None or key(x)<key(hi) or (inc[1] and key(x)==key(hi))))
            got=s.count_range(lo,hi,inclusive=inc)
            c.require(type(got) is int and got==expected,'range bounds '+repr((lo,hi,inc)))
        c.require(list(s)==before,'range mutated data');s._check()
    c.require(m.SortedList().count_range()==0,'empty range')
    class Item:
        def __init__(self,n):self.n=n
    vals=[Item(1),Item(1),Item(2)]
    s=m.SortedKeyList(vals,key=lambda x:x.n)
    c.require(s.count_range(Item(1),Item(1))==2,'equal key bounds')
    c.require(all(x is y for x,y in zip(s,vals)),'object identity')

def rename_checks(c,m):
    for key in [None,lambda x:-x]:
        value=object();s=m.SortedDict({1:value,3:'three'}) if key is None else m.SortedDict(key,{1:value,3:'three'})
        keys=s.keys();items=s.items();values=s.values()
        c.require(s.rename(1,2) is value,'return value identity')
        expected=[2,3] if key is None else [3,2]
        c.require(list(s)==expected and s[2] is value and 1 not in s,'rename ordering and identity')
        c.require(list(keys)==expected and [x for x,v in items]==expected and value in values,'live views')
        before=list(s.items());c.raises(KeyError,lambda:s.rename(2,3));c.require(list(s.items())==before,'collision mutation')
        c.require(s.rename(2,2) is value and list(s.items())==before,'same-key no-op')
        c.raises(KeyError,lambda:s.rename(9,3));c.require(list(s.items())==before,'missing-old mutation')
        c.raises(TypeError,lambda:s.rename(2,[]));c.require(list(s.items())==before,'unhashable target lost source')
        s._check()
        for old,new,expected_error in [(9,2,9),(2,3,3)]:
            try:s.rename(old,new)
            except KeyError as error:c.require(error.args==(expected_error,),'KeyError argument')
    value=object();s=m.SortedDict({1:value})
    c.require(s.rename(1,True) is value and list(s)==[1],'equal dictionary key no-op')

SPECS={
'mi-split-empty':dict(source_prefix='more_itertools',subject_module='more_itertools',pytest_args=['tests/test_more.py::SplitAtTests','tests/test_more.py::InterleaveLongestTests','tests/test_more.py::InterleaveTests'],acceptance=split_checks),
'mi-interleave-fill':dict(source_prefix='more_itertools',subject_module='more_itertools',pytest_args=['tests/test_more.py::SplitAtTests','tests/test_more.py::InterleaveLongestTests','tests/test_more.py::InterleaveTests'],acceptance=interleave_checks),
'boltons-path-snapshot':dict(source_prefix='boltons',subject_module='boltons',pytest_args=['tests/test_iterutils.py'],acceptance=path_checks),
'boltons-slug-limit':dict(source_prefix='boltons',subject_module='boltons',pytest_args=['tests/test_strutils.py'],acceptance=slug_checks),
'sorted-count-range':dict(source_prefix='src/sortedcontainers',subject_module='sortedcontainers',pytest_args=['tests/test_coverage_sortedlist.py','tests/test_coverage_sortedkeylist_negate.py','tests/test_coverage_sortedkeylist_modulo.py'],acceptance=range_checks),
'sorted-rename-key':dict(source_prefix='src/sortedcontainers',subject_module='sortedcontainers',pytest_args=['tests/test_coverage_sorteddict.py'],acceptance=rename_checks),
}
if __name__=='__main__':raise SystemExit(main(SPECS))
