
def check_pop(c, m):
    O=m.OrderedSet
    def coherent(s,expected):
        c.require(list(s)==expected,'iteration order')
        c.require(s.map=={x:i for i,x in enumerate(expected)},'position map')
        for i,x in enumerate(expected):
            c.require(s.index(x)==i and s.get_loc(x)==i and s[i]==x,'scalar positional lookup')
            c.require(x in s,'membership')
        c.require(s.get_indexer(expected)==list(range(len(expected))),'vector positional lookup')
    class Index:
        def __index__(self): return 1
    for index in (0,1,2,-1,-2,-3,Index()):
        s=O(['a','b','c']); expected=['a','b','c']; ix=1 if isinstance(index,Index) else index
        target=expected.pop(ix)
        c.require(s.pop(index)==target,'removed wrong item')
        coherent(s,expected)
        s.add('z'); expected.append('z'); coherent(s,expected)
        if expected:
            victim=expected[0]; s.discard(victim); expected.remove(victim); coherent(s,expected)
        s.remove('z'); expected.remove('z'); coherent(s,expected)
    s=O(range(8)); expected=list(range(8))
    for index in (2,-2,0,1,-1,0,0,0):
        c.require(s.pop(index)==expected.pop(index),'sequential pop')
        coherent(s,expected)
    c.raises(KeyError,lambda:s.pop())
    for index,error in ((8,IndexError),(-9,IndexError),(1.2,TypeError),('x',TypeError),(slice(0,1),TypeError),([],TypeError),(None,TypeError)):
        s=O(['a','b','c']); c.raises(error,lambda:s.pop(index)); coherent(s,['a','b','c'])
    s=O(['a','b']); c.require(s.pop()=='b','default last'); coherent(s,['a'])

def check_move(c,m):
    O=m.OrderedSet
    def coherent(s,expected):
        c.require(list(s)==expected,'move order')
        c.require(s.map=={x:i for i,x in enumerate(expected)},'move positional map')
        c.require(s.get_indexer(expected)==list(range(len(expected))),'move indices')
    for key,last,expected in [('b',True,['a','c','d','b']),('c',False,['c','a','b','d']),('a',False,['a','b','c','d']),('d',True,['a','b','c','d'])]:
        s=O(['a','b','c','d']); c.require(s.move_to_end(key,last) is None,'return None'); coherent(s,expected)
        c.require(s.move_to_end(key,last) is None,'repeat return'); coherent(s,expected)
        s.add('e'); expected.append('e'); coherent(s,expected)
        s.discard(key); expected.remove(key); coherent(s,expected)
        s.remove('e'); expected.remove('e'); coherent(s,expected)
    s=O(['a','b','c']); s.move_to_end('a'); coherent(s,['b','c','a']); s.move_to_end('a',False); coherent(s,['a','b','c'])
    c.raises(KeyError,lambda:s.move_to_end('missing')); coherent(s,['a','b','c'])
    c.raises(TypeError,lambda:s.move_to_end([])); coherent(s,['a','b','c'])
    c.raises(KeyError,lambda:O().move_to_end('x'))
    class Equal:
        def __init__(self,value): self.value=value
        def __hash__(self): return hash(self.value)
        def __eq__(self,other): return isinstance(other,Equal) and self.value==other.value
    a,b=Equal(1),Equal(2); s=O([a,b]); s.move_to_end(Equal(1)); c.require(s[-1] is a,'stored object replaced by lookup key'); c.require(s.index(a)==1,'equal-key index')

