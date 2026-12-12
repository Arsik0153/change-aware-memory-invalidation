"""Frozen Dec11 tool-metadata audit. Never emits prompts, reasoning, commands or source.

Reads only paths selected by the frozen parent-final receipt; writes beside this file.
Source line digests exist only in memory to compare displayed lines, not provider tokens.
"""
from __future__ import annotations
import collections
import hashlib
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import shlex
import statistics

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
RECEIPT = ROOT / 'reports/rust-tools-diverse-hour-20261211/parent-final/receipt.json'
OLD_ROOTS = ('runs/rust-tools-diverse-hour-20261211/', 'runs/rust-tools-diverse-hour-20261211-continuation/')
MUTATION = {'patch', 'edit', 'write', 'code_tools_code_apply'}
READ = {'read', 'code_tools_code_read'}
SEARCH = {'grep', 'glob', 'code_tools_code_context'}
INSPECT = {'rg', 'grep', 'sed', 'cat', 'head', 'tail', 'ls', 'find'}

def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def load(path): return json.loads(path.read_text())
def union(intervals):
    merged=[]
    for first,last in sorted(intervals):
        assert last >= first
        if merged and first <= merged[-1][1]: merged[-1][1]=max(last,merged[-1][1])
        else: merged.append([first,last])
    return sum(last-first for first,last in merged)/1000

def stats(values):
    return {'sum':sum(values),'median':statistics.median(values),'min':min(values),'max':max(values)}

def norm(value,cwd,workspace):
    if not isinstance(value,str) or not value or '\0' in value: return None
    path=posixpath.normpath(value if value.startswith('/') else posixpath.join(cwd,value))
    if path == workspace: return '.'
    if not path.startswith(workspace.rstrip('/')+'/'): return None
    return path[len(workspace.rstrip('/'))+1:]

def text_parts(state):
    # Only tool output. Assistant text/reasoning/user prompts are never examined.
    return '\n'.join(c['text'] for c in state.get('content',[]) if c.get('type')=='text' and isinstance(c.get('text'),str))

def segments(command):
    try:
        lexer=shlex.shlex(command,posix=True,punctuation_chars=';&|')
        lexer.whitespace_split=True
        result=[[]]
        for token in lexer:
            if token and all(c in ';&|' for c in token): result.append([])
            else: result[-1].append(token)
        return [s for s in result if s]
    except ValueError: return []

def shell_kind(parts):
    if not parts: return 'other'
    flags=[]
    for s in parts:
        head=PurePosixPath(s[0]).name
        joined=' '.join(s)
        if re.search(r'\b(?:pytest|tox|unittest)\b',joined): flags.append('validation')
        elif head in INSPECT: flags.append('inspection')
        elif head in {'cd','pwd'}: flags.append('support')
        elif head=='git' and len(s)>1 and s[1] in {'status','diff'}: flags.append('status')
        else: flags.append('other')
    if 'validation' in flags: return 'validation' if set(flags)<={'validation','support','status'} else 'mixed'
    if 'inspection' in flags and set(flags)<={'inspection','support','status'}: return 'inspection'
    if set(flags)<={'status','support'}: return 'status'
    return 'other'

def numbered(text):
    return [(int(m.group(1)),m.group(2)) for line in text.splitlines()
            if (m:=re.match(r'^(\d+):[ ]?(.*)$',line))]

def compact(text,cwd,workspace):
    """Consume declared body_bytes, so source resembling headers is never parsed as metadata."""
    raw=text.encode();at=0;files={};spans=[];lines=[];hints=[];bodies={}
    while at<len(raw):
        stop=raw.find(b'\n',at)
        if stop<0:stop=len(raw)
        line=raw[at:stop].decode('utf8');at=min(stop+1,len(raw))
        if m:=re.match(r'^(F\d+) path=("(?:\\.|[^"\\])*") sha256=([a-f0-9]{64})$',line):
            path=norm(json.loads(m.group(2)),cwd,workspace)
            if path is not None:files[m.group(1)]=(path,m.group(3))
        m=re.match(r'^(B\d+) (F\d+) .*?bytes=(\d+)\.\.(\d+) lines=(\d+)\.\.(\d+).*?body_bytes=(\d+)(.*)$',line)
        if not m:continue
        n=int(m.group(7));assert at+n<=len(raw)
        body=raw[at:at+n];at+=n
        if m.group(2) not in files:continue
        path,hash_value=files[m.group(2)];first,last=int(m.group(5)),int(m.group(6))
        hints.append((path,first,last))
        if n:
            spans.append((path,first,last));bodies[m.group(1)]=(path,hash_value,int(m.group(3)),body)
            if first>0:
                for offset,value in enumerate(body.splitlines()):lines.append((path,first+offset,value,hash_value))
        elif 'source_in=' in m.group(8):
            # Coverage is present elsewhere in this same response; no duplicate body was emitted.
            spans.append((path,first,last))
        elif int(m.group(3))==int(m.group(4)) and 'source_complete=true' in line:
            spans.append((path,first,last))
    return spans,lines,hints

