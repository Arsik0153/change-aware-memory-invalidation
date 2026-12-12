"""Reproducibly export two new upstream repos and author four independent tasks."""
import json, shutil, subprocess, sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/'scripts/rust_tools_benchmark'))
import real_cases
PINNED={'pathspec':('https://github.com/cpburnz/python-pathspec.git','74b1b133598d30c10203db11d7ac50b780e769c0','pathspec'), 'ordered-set':('https://github.com/rspeer/ordered-set.git','9dfc91c27c0c56df2536036bec4a5b3f717ef2ba','ordered_set')}
COMMON='''Implement the requested change in this Python repository. Preserve all existing behavior except the explicitly described fix. Add focused regression tests and document the public behavior. Production edits belong in {prefix}. Installed pytest is available: use python -m pytest; do not rely on tox. External grading uses your production package with preserved canonical upstream tests, independently of your test edits. Keep the final summary concise.\n\n'''
TASKS=[
('ordered-pop-index','ordered-set','''Fix OrderedSet.pop(index=-1) so popping any valid positive or negative integer index leaves the set's item-to-position lookup consistent. Currently popping from the middle leaves stale indices. Preserve the existing return value, default-last behavior, list-style __index__ handling, KeyError for an empty set and IndexError for out-of-range indices. Invalid index operations must leave the set unchanged. After each pop, index/get_loc/get_indexer, membership, indexing, add, discard and remove must continue to agree with the remaining iteration order. Do not change index(key)'s existing iterable-key behavior.'''),
('ordered-move-end','ordered-set','''Add OrderedSet.move_to_end(key, last=True), analogous to OrderedDict.move_to_end. If key exists, move its stored item to the last position, or the first position when last is false, preserving the relative order of every other item. Return None. Repeated moves and already-correct endpoint moves are harmless. Missing keys raise KeyError and leave the set unchanged; unhashable keys raise TypeError. Preserve the identity of the originally stored object even when the lookup key is a distinct equal object. All positional lookups and subsequent add/discard/remove operations must remain consistent. This task starts from the original repository and does not request any change to pop.'''),
('pathspec-tree-subdir','pathspec','''Expose the existing safe subdirectory traversal supported by pathspec.util.iter_tree_files through PathSpec.check_tree_files and PathSpec.match_tree_files. Add an optional keyword-only subdir=None parameter to both methods and forward it to iter_tree_files. Existing positional calls and behavior remain compatible. Relative subdirectories are relative to root; absolute subdirectories must lie inside root. Reject escaping subdirectories with ValueError using the existing utility semantics. Returned file paths and CheckResult.file remain relative to the original root, not relative to subdir. Preserve check results, negate handling in match_tree_files, on_error and follow_links behavior. GitIgnoreSpec should inherit this API. Document the parameter and add regression tests.'''),
('pathspec-copy','pathspec','''Add PathSpec.copy() returning a new path-spec instance of the same concrete class, with the same ordered compiled pattern objects and the same configured matching backend. Copy the pattern container into a distinct list, while preserving the identities of the compiled patterns. Matching/checking the copy must initially agree with the original, including include/exclude precedence and GitIgnoreSpec behavior. Later += operations on either instance must not affect the other. Support empty specs and subclasses that inherit the normal constructor. The original must remain unchanged, and the copy must have a separately initialized backend. Document the shallow-copy contract and add regression tests.''')]
def save(p,v): p.write_text(json.dumps(v,indent=2)+'\n')
def main():
 (HERE/'grade.py').write_text((HERE.parent/'common_grade.py').read_text()+(HERE/'checks.py').read_text())
 exports={}
 for name,(url,commit,prefix) in PINNED.items():
  repo=HERE/(name+'-git')
  if not repo.exists(): subprocess.run(['git','clone',url,str(repo)],check=True)
  exports[name]=real_cases.export_repository(repo,commit,HERE/(name+'-fixture'))
  save(HERE/(name+'-export.json'),exports[name])
 out=[]
 for tid,name,request in TASKS:
  ref=HERE/'references'/tid
  shutil.copytree(exports[name]['fixture'],ref)
  prefix=PINNED[name][2]
  path=ref/prefix/('__init__.py' if name=='ordered-set' else 'pathspec.py')
  code=path.read_text()
  if tid=='ordered-pop-index':
   code=code.replace('        elem = self.items[index]', '        import operator\n        index = operator.index(index)\n        elem = self.items[index]', 1)
   code=code.replace('        del self.map[elem]\n        return elem','        del self.map[elem]\n        for position, item in enumerate(self.items):\n            self.map[item] = position\n        return elem',1)
  elif tid=='ordered-move-end':
   insertion='''    def move_to_end(self, key, last=True):
        """Move an existing stored item to one endpoint, preserving other order."""
        index = self.map[key]
        item = self.items.pop(index)
        self.items.insert(len(self.items) if last else 0, item)
        for position, value in enumerate(self.items):
            self.map[value] = position

'''
   code=code.replace('    def clear(self) -> None:',insertion+'    def clear(self) -> None:',1)
  elif tid=='pathspec-tree-subdir':
   # Limit replacement to the two requested methods.
   for method,next_method in [('check_tree_files','\n\t@overload'),('match_tree_files',None)]:
    start=code.index('\tdef '+method+'(')
    end=code.index(next_method,start) if next_method else len(code)
    part=code[start:end]
    if method=='check_tree_files':
     part=part.replace('\t\tfollow_links: Optional[bool] = None,\n','\t\tfollow_links: Optional[bool] = None,\n\t\t*,\n\t\tsubdir: Optional[StrPath] = None,\n',1)
    else:
     part=part.replace('\t\tnegate: Optional[bool] = None,\n','\t\tnegate: Optional[bool] = None,\n\t\tsubdir: Optional[StrPath] = None,\n',1)
    part=part.replace('util.iter_tree_files(root, on_error=on_error, follow_links=follow_links)','util.iter_tree_files(root, on_error=on_error, follow_links=follow_links, subdir=subdir)',1)
    code=code[:start]+part+code[end:]
  else:
   insertion='''\tdef copy(self: Self) -> Self:
\t\t"""Return a shallow copy with its own pattern list and matching backend."""
\t\treturn self.__class__(list(self.patterns), backend=self._backend_name)

'''
   code=code.replace('\tdef __len__(self)',insertion+'\tdef __len__(self)',1)
  path.write_text(code)
  tests=['-o','addopts=','test/test_ordered_set.py'] if name=='ordered-set' else ['tests/test_01_util.py','tests/test_05_pathspec.py::CustomPatternBackendTest','-k','not test_03_subdir_4_case_insensitive_root']
  out.append(dict(id=tid,repository=name,export=exports[name],source_prefix=prefix,subject_module=prefix,prompt=COMMON.format(prefix=prefix)+request,grader=str(HERE/'grade.py'),reference=str(ref),pytest_args=tests,dependencies=[],coverage='Full canonical test/test_ordered_set.py with doctest addopts disabled' if name=='ordered-set' else 'Bounded canonical utility file plus CustomPatternBackendTest; optional native backend matrix and Windows-only case-insensitive-root test excluded prospectively'))
 save(HERE/'tasks.json',out)
 save(HERE/'preparation-failures.json',[{'step':'host pytest probe','reason':'host has no python alias and no python3 pytest; use pinned offline Docker runtime for admission','paid_attempts':0}])
if __name__=='__main__': main()
