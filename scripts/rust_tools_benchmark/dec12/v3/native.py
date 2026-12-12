"""Compact ordinary-shell reference; script text is sent and counted as a real call."""
SCRIPT = r'''import ast,json,pathlib,subprocess,sys
q,scope=sys.argv[1:]; p=pathlib.Path(scope); rows=[]
files=[p] if p.is_file() else [pathlib.Path(x) for x in subprocess.check_output(['rg','--files','-g','*.py','--',scope],text=True).splitlines()]
for f in sorted(files):
 try: text=f.read_bytes().decode('utf-8'); lines=text.splitlines(keepends=True)
 except (OSError,UnicodeError): continue
 nodes={}
 if f.suffix=='.py':
  try: nodes={n.lineno:n for n in ast.walk(ast.parse(text)) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef))}
  except SyntaxError: pass
 for i,line in enumerate(lines,1):
  if q not in line: continue
  n=nodes.get(i); a=min([i]+[d.lineno for d in n.decorator_list]) if n else max(1,i-2); b=n.end_lineno if n else min(len(lines),i+2)
  rows.append(dict(path=str(f),start=a,end=b,kind='definition' if n else 'window',source=''.join(lines[a-1:b])))
print(json.dumps(dict(items=rows,complete=True),ensure_ascii=False,separators=(',',':')))'''

PAGED_SCRIPT = SCRIPT.replace('q,scope=sys.argv[1:]', 'q,scope,offset=sys.argv[1:]').replace(
    "print(json.dumps(dict(items=rows,complete=True),ensure_ascii=False,separators=(',',':')))",
    "raw=json.dumps(dict(items=rows,complete=True),ensure_ascii=False,separators=(',',':')).encode(); start=int(offset); end=min(len(raw),start+12000)\n"
    "while end<len(raw) and raw[end]&192==128: end-=1\n"
    "print(json.dumps(dict(native_chunk=raw[start:end].decode(),next_offset=end if end<len(raw) else None,complete=end==len(raw)),ensure_ascii=False))")


def command(query, scope, offset=None):
    import shlex
    arguments = (query, scope) if offset is None else (query, scope, str(offset))
    return 'python3 -B -I -S -c ' + shlex.quote(SCRIPT if offset is None else PAGED_SCRIPT) + ' ' + ' '.join(map(shlex.quote, arguments))