def git_diff_source(text,cwd,workspace):
    """Current-side hunk metadata only; removed old lines are not current source."""
    path=None;position=None;spans=[];lines=[]
    for line in text.splitlines():
        if line.startswith('diff --git '):path=None;position=None
        elif line.startswith('+++ b/'):
            path=norm(line[6:],cwd,workspace)
        elif path is not None and (m:=re.match(r'^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@',line)):
            position=int(m.group(1));count=int(m.group(2) or 1)
            if count:spans.append((path,position,position+count-1))
        elif path is not None and position is not None and line.startswith((' ','+')):
            lines.append((path,position,line[1:].encode(),None));position+=1
    return spans,lines

def parse_tool(part,round_index,workspace):
    name=part['name'];s=part['state'];inp=s.get('input',{});tm=part['time'];text=text_parts(s)
    t={'round':round_index,'name':name,'status':s['status'],'created':tm['created'],'start':tm['ran'],'end':tm['completed'],
       'kind':'other','spans':[],'lines':[],'hints':[],'hintpaths':set(),'changed':{},'signature':None,'declaration_hints':[],'diff_source':False,'patch_total_bytes':0,'patch_added_bytes':0,'patch_repeated_bytes':0,'exit':s.get('metadata',{}).get('exit')}
    if name in MUTATION:
        t['kind']='mutation'
        patch=inp.get('patchText','')
        t['patch_total_bytes']=len(patch.encode())
        for line in patch.splitlines(keepends=True):
            if line.startswith('+'):t['patch_added_bytes']+=len(line[1:].encode())
            elif line.startswith(('-', ' ')):t['patch_repeated_bytes']+=len(line[1:].encode())
        for item in s.get('metadata',{}).get('files',[]):
            path=norm(item.get('file'),workspace,workspace)
            if path is None:continue
            spans=[]
            for m in re.finditer(r'(?m)^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@',item.get('patch','')):
                first=int(m.group(1));count=int(m.group(2) or 1)
                if count:spans.append((max(1,first),first+count-1))
            t['changed'][path]=spans
        if not t['changed']:
            patch=inp.get('patchText','')
            for path in re.findall(r'(?m)^\*\*\* (?:Update|Add|Delete) File: (.+)$',patch):
                normalized=norm(path,workspace,workspace)
                if normalized is not None:t['changed'][normalized]=[]
    elif name in READ:
        t['kind']='read'
        if name=='read':
            path=norm(inp.get('path'),workspace,workspace)
            if text.startswith('Read directory '):
                t['kind']='discovery'
                for line in text.splitlines()[1:]:
                    if path is not None and re.fullmatch(r'[\w./-]+',line) and not line.endswith('/'):
                        value=norm(posixpath.join(path,line),workspace,workspace)
                        if value is not None:t['hintpaths'].add(value)
            elif path is not None:
                rows=numbered(text)
                if rows:
                    t['spans']=[(path,min(i for i,_ in rows),max(i for i,_ in rows))]
                    t['hints']=list(t['spans'])
                    t['lines']=[(path,i,v.encode(),None) for i,v in rows]
        else:t['spans'],t['lines'],t['hints']=compact(text,workspace,workspace)
    elif name=='code_tools_code_context':
        t['kind']='discovery_source';t['spans'],t['lines'],t['hints']=compact(text,workspace,workspace)
    elif name in {'grep','glob'}:
        t['kind']='discovery';current=None
        for line in text.splitlines():
            if name=='glob':
                if re.fullmatch(r'[\w./-]+\.[\w.-]+',line):
                    value=norm(line,workspace,workspace)
                    if value is not None:t['hintpaths'].add(value)
            elif m:=re.match(r'^(.+):$',line):
                current=norm(m.group(1),workspace,workspace)
            elif current is not None and (m:=re.match(r'^\s*Line (\d+):[ ]?(.*)$',line)):
                value=int(m.group(1));t['hints'].append((current,value,value))
                if re.match(r'^\s*(?:async\s+)?(?:def|class)\s+[^\W\d]\w*',m.group(2)):
                    t['declaration_hints'].append((current,value,value))
    elif name=='shell':
        command=inp.get('command','');parts=segments(command);kind=shell_kind(parts)
        t['kind']=kind
        t['signature']=hashlib.sha256(json.dumps([inp.get('workdir'),parts],sort_keys=True).encode()).hexdigest()
        cwd=posixpath.normpath(inp.get('workdir') or workspace)
        for segment in parts:
            if len(segment)>1 and segment[0]=='cd':cwd=posixpath.normpath(segment[1] if segment[1].startswith('/') else posixpath.join(cwd,segment[1]))
        if kind=='inspection':
            heads={PurePosixPath(p[0]).name for p in parts}
            if heads & {'rg','grep','find','ls'}:
                t['kind']='discovery'
                for line in text.splitlines():
                    if m:=re.match(r'^([^\s:]+)[-:](\d+)[-:](.*)$',line):
                        path=norm(m.group(1),cwd,workspace)
                        if path is not None:
                            n=int(m.group(2));t['hints'].append((path,n,n))
                            if re.match(r'^\s*(?:async\s+)?(?:def|class)\s+[^\W\d]\w*',m.group(3)):
                                t['declaration_hints'].append((path,n,n))
                    elif re.fullmatch(r'[\w./-]+\.[\w.-]+',line):
                        path=norm(line,cwd,workspace)
                        if path is not None:t['hintpaths'].add(path)
            # Only a single unpiped source reader has safely attributable output.
            elif len(parts)==1 and len(parts[0])>=2 and not s.get('metadata',{}).get('truncated'):
                q=parts[0];head=PurePosixPath(q[0]).name;path=norm(q[-1],cwd,workspace);first=None
                if head=='cat' and len(q)==2:first=1
                if head=='sed' and len(q)==4 and q[1]=='-n' and (m:=re.fullmatch(r'(\d+)(?:,(\d+))?p',q[2])):first=int(m.group(1))
                if head=='head' and len(q)==4 and q[1]=='-n' and q[2].isdigit():first=1
                if head=='tail' and len(q)==4 and q[1]=='-n' and re.fullmatch(r'\+\d+',q[2]):first=int(q[2][1:])
                if first is not None and path is not None and s.get('metadata',{}).get('exit')==0:
                    rows=text.splitlines()
                    if rows and not any('<bash_metadata>' in x or '<shell ' in x for x in rows):
                        t['kind']='read';t['spans']=[(path,first,first+len(rows)-1)]
                        t['hints']=list(t['spans']);t['lines']=[(path,first+i,v.encode(),None) for i,v in enumerate(rows)]
        if any(len(q)>1 and q[0]=='git' and q[1]=='diff' for q in parts):
            spans,lines=git_diff_source(text,cwd,workspace)
            if lines:t['diff_source']=True;t['spans'].extend(spans);t['lines'].extend(lines)
    if s['status']!='completed':t['spans']=[];t['lines']=[];t['hints']=[];t['hintpaths']=set();t['diff_source']=False;t['declaration_hints']=[]
    return t