def check_subdir(c,m):
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory)/'tree'; root.mkdir()
        for path in ('top.txt','nested/a.txt','nested/keep.txt','nested/no.bin','nested/deep/b.txt','elsewhere/c.txt'):
            dest=root/path; dest.parent.mkdir(parents=True,exist_ok=True); dest.write_text('data')
        for cls in (m.PathSpec,m.GitIgnoreSpec):
            spec=cls.from_lines('gitignore',['*.txt','!keep.txt'],backend='simple')
            for subdir in ('nested',Path('nested'),root/'nested'):
                c.require(set(spec.match_tree_files(root,subdir=subdir))=={'nested/a.txt','nested/deep/b.txt'},'subdir matches/root-relative paths')
                results={row.file:row for row in spec.check_tree_files(root,subdir=subdir)}
                c.require(set(results)=={'nested/a.txt','nested/deep/b.txt','nested/keep.txt','nested/no.bin'},'check traversal scope')
                c.require(results['nested/a.txt'].include is True and results['nested/keep.txt'].include is False and results['nested/no.bin'].include is None,'check result states')
                c.require(set(spec.match_tree_files(root,subdir=subdir,negate=True))=={'nested/keep.txt','nested/no.bin'},'negation preserved')
            c.require(set(spec.match_tree_files(root,None,False,subdir='nested/deep'))=={'nested/deep/b.txt'},'positional args preserved')
            c.require(set(spec.match_tree_files(root,subdir=None))==set(spec.match_tree_files(root)),'None compatibility')
            c.require(set(spec.match_tree_files(root,subdir=root))==set(spec.match_tree_files(root)),'root subdir')
            for method in (spec.match_tree_files,spec.check_tree_files):
                c.raises(ValueError,lambda:list(method(root,subdir='..')))
                c.raises(ValueError,lambda:list(method(root,subdir=Path(directory)/'outside')))
                c.raises(TypeError,lambda:list(method(root,on_error=17,subdir='nested')))
        # Forwarding must keep the callback and follow_links supplied by the caller.
        import unittest.mock as mock
        spec=m.PathSpec.from_lines('gitignore',['*.txt'],backend='simple')
        callback=lambda error:None
        with mock.patch('pathspec.pathspec.util.iter_tree_files',return_value=iter(['nested/a.txt'])) as walk:
            c.require(list(spec.match_tree_files(root,callback,False,subdir='nested'))==['nested/a.txt'],'forwarded traversal result')
            c.require(walk.call_args.kwargs.get('on_error') is callback and walk.call_args.kwargs.get('follow_links') is False and walk.call_args.kwargs.get('subdir')=='nested','traversal options forwarded')

def check_copy(c,m):
    for cls in (m.PathSpec,m.GitIgnoreSpec):
        for backend in ('simple','best'):
            original=cls.from_lines('gitignore',['*.txt','!keep.txt'],backend=backend)
            copied=original.copy()
            c.require(type(copied) is cls and copied is not original,'concrete class/fresh instance')
            c.require(type(copied.patterns) is list and copied.patterns is not original.patterns,'independent list')
            c.require(len(copied.patterns)==len(original.patterns) and all(a is b for a,b in zip(copied.patterns,original.patterns)),'shallow pattern identity')
            c.require(copied._backend_name==original._backend_name,'configured backend')
            c.require(copied._backend is not original._backend,'backend must be initialized separately')
            for file in ('a.txt','keep.txt','a.bin','folder/a.txt'):
                a,b=original.check_file(file),copied.check_file(file)
                c.require((a.file,a.include,a.index)==(b.file,b.include,b.index),'matching precedence')
            copied+=cls.from_lines('gitignore',['*.bin'],backend='simple')
            c.require(copied.match_file('a.bin') and not original.match_file('a.bin'),'copy += mutated original')
            original+=cls.from_lines('gitignore',['*.log'],backend='simple')
            c.require(original.match_file('a.log') and not copied.match_file('a.log'),'original += mutated copy')
        empty=cls([],backend='simple'); twin=empty.copy()
        c.require(type(twin) is cls and twin.patterns==[] and twin.patterns is not empty.patterns,'empty copy')
    class Derived(m.PathSpec): pass
    original=Derived.from_lines('gitignore',['*.py'],backend='simple'); copied=original.copy()
    c.require(type(copied) is Derived and copied.match_file('a.py'),'inherited copy')

SPECS={
 'ordered-pop-index':dict(source_prefix='ordered_set',subject_module='ordered_set',pytest_args=['-o','addopts=','test/test_ordered_set.py'],acceptance=check_pop),
 'ordered-move-end':dict(source_prefix='ordered_set',subject_module='ordered_set',pytest_args=['-o','addopts=','test/test_ordered_set.py'],acceptance=check_move),
 'pathspec-tree-subdir':dict(source_prefix='pathspec',subject_module='pathspec',pytest_args=['tests/test_01_util.py','tests/test_05_pathspec.py::CustomPatternBackendTest','-k','not test_03_subdir_4_case_insensitive_root'],acceptance=check_subdir),
 'pathspec-copy':dict(source_prefix='pathspec',subject_module='pathspec',pytest_args=['tests/test_01_util.py','tests/test_05_pathspec.py::CustomPatternBackendTest','-k','not test_03_subdir_4_case_insensitive_root'],acceptance=check_copy),
}
if __name__=='__main__': raise SystemExit(main(SPECS))