def overlap(a,b):return a[0]==b[0] and max(a[1],b[1])<=min(a[2],b[2])
def sum_tokens(m):
    t=m['tokens'];return t['input']+t['output']+t['reasoning']+sum(t['cache'].values())

def audit(attempt):
    path=Path(attempt['folder'])/'attempt/evidence/messages.json';relative=str(path.relative_to(ROOT))
    assert relative.startswith(OLD_ROOTS) and sha(path)==attempt['messages_sha256']
    messages=load(path);assistant=[m for m in messages if m['type']=='assistant']
    users=[m for m in messages if m['type']=='user'];idle=[m for m in messages if m['type']=='idle'];assert len(users)==len(idle)==1
    assert sum(sum_tokens(m) for m in assistant)==attempt['tokens']
    workspace=load(path.parent/'session.json')['location']['directory'].rstrip('/')
    tools=[parse_tool(p,i,workspace) for i,m in enumerate(assistant) for p in m.get('content',[]) if p.get('type')=='tool']
    assert dict(collections.Counter(t['name'] for t in tools))==attempt['tools']
    begin,end=users[0]['time']['created'],idle[0]['time']['created'];duration=(end-begin)/1000
    for t in tools:assert begin<=t['created']<=t['start']<=t['end']<=end
    counts=collections.Counter();rounds=collections.defaultdict(list)
    for t in tools:
        rounds[t['round']].append(t);counts[t['kind']+'_calls']+=1
        counts['source_calls_with_attributed_lines']+=bool(t['lines'])
        counts['shell_source_location_calls_parsed']+=t['name']=='shell' and bool(t['hints'] or t['hintpaths'] or t['diff_source'])
        counts['git_diff_source_calls']+=t['diff_source']
        counts['discovery_calls_with_python_declaration_hits']+=bool(t['declaration_hints'])
    first_edit=min(t['round'] for t in tools if t['kind']=='mutation')
    acq={'read','discovery','discovery_source','inspection'}
    prefix=[]
    for i in range(first_edit):
        group=rounds[i]
        if group and all(t['kind'] in acq for t in group):prefix.append(i)
    counts['preedit_acquisition_only_rounds']=len(prefix)
    counts['all_rounds_before_first_mutation']=first_edit
    for t in tools:
        counts['patch_argument_bytes']+=t['patch_total_bytes']
        counts['patch_added_payload_bytes']+=t['patch_added_bytes']
        counts['patch_context_deleted_payload_bytes']+=t['patch_repeated_bytes']

    counts['assistant_rounds']=len(assistant);counts['patch_rounds']=sum(any(t['kind']=='mutation' for t in group) for group in rounds.values())
    hints=[];pathhints=[];declarations=[];changed={};locations_seen=set();exact_lines_seen={};validation_seen={}
    serial_rounds=set();post_rounds=set();repeat_validation_rounds=set();failure_repair_validation=0;pending_failed=False;repair_after_failure=False
    credited_serial_tools=set();credited_post_tools=set();credited_declaration_tools=set()
    for t in sorted(tools,key=lambda t:(t['start'],t['end'])):
        if t['kind']=='mutation' and t['status']=='completed':
            changed.update({p:(t['round'],bounds) for p,bounds in t['changed'].items()})
            hints=[h for h in hints if h[0][0] not in t['changed']];pathhints=[h for h in pathhints if h[0] not in t['changed']];declarations=[h for h in declarations if h[0][0] not in t['changed']]
            validation_seen.clear()
            if pending_failed:repair_after_failure=True
        if t['kind']=='validation':
            counts['validation_success_calls']+=t['exit']==0;counts['validation_failed_calls']+=t['exit'] not in (0,None)
            if t['signature'] in validation_seen:
                counts['identical_validation_without_known_edit_calls']+=1
                if t['round']>validation_seen[t['signature']]:repeat_validation_rounds.add(t['round'])
            validation_seen[t['signature']]=t['round']
            if repair_after_failure:failure_repair_validation+=1;repair_after_failure=False;pending_failed=False
            if t['exit'] not in (0,None):pending_failed=True
        if t['diff_source']:
            paths={span[0] for span in t['spans']}
            after={path for path in paths if path in changed and changed[path][0]<t['round']}
            counts['postedit_git_diff_source_calls']+=bool(after)
            counts['postedit_git_diff_source_locations']+=len(after)
        if t['kind']=='read' and t['spans']:
            counts['delivered_read_calls']+=1
            per_path=collections.defaultdict(list)
            for span in t['spans']:per_path[span[0]].append(span)
            linked=[];declared=[];post=[];hunk_covered=[]
            for path_value,spans in per_path.items():
                linked_hits=[h for h in hints if h[1]<t['round'] and h[2]<=t['created'] and any(overlap(span,h[0]) for span in spans)]
                linked_paths=[h for h in pathhints if h[0]==path_value and h[1]<t['round'] and h[2]<=t['created']]
                link=bool(linked_hits or linked_paths)
                linked.append(link)
                decl=any(r<t['round'] and done<=t['created'] and any(overlap(span,h) for span in spans) for h,r,done in declarations)
                declared.append(decl)
                counts['serial_read_locations_overlapping_declaration_hit']+=decl
                if link:
                    counts['serial_discovery_to_read_locations']+=1
                    counts['serial_physical_range_overlap_locations']+=bool(linked_hits)
                    counts['serial_listing_path_links']+=bool(linked_paths)
                    counts['serial_links_involving_shell']+=any(h[3]=='shell' for h in linked_hits+linked_paths)
                    counts['serial_links_from_named_context']+=any(h[3]=='code_tools_code_context' for h in linked_hits+linked_paths)
                earlier=changed.get(path_value)
                after=earlier is not None and earlier[0]<t['round'];post.append(after)
                if after:
                    counts['postedit_reread_locations']+=1
                    hunk_covered.append(all(any(lo<=span[1] and span[2]<=hi for lo,hi in earlier[1]) for span in spans))
            if linked and all(linked):counts['serial_linked_read_calls']+=1;credited_serial_tools.add(id(t))
            if declared and all(declared):counts['serial_declaration_linked_read_calls']+=1;credited_declaration_tools.add(id(t))
            if post and all(post):counts['postedit_only_read_calls']+=1;credited_post_tools.add(id(t))
            if any(post):counts['postedit_reread_calls']+=1
            if hunk_covered and all(hunk_covered):counts['postedit_reads_inside_patch_hunks_calls']+=1
        for path_value,n,value,file_hash in t['lines']:
            counts['displayed_source_lines']+=1;counts['displayed_source_bytes_proxy']+=len(value)+1
            location=(path_value,n)
            if location in locations_seen:counts['repeated_physical_line_observations']+=1
            locations_seen.add(location)
            key=(path_value,n,hashlib.sha256(value).digest())
            if key in exact_lines_seen:
                counts['identical_displayed_line_copies']+=1;counts['identical_displayed_line_bytes_proxy']+=len(value)+1
                if t['name']=='shell' or exact_lines_seen[key][0]=='shell':counts['identical_line_copies_involving_shell']+=1
                if file_hash is not None and file_hash==exact_lines_seen[key][1]:counts['same_file_sha_identical_line_copies']+=1
            else:exact_lines_seen[key]=(t['name'],file_hash)
        if t['kind'] in {'discovery','discovery_source'}:
            declarations.extend((h,t['round'],t['end']) for h in t['declaration_hints'])
            hints.extend((h,t['round'],t['end'],t['name']) for h in t['hints']);pathhints.extend((p,t['round'],t['end'],t['name']) for p in t['hintpaths'])
    for i,group in rounds.items():
        if group and all(id(t) in credited_serial_tools for t in group):serial_rounds.add(i)
        if group and all(id(t) in credited_post_tools for t in group):post_rounds.add(i)
    declaration_rounds={i for i,g in rounds.items() if g and all(id(t) in credited_declaration_tools for t in g)}
    counts['serial_declaration_read_only_round_candidates']=len(declaration_rounds)
    repeat_validation_rounds={i for i in repeat_validation_rounds if all(t['kind']=='validation' for t in rounds[i])}
    counts['serial_read_only_round_candidates']=len(serial_rounds)
    counts['postedit_read_only_round_candidates']=len(post_rounds)
    counts['identical_validation_only_round_candidates']=len(repeat_validation_rounds)
    counts['failed_validation_then_edit_then_validation_sequences']=failure_repair_validation
    tools_union=union([(t['start'],t['end']) for t in tools]);patch_lag=union([(t['created'],t['start']) for t in tools if t['kind']=='mutation'])
    validation_indices={i for i,g in rounds.items() if g and all(t['kind']=='validation' for t in g)}
    validation_non_tool=union([(assistant[i]['time']['created'],assistant[i]['time']['completed']) for i in validation_indices])-union([(t['start'],t['end']) for t in tools if t['round'] in validation_indices])
    adjacent_validation={i for i in validation_indices if i>0 and any(t['kind']=='mutation' and t['status']=='completed' for t in rounds[i-1])}
    adjacent_credit=union([(assistant[i]['time']['created'],assistant[i]['time']['completed']) for i in adjacent_validation])-union([(t['start'],t['end']) for t in tools if t['round'] in adjacent_validation])
    counts['adjacent_edit_validation_round_candidates']=len(adjacent_validation)
    patch_execution=union([(t['start'],t['end']) for t in tools if t['kind']=='mutation'])
    def credit(indices):return union([(assistant[i]['time']['created'],assistant[i]['time']['completed']) for i in indices])
    envelopes={'preedit_all_rounds_oracle':set(range(first_edit)),'preedit_acquisition_oracle':set(prefix),'serial_discovery_read_collapse':serial_rounds,'declaration_hit_read_collapse':declaration_rounds,'postedit_source_receipts':post_rounds,
               'identical_validation_no_known_edit':repeat_validation_rounds,'serial_plus_postedit':serial_rounds|post_rounds,
               'preedit_oracle_plus_postedit':set(prefix)|post_rounds}
    ceilings={k:{'candidate_rounds':len(v),'credited_assistant_envelope_seconds':credit(v),
                 'conditional_full_floor_seconds':attempt['full_seconds']-credit(v),
                 'conditional_speedup':attempt['full_seconds']/(attempt['full_seconds']-credit(v)),
                 'candidate_round_usage_upper_tokens':sum(sum_tokens(assistant[i]) for i in v)} for k,v in envelopes.items()}
    for key,indices,extra in [('edit_validation_composition',adjacent_validation,0),('preedit_oracle_plus_edit_validation_composition',set(prefix)|adjacent_validation,credit(set(prefix)))]:
        saved=adjacent_credit+extra
        ceilings[key]={'candidate_rounds':len(indices),'credited_assistant_envelope_seconds':saved,'conditional_full_floor_seconds':attempt['full_seconds']-saved,'conditional_speedup':attempt['full_seconds']/(attempt['full_seconds']-saved),'candidate_round_usage_upper_tokens':sum(sum_tokens(assistant[i]) for i in indices)}
    # Separate extravagant ceiling: all patch argument lag vanishes, but edits/tests still execute.
    lag_intervals=[(t['created'],t['start']) for t in tools if t['kind']=='mutation']
    oracle_intervals=[(assistant[i]['time']['created'],assistant[i]['time']['completed']) for i in prefix]
    generous_credit=union(oracle_intervals+lag_intervals)
    ceilings['preedit_oracle_plus_zero_patch_argument_lag']={'candidate_rounds':len(prefix),'credited_assistant_envelope_seconds':generous_credit,'conditional_full_floor_seconds':attempt['full_seconds']-generous_credit,'conditional_speedup':attempt['full_seconds']/(attempt['full_seconds']-generous_credit),'candidate_round_usage_upper_tokens':sum(sum_tokens(assistant[i]) for i in prefix)}
    return {'arm':attempt['arm'],'pair':attempt['task_id'],'counts':dict(counts),'full_seconds':attempt['full_seconds'],'tokens':attempt['tokens'],
            'user_wait_seconds':duration,'tool_union_seconds':tools_union,'non_tool_wait_seconds':duration-tools_union,
            'patch_argument_emission_dispatch_seconds':patch_lag,'patch_execution_seconds':patch_execution,
            'validation_only_non_tool_envelope_seconds':validation_non_tool,'adjacent_edit_validation_non_tool_seconds':adjacent_credit,
            'patch_argument_dispatch_share_wait':patch_lag/duration,
            'patch_round_non_tool_envelope_seconds':credit({i for i,g in rounds.items() if any(t['kind']=='mutation' for t in g)})-union([(t['start'],t['end']) for t in tools if any(x['kind']=='mutation' for x in rounds[t['round']])]),
            'seconds_until_first_mutation':(min(t['start'] for t in tools if t['kind']=='mutation')-begin)/1000,
            'ceilings':ceilings,'messages_sha256':attempt['messages_sha256'],'session_metadata_sha256':sha(path.parent/'session.json')}

def main():
    assert union([(0,1000),(500,1500)])==1.5
    assert norm('../escape','/workspace','/workspace') is None
    assert overlap(('a',1,5),('a',5,9)) and not overlap(('a',1,4),('b',1,4))
    receipt_sha=sha(RECEIPT);receipt=load(RECEIPT);assert len(receipt['attempts'])==20
    assert collections.Counter(a['arm'] for a in receipt['attempts'])=={'native':10,'rust':10}
    rows=[audit(a) for a in receipt['attempts']]
    numeric=['user_wait_seconds','tool_union_seconds','non_tool_wait_seconds','patch_argument_emission_dispatch_seconds','patch_execution_seconds','validation_only_non_tool_envelope_seconds','adjacent_edit_validation_non_tool_seconds','patch_argument_dispatch_share_wait','patch_round_non_tool_envelope_seconds','seconds_until_first_mutation']
    arms={}
    for arm in ['native','rust']:
        group=[r for r in rows if r['arm']==arm];counts=sum((collections.Counter(r['counts']) for r in group),collections.Counter())
        ceilings={}
        for key in group[0]['ceilings']:
            ceilings[key]={metric:stats([r['ceilings'][key][metric] for r in group]) for metric in group[0]['ceilings'][key]}
            ceilings[key]['sessions_with_candidates']=sum(r['ceilings'][key]['candidate_rounds']>0 for r in group)
            ceilings[key]['conditional_floor_at_most_half_own_full_sessions']=sum(r['ceilings'][key]['conditional_speedup']>=2 for r in group)
            ceilings[key]['candidate_usage_upper_share_total']=sum(r['ceilings'][key]['candidate_round_usage_upper_tokens'] for r in group)/sum(r['tokens'] for r in group)
        arms[arm]={'sessions':len(group),'counts':dict(counts),'time':{k:stats([r[k] for r in group]) for k in numeric},'ceilings':ceilings,
                   'identical_displayed_line_byte_proxy_share':counts['identical_displayed_line_bytes_proxy']/counts['displayed_source_bytes_proxy']}
    paired={}
    for key in rows[0]['ceilings']:
        ratios=[]
        for task in sorted({r['pair'] for r in rows}):
            pair={r['arm']:r for r in rows if r['pair']==task}
            ratios.append(pair['rust']['ceilings'][key]['conditional_full_floor_seconds']/pair['native']['full_seconds'])
        paired[key]={'rust_floor_over_frozen_native_full':stats(ratios),'pairs_at_most_half_native':sum(x<=.5 for x in ratios)}
    result={'schema':'cami-dec11-round-ceilings/1','classification':'Historical conditional envelope bounds, never simulated wins',
            'scope':'Only the 20 Dec11 parent-final sessions; no Dec12 tasks/results, holdouts, model calls, builds or Docker',
            'receipt_sha256':receipt_sha,'analysis_sha256':sha(Path(__file__)),
            'message_sha256s':sorted(r['messages_sha256'] for r in rows),'session_metadata_sha256s':sorted(r['session_metadata_sha256'] for r in rows),'arms':arms,'paired_conditional_floors':paired,
            'definitions':{'round':'One observed assistant message; parallel tools share a round and are not separate model round trips.',
                'serial':'Declaration edges recognize Python def/class in returned hit text, not an exact literal-query-name guarantee. Later source read has a prior completed search/listing/name-resolution location in an earlier round; whole-round credit requires every tool in that later round to be a linked read.',
                'postedit':'Explicit Read/code_read calls only; git diff source observations are separate and do not authorize deleting verification commands. A later delivered read targets a path from an earlier completed native mutation; edit-hunk containment is counted separately.',
                'duplicate':'Attributed Read/context/simple-reader/current-git-diff lines only, excluding grep text. Same normalized path, physical line and displayed line text; comparison hashes remain in memory. Not a provider-request/token or full-source freshness proof.',
                'patch_lag':'Observed tool created-to-ran envelope: argument emission plus dispatch/queue; never pure model CPU or pure reasoning time.',
                'ceiling':'For validation composition, delete only assistant-envelope time outside retained tool execution. For other round scenarios, delete selected observed assistant envelopes at zero replacement cost, holding other elapsed gaps/behavior fixed. Oracle pre-edit deletion assumes all acquisition evidence was available without those generations.',
                'usage_upper':'Entire usage of candidate rounds, including cache and all prior context; NOT causal token savings. Added prefetch/receipt tokens and later replay changes are unmeasured.'},
            'limitations':['One old authored observation per arm/task; no prospective efficacy or causal attribution.',
                'Only tool parts, timestamps, usage counters and location/source-line metadata are analyzed; no prompts, reasoning or raw bodies are emitted.',
                'Unknown/mixed shell commands remain outside strict removable-round credit. Directory/grep/rg output parsing is conservative; unmatched discovery edges are missed.',
                'Native and simple-shell lines are compared as displayed text after line-ending normalization, not certified original physical bytes. Source-line bytes are a proxy, not wire bytes or tokens.',
                'No final serialized provider bodies: source-history replay, true prefix-cache effects and billable savings cannot be established.',
                'Post-edit reads may be necessary for verification; validation can reveal real defects. Identical tests can depend on external state. Candidate counts do not authorize deleting work.',
                'Timing is saved wall-clock trace time, not isolated inference/CPU/queue measurement; patch generation and waiting cannot be separated further.',
                'Bounds ignore acquisition replacement cost and possible downstream changes; not predictions or a route-specific 2x guarantee.']}
    assert sha(RECEIPT)==receipt_sha
    for a in receipt['attempts']:assert sha(Path(a['folder'])/'attempt/evidence/messages.json')==a['messages_sha256']
    (OUT/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    lines=['# Потолок сокращения модельных раундов: старые 20 сессий 11 декабря','',
      'Разбор только замороженного `parent-final/receipt.json`: 10 native и 10 Rust. Новых моделей, Docker, сборок и чтения заданий/результатов 12 декабря нет. Исходные свидетельства не изменялись. В JSON нет команд, символов, путей исходников, патчей, тела исходного кода или рассуждений; только агрегаты и хеши входов.','',
      '| Наблюдаемый агрегат по 10 сессиям | Native | Rust |','|---|---:|---:|']
    keys=['assistant_rounds','preedit_acquisition_only_rounds','all_rounds_before_first_mutation','serial_linked_read_calls','serial_read_only_round_candidates','serial_declaration_read_only_round_candidates','serial_physical_range_overlap_locations','serial_links_involving_shell','postedit_reread_calls','postedit_git_diff_source_calls','postedit_read_only_round_candidates','postedit_reads_inside_patch_hunks_calls','identical_validation_without_known_edit_calls','identical_validation_only_round_candidates','failed_validation_then_edit_then_validation_sequences','adjacent_edit_validation_round_candidates','identical_displayed_line_copies','identical_line_copies_involving_shell','source_calls_with_attributed_lines','shell_source_location_calls_parsed','patch_argument_bytes','patch_added_payload_bytes','patch_context_deleted_payload_bytes']
    for key in keys:lines.append(f"| {key} | {arms['native']['counts'].get(key,0)} | {arms['rust']['counts'].get(key,0)} |")
    lines+=['','| Медиана времени, с | Native | Rust |','|---|---:|---:|']
    for key in numeric:lines.append(f"| {key} | {arms['native']['time'][key]['median']:.4f} | {arms['rust']['time'][key]['median']:.4f} |")
    lines+=['','| Условное удаление полных наблюдаемых конвертов раундов; медиана множителя к собственной стороне | Native | Rust |','|---|---:|---:|']
    for key in arms['native']['ceilings']:lines.append(f"| {key} | {arms['native']['ceilings'][key]['conditional_speedup']['median']:.3f}× | {arms['rust']['ceilings'][key]['conditional_speedup']['median']:.3f}× |")
    lines+=['','Это **не смоделированные победы**: удаляются наблюдаемые интервалы при нулевой цене замены и неизменном остальном ходе. Oracle до правки предполагает заранее доступные правильные сведения и не доказывает, что явных ссылок пользователя достаточно. Вызовы параллельных инструментов не превращены в отдельные модельные раунды. Совпадение места поиска/чтения не доказывает причинную необходимость, полноту или релевантность.','',
      f"Доля повторно выданных одинаковых строк в прокси исходных байтов: native {arms['native']['identical_displayed_line_byte_proxy_share']:.1%}, Rust {arms['rust']['identical_displayed_line_byte_proxy_share']:.1%}. Это не доля токенов провайдера: сериализованные модельные запросы отсутствуют. Учитываются только надёжно атрибутированные Read/context, простой shell-reader и текущая сторона git diff; это нижняя наблюдаемая выборка, не весь shell-вывод. Grep/rg дают связи мест/диапазонов, а не доказательство одинаковых исходных байтов. Отдельно учтены совпадения с участием shell. Полный hash файла подтверждён только там, где он присутствует в Rust-метаданных.",'',
      'created→ran у patch — наблюдаемое окно передачи аргументов и диспетчеризации, включающее ожидание; считать его чистой генерацией/рассуждением нельзя. ran→completed — исполнение patch. Остаток пользовательского ожидания также включает очередь, транспорт и накладные расходы.','',
      'Проверочные циклы не объявляются лишними: failed validation→edit→validation часто подтверждает исправление реального дефекта. Повтор одной команды без известной правки — лишь кандидат; внешнее состояние и разные цели проверки могут быть существенны.','',
      f"Oracle-устранение выбранных acquisition-only раундов даёт для Rust медиану {arms['rust']['ceilings']['preedit_acquisition_oracle']['conditional_speedup']['median']:.3f}× и максимум {arms['rust']['ceilings']['preedit_acquisition_oracle']['conditional_speedup']['max']:.3f}× к его собственному времени; 2× не достигается ни в одной из 10 сессий даже при нулевой цене замены. К зафиксированному native медиана условного Rust/native остаётся {paired['preedit_acquisition_oracle']['rust_floor_over_frozen_native_full']['median']:.3f}. Это не потолок любых будущих изменений: сохранены генерация правок, проверки и остальные задержки.",'',
      f"Более щедрый preedit_all_rounds_oracle удаляет вообще все модельные раунды до первого mutation, включая статусы/прочие действия: медиана Rust {arms['rust']['ceilings']['preedit_all_rounds_oracle']['conditional_speedup']['median']:.3f}×, максимум {arms['rust']['ceilings']['preedit_all_rounds_oracle']['conditional_speedup']['max']:.3f}×; число случаев 2×: {arms['rust']['ceilings']['preedit_all_rounds_oracle']['conditional_floor_at_most_half_own_full_sessions']}/10. Он также оставляет генерацию самой правки и дальнейшую работу. Это наиболее широкий проверенный здесь начальный oracle, а не осуществимость автопоиска по пользовательскому тексту.",'',
      '**Наибольший наблюдаемый резерв среди acquisition-механизмов — разрешённая пользователем точная выдача до первой генерации**, а не дополнительная полировка времени инструментов или receipts после правки. Реализуемый вариант должен иметь строгую границу разрешений, AGENTS/instruction parity и видимое происхождение данных; если установленный API этого не даёт, его нельзя выпускать ради достижения численного ориентира. Ни один подсчёт здесь не доказывает заявленные 2× и 50% токенов.','',
      f"**Следующая практическая гипотеза после безопасной выдачи до первого запроса — последовательная композиция native edit→уже выбранная validation без промежуточного модельного планирования**, с сохранением всех фактических проверок, native-разрешений, hooks и истории. У Rust найдено {arms['rust']['counts']['adjacent_edit_validation_round_candidates']} непосредственно соседних validation-only раундов после правки; их немодельное исполнение не удаляется. Условное удаление только нетуловой части этих раундов даёт медиану {arms['rust']['ceilings']['edit_validation_composition']['conditional_speedup']['median']:.3f}×; вместе с oracle-выдачей до правки — {arms['rust']['ceilings']['preedit_oracle_plus_edit_validation_composition']['conditional_speedup']['median']:.3f}×. Это измеримый кандидат, но не обещание 2×: выбор проверки может зависеть от результата правки.",'',
      f"У всех Rust-сессий есть native patch: {arms['rust']['counts']['mutation_calls']} вызова; медиана created→ran {arms['rust']['time']['patch_argument_emission_dispatch_seconds']['median']:.2f} с. Однако {arms['rust']['counts']['patch_added_payload_bytes']/arms['rust']['counts']['patch_argument_bytes']:.1%} байтов patch-аргументов — добавляемый новый payload, а повторённый старый/контекстный payload составляет только {arms['rust']['counts']['patch_context_deleted_payload_bytes']/arms['rust']['counts']['patch_argument_bytes']:.1%}. Одно удаление рамок/старого текста не устраняет основную генерацию нового кода/тестов; число байтов не позволяет пропорционально вычесть время или токены.",'',
      'Совместный столбец preedit_oracle_plus_zero_patch_argument_lag — намеренно чрезмерный потолок: он бесплатно удаляет и всю раннюю выдачу, и всё окно аргументов/диспетчеризации patch, включая обязательную генерацию нового кода. Это не реализуемый прогноз. Отдельно измеренный validation-only non-tool envelope обозначает возможный резерв последовательного edit→validate без промежуточного модельного планирования; сами проверки и разбор ошибок остаются обязательными.', '',
      'Для этой гипотезы нужны точные эквивалентные правки, неизменные проверки разрешений и tool hooks/история, сохранение локальных AGENTS-инструкций, отсутствие скрытого исходного контекста и парное измерение полных токенов/времени/качества. Трассы не оправдывают приоритет простых post-edit source receipts: явных повторных Read/code_read по изменённому файлу у Rust нет; отдельные показы git diff посчитаны отдельно, их проверочные команды не удаляются. Низкое новое дублирование строк также не доказывает малый повтор истории: без конечных provider bodies он не измерен.','',
      'Воспроизведение: `python3 reports/rust-tools-2x-dec12/rounds/analyze.py`. Скрипт проверяет 20 message SHA из старой квитанции до/после и пишет только рядом с собой.','',
      'Ограничения:','']+[f'- {item}' for item in result['limitations']]
    (OUT/'README.md').write_text('\n'.join(lines)+'\n')
    print(json.dumps({'sessions':20,'output':'reports/rust-tools-2x-dec12/rounds/result.json','rust_preedit_oracle_median':arms['rust']['ceilings']['preedit_all_rounds_oracle']['conditional_speedup']['median']}))
if __name__=='__main__':main()
