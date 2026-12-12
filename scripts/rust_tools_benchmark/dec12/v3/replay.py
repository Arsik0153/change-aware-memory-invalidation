"""Actual credential-free OpenCode screen; oracle is used only after replay stops."""
import argparse
import hashlib
import http.server
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import native


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def schema_sha(tools):
    value = sorted(tools, key=lambda tool: tool.get('name', ''))
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def catalog(binary, root):
    requests = [{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2024-11-05', 'capabilities': {}, 'clientInfo': {'name': 'offline-schema-freeze', 'version': '1'}}},
                {'jsonrpc': '2.0', 'method': 'notifications/initialized'}, {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list', 'params': {}}]
    process = subprocess.run([str(binary.resolve()), '--root', str(root), '--profile', 'fast'],
        input=''.join(json.dumps(value) + '\n' for value in requests), capture_output=True, text=True, timeout=15)
    if process.returncode:
        raise RuntimeError('credential-free schema freeze failed')
    return next(value['result']['tools'] for value in map(json.loads, process.stdout.splitlines()) if value.get('id') == 2)


def bare_name(query):
    match = re.match(r'(?:async\s+)?(?:def|class)\s+([A-Za-z_]\w*)', query.strip())
    return match.group(1) if match else None


def footer(text):
    return mcp_blocks(text, with_footer=True)[1]


def lossless_text(value):
    """Unwrap only known transport envelopes, preserving source/native JSON intact."""
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            return value
        if isinstance(parsed, dict) and ('items' in parsed or 'native_chunk' in parsed):
            return value
        if isinstance(parsed, (dict, list)):
            unwrapped = lossless_text(parsed)
            return unwrapped if unwrapped else value
        return value
    if isinstance(value, list):
        return '\n'.join(lossless_text(item) for item in value)
    if isinstance(value, dict):
        if value.get('type') in ('text', 'output_text') and isinstance(value.get('text'), str):
            return value['text']
        for key in ('content', 'stdout', 'output'):
            if key in value:
                return lossless_text(value[key])
        return json.dumps(value, ensure_ascii=False)
    return ''


def mcp_blocks(text, *, with_footer=False):
    paths, hashes, rows, prior = {}, {}, [], {}
    raw, position, audit = text.encode(), 0, {}
    pattern = r'^B(\d+) F(\d+) [^\n]*?bytes=(\d+)\.\.(\d+) lines=(\d+)\.\.(\d+) ([^\n]*)$'
    while position < len(raw):
        end = raw.find(b'\n', position)
        if end < 0:
            break
        line = raw[position:end].decode('utf-8')
        position = end + 1
        if line.startswith('[cami '):
            try:
                audit = json.JSONDecoder().raw_decode(line[6:])[0]
            except ValueError:
                pass
        file_match = re.match(r'^F(\d+) path=', line)
        if file_match:
            try:
                paths[file_match.group(1)] = json.JSONDecoder().raw_decode(line[file_match.end():])[0]
                digest = re.search(r' sha256=([a-f0-9]{64})', line)
                hashes[file_match.group(1)] = digest.group(1) if digest else None
            except ValueError:
                pass
        match = re.match(pattern, line)
        if not match:
            continue
        metadata = match.group(7)
        size = re.search(r'body_bytes=(\d+)', metadata)
        complete = re.search(r'complete=(file|definition|range|false)', metadata)
        if not size:
            continue
        count = int(size.group(1))
        source = raw[position:position + count]
        position += count
        reference = re.search(r'source_in=B(\d+)', metadata)
        if reference and reference.group(1) in prior:
            old = prior[reference.group(1)]
            offset = int(match.group(3)) - old['byte_start']
            source = old['source'].encode()[offset:offset + int(match.group(4)) - int(match.group(3))]
        row = {'path': paths.get(match.group(2)), 'byte_start': int(match.group(3)), 'byte_end': int(match.group(4)),
               'file_sha256': hashes.get(match.group(2)),
               'start': int(match.group(5)), 'end': int(match.group(6)), 'source': source.decode('utf-8', errors='strict'),
               'complete': complete.group(1) if complete else None, 'body_bytes': count}
        rows.append(row)
        prior[match.group(1)] = row
    return (rows, audit) if with_footer else rows


def first_action(route, case):
    if route == 'native-shell':
        return 'shell', {'command': native.command(case['query'], case['scope']), 'workdir': '/workspace'}, 'native'
    if route == 'native-direct':
        if case['scope_is_file']:
            return 'read', {'path': case['scope']}, 'read'
        return 'grep', {'pattern': re.escape(case['query']), 'path': case['scope']}, 'grep'
    selector = 'names' if route == 'v2-best' and bare_name(case['query']) else 'queries'
    value = bare_name(case['query']) if selector == 'names' else case['query']
    return 'code_tools_code_get', {selector: [value], 'paths': [case['scope']], 'max_bytes': 16384}, selector


def visible_next(state, text):
    """Only current tool text/public task inputs; no expected span, AST oracle or IDs."""
    case = state['case']
    if state['stage'] in ('native', 'fallback', 'native-page'):
        try:
            value = json.loads(text)
        except ValueError:
            value = None
        if isinstance(value, dict) and value.get('complete') is True and not state.get('tool_truncated'):
            return None, 'visible native complete record'
        if isinstance(value, dict) and value.get('next_offset') is not None:
            offset = value['next_offset']
        else:
            offset = 0
        state['stage'] = 'native-page'
        return ('shell', {'command': native.command(case['query'], case['scope'], offset), 'workdir': '/workspace'}), 'visible native truncation/incomplete record'
    if state['stage'] == 'grep':
        paths = re.findall(r'(?m)^(/workspace/[^\n]+\.py):?\s*$', text)
        paths = list(dict.fromkeys(paths))
        if paths:
            state['stage'] = 'read'
            return [('read', {'path': path}) for path in paths], 'paths from actual native grep output; ordinary full reads'
    elif state['stage'] == 'read' and 'Read file ' in text and not state.get('tool_truncated') and not text.lstrip().startswith(('Error:', 'ENOENT')):
        return None, 'visible ordinary native read'
    elif state['stage'] in ('names', 'queries', 'files'):
        audit = footer(text)
        blocks = mcp_blocks(text)
        state['evidence_blocks'].extend(blocks)
        blocks = state['evidence_blocks']
        literal_blocks = [block for block in blocks if case['query'] in block['source']]
        literal_evidence = bool(literal_blocks)
        if state['stage'] == 'files' and any(block['complete'] == 'file' and block['path'] == case['scope'] for block in blocks):
            return None, 'complete explicit input file acquired, including a real literal/absence check'
        queries = audit.get('get', {}).get('queries', {})
        matches = queries.get('matched_lines')
        observed_hits = {(block['path'], block['start'] + index) for block in blocks for index, line in enumerate(block['source'].splitlines()) if case['query'] in line}
        visible_query_coverage = (isinstance(matches, list) and queries.get('scan_complete') is True and len(observed_hits) >= sum(matches))
        cursor = audit.get('continuation')
        if cursor and cursor not in state['cursors'] and state['round'] < 5:
            state['cursors'].add(cursor)
            arguments = {**state['arguments'], 'cursor': cursor}
            return ('code_tools_code_get', arguments), 'follow actual exposed continuation without changing selectors'
        incomplete = any(block['complete'] == 'false' for block in blocks) or audit.get('deferred_results', 0) > 0
        names_audit = audit.get('get', {}).get('names', [])
        unresolved = bool(re.search(r'"(?:status|state)"\s*:\s*"(?:ambiguous|unresolved|not_found|deferred)"', json.dumps(names_audit)))
        if isinstance(names_audit, dict):
            unresolved |= any(isinstance(count, (int, float)) and count > 0 and status != 'resolved_static' for status, count in names_audit.items())
        incomplete = incomplete or bool(cursor) or unresolved
        complete_hits = {(block['path'], block['start'] + index) for block in blocks if block['complete'] in ('definition', 'file')
                         for index, line in enumerate(block['source'].splitlines()) if case['query'] in line}
        declaration_hits = {(block['path'], block['start'] + index) for block in blocks for index, line in enumerate(block['source'].splitlines())
                            if case['query'] in line and re.match(r'^\s*(?:async\s+)?(?:def|class)\s', line)}
        if not incomplete and not state.get('tool_truncated') and complete_hits and declaration_hits <= complete_hits:
            if state['stage'] == 'names' or visible_query_coverage:
                return None, 'all visible declaration hits covered by complete source after exposed pages exhausted'
        if case['scope_is_file'] and not re.search(r'(?m)^F\d+ path=', text) and state['stage'] != 'files':
            state['stage'] = 'files'
            return ('code_tools_code_get', {'files': [{'path': case['scope']}], 'max_bytes': 16384}), 'explicit input file after visible no-discovery; same for both MCP versions'
        if state['stage'] == 'queries' and visible_query_coverage and not incomplete and not state.get('tool_truncated'):
            # A literal window not visibly beginning a declaration is sufficient
            # for the window contract. This is deliberately not a hidden AST test.
            declaration_line = any(case['query'] in line and re.match(r'^\s*(?:async\s+)?(?:def|class)\s', line) for block in literal_blocks for line in block['source'].splitlines())
            if not declaration_line:
                return None, 'visible literal window/no-match, no declaration header in returned source'
    state['stage'] = 'fallback'
    state['evidence_blocks'] = []
    return ('shell', {'command': native.command(case['query'], case['scope']), 'workdir': '/workspace'}), 'common literal discovery/source extraction after visible unresolved or incomplete contract'


def inside():
    sys.path[:0] = ['/opt/harness', '/opt/benchmark', '/opt/dec12']
    from container_common import PrivateServer, EXPECTED_BINARY_SHA
    from worker import messages, summarize, wait_plugins
    import controlled as common
    spec = json.loads(Path('/spec.json').read_text())
    out = Path('/proof')
    assert sha(Path('/opt/opencode')) == EXPECTED_BINARY_SHA
    all_rows = []
    for arm in spec['arm_order']:
        started = time.monotonic()
        local = Path('/tmp') / arm
        local.mkdir()
        active = {}
        class Stub(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass
            def do_POST(self):
                received = time.monotonic_ns()
                raw = self.rfile.read(int(self.headers['Content-Length'])).decode()
                body = json.loads(raw)
                active['raw'].append(raw)
                active['wire'].append(body)
                fresh = [item for item in body.get('input', []) if item.get('type') == 'function_call_output' and item.get('call_id') in active['pending']]
                text = '\n'.join(lossless_text(item.get('output', '')) for item in fresh)
                active['tool_truncated'] = False
                if active['pending']:
                    observed, _ = messages(server, active['sid'])
                    facts = [{'id': part['id'], 'status': part.get('state', {}).get('status'),
                              'truncated': part.get('state', {}).get('metadata', {}).get('truncated'),
                              'exit': part.get('state', {}).get('metadata', {}).get('exit')}
                             for message in observed for part in message.get('content', [])
                             if part.get('type') == 'tool' and part.get('id') in active['pending']]
                    active['completion_metadata'].append(facts)
                    active['tool_truncated'] = any(row['truncated'] is True for row in facts)
                active['outputs'].append(text)
                if active['round'] == 0:
                    name, arguments, stage = first_action(active['route'], active['case'])
                    active['stage'] = stage
                    action, reason = (name, arguments), 'predeclared initial route from public literal only'
                else:
                    action, reason = visible_next(active, text)
                if active['round'] >= 8:
                    action, reason = None, 'fixed eight-call-round ceiling; incomplete remains failure'
                active['decisions'].append({'received_request': len(active['wire']), 'reason': reason, 'stage': active['stage']})
                active['pending'] = set()
                if action is None:
                    items = [{'type': 'message', 'id': 'msg_done', 'role': 'assistant', 'status': 'completed',
                              'content': [{'type': 'output_text', 'text': 'CONTROL_DONE', 'annotations': []}]}]
                else:
                    actions = action if isinstance(action, list) else [action]
                    active['round'] += 1
                    items = []
                    for index, (name, arguments) in enumerate(actions):
                        item = common.function(name, arguments, active['round'], index)
                        items.append(item)
                        active['pending'].add(item['call_id'])
                        active['calls'].append(item)
                    active['arguments'] = actions[-1][1]
                payload = ''.join('data: ' + json.dumps(event) + '\n\n' for event in common.events(items, len(active['wire']))).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                self.wfile.write(payload)
                self.wfile.flush()
                active['timeline'].append({'received_ns': received, 'finished_ns': time.monotonic_ns(), 'raw_bytes': len(raw.encode()), 'synthetic_response_bytes': len(payload)})
        stub = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Stub)
        threading.Thread(target=stub.serve_forever, daemon=True).start()
        plugin = local / 'recorder'
        plugin.mkdir()
        (plugin / 'package.json').write_text('{"type":"module","exports":"./index.js"}')
        address = f'http://127.0.0.1:{stub.server_port}/control'
        (plugin / 'index.js').write_text("export default {id:'cami.v3_offline',setup:async api=>{await api.session.hook('http.request',event=>{event.request=new Request(" + json.dumps(address) + ",event.request);});}};")
        config = json.loads(json.dumps(spec['configurations']['native' if arm == 'native' else 'rust']))
        config['plugins'].append(str(plugin))
        if arm != 'native':
            config['mcp']['servers']['code_tools']['command'][0] = '/opt/v2' if arm == 'v2' else '/opt/v3-server'
        config['providers']['openai']['models'] = {'gpt-6.1-sol': {'modelID': 'gpt-6.1-sol', 'package': '@opencode/ai/providers/openai/responses',
            'variants': [{'id': 'high', 'settings': {'reasoningEffort': 'high'}}], 'capabilities': {'tools': True, 'input': ['text'], 'output': ['text'], 'reasoning': {'supported': True, 'effort': ['high']}}}}
        env = {'PATH': '/usr/local/bin:/usr/bin:/bin'}
        for key, suffix in [('XDG_CONFIG_HOME', 'config'), ('XDG_DATA_HOME', 'data'), ('XDG_CACHE_HOME', 'cache'), ('XDG_STATE_HOME', 'state'), ('OPENCODE_TEST_HOME', 'home'), ('HOME', 'home')]:
            path = local / suffix
            path.mkdir(exist_ok=True)
            env[key] = str(path)
        config_path = local / 'config/opencode/opencode.json'
        config_path.parent.mkdir()
        save(config_path, config)
        overlay = local / 'task-env.json'
        save(overlay, {})
        env.update(OPENCODE_DB=str(local / 'synthetic.sqlite3'), OPENCODE_CONFIG=str(config_path), OPENCODE_CONFIG_DIR=str(config_path.parent),
            OPENCODE_CONFIG_PROJECT_DISABLE='1', OPENCODE_DISABLE_MODELS_FETCH='1', OPENCODE_DISABLE_CLAUDE_CODE='1', OPENCODE_DISABLE_AUTOUPDATE='1',
            CAMI_TASK_PROXY_ENV_FILE=str(overlay), CAMI_TASK_PROXY_AUDIT_FILE=str(local / 'task-env-audit.jsonl'), CAMI_WIRE_COUNTS_FILE=str(out / (arm + '-counts.jsonl')))
        private = local / 'private'
        private.mkdir()
        server = PrivateServer(env, Path('/workspace'), private)
        try:
            server.wait_ready()
            server.request('POST', '/api/credential', {'integrationID': 'openai', 'value': {'type': 'oauth', 'methodID': 'chatgpt-headless', 'refresh': 'SYNTHETIC_REFRESH_NOT_A_CREDENTIAL', 'access': 'SYNTHETIC_ACCESS_NOT_A_CREDENTIAL', 'expires': 4102444800000}, 'activate': True})
            wait_plugins(server, 'native' if arm == 'native' else 'rust', 'replacement')
            if arm != 'native':
                deadline = time.monotonic() + 20
                while True:
                    rows = server.request('GET', '/api/mcp?location%5Bdirectory%5D=%2Fworkspace')['data']
                    if rows and all(row['status']['status'] == 'connected' for row in rows):
                        break
                    if time.monotonic() > deadline:
                        raise TimeoutError('MCP registration')
                    time.sleep(.05)
                time.sleep(1)
            startup = time.monotonic() - started
            for case in spec['cases']:
                routes = ['native-shell'] if arm == 'native' else ['v2-best', 'v2-query'] if arm == 'v2' else ['v3-query']
                if arm == 'native' and (case['id'] in ('tiny', 'ordinary') or case['scope_is_file']):
                    routes.append('native-direct')
                for route in routes:
                    active.clear()
                    active.update(case=case, route=route, raw=[], wire=[], outputs=[], pending=set(), round=0, cursors=set(), calls=[], decisions=[], timeline=[], stage='initial', arguments={}, completion_metadata=[], tool_truncated=False, evidence_blocks=[])
                    folder = out / (route + '-' + case['id'])
                    folder.mkdir()
                    begin = time.monotonic()
                    created = server.request('POST', '/api/session', {'location': {'directory': '/workspace'}, 'title': 'Authored source acquisition', 'agent': 'research', 'model': spec['model']})['data']
                    active['sid'] = created['id']
                    prompt = 'Find the exact literal ' + json.dumps(case['query']) + ' in ' + case['scope'] + '. Return complete Python declarations when the literal matches a real declaration header, otherwise the exact matching lines with two surrounding lines. Preserve ambiguity and explicit no-match. Scope is an explicit ' + ('file.' if case['scope_is_file'] else 'directory.')
                    server.request('POST', f'/api/session/{created["id"]}/prompt', {'text': prompt})
                    deadline = time.monotonic() + 60
                    while time.monotonic() < deadline:
                        final = server.request('GET', f'/api/session/{created["id"]}')['data']
                        if final.get('outcome') in ('succeeded', 'failed', 'interrupted') and final.get('time', {}).get('idle'):
                            break
                        time.sleep(.05)
                    else:
                        raise TimeoutError('controlled source session')
                    entries, pages = messages(server, created['id'])
                    summary = summarize(final, entries, True)
                    expected_names = {'read', 'grep', 'glob', 'shell', 'patch', 'execute', 'skill'} if arm == 'native' else {'code_tools_code_get', 'shell', 'patch', 'execute', 'skill'}
                    inventory_valid = bool(active['wire']) and all({tool.get('name') for tool in body.get('tools', [])} == expected_names for body in active['wire'])
                    schemas_valid = bool(active['wire']) and all(schema_sha(body.get('tools', [])) == spec['schema_expectations'][arm] for body in active['wire'])
                    row = {'arm': arm, 'route': route, 'case': case['id'], 'client_seconds': time.monotonic() - begin, 'shared_arm_startup_seconds': startup,
                        'outcome': final.get('outcome'), 'inventory_valid': inventory_valid, 'schemas_match_frozen': schemas_valid, 'tool_rounds': active['round'], 'provider_stub_requests': len(active['wire']), 'summary': summary,
                        'visible_decisions': active['decisions'], 'timeline': active['timeline']}
                    for name, value in [('row.json', row), ('wire.json', active['wire']), ('raw-wire.json', active['raw']), ('outputs.json', active['outputs']), ('generated-calls.json', active['calls']), ('completion-metadata.json', active['completion_metadata']), ('messages.json', entries), ('session.json', final), ('pages.json', pages)]:
                        save(folder / name, value)
                    all_rows.append(row)
        finally:
            server.stop()
            stub.shutdown()
    save(out / 'rows.json', all_rows)


def host(args):
    sys.path.insert(0, str(HERE.parent))
    import recovery_v2
    import controlled
    run = recovery_v2.base.live.run
    began = time.monotonic()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    args.out.chmod(0o700)
    evidence = args.out / 'evidence'
    evidence.mkdir(mode=0o700)
    os.chown(evidence, 65534, 65534)
    recovery_v2.base.admit(args.out)
    plan = json.loads(args.plan.read_text())
    if json.loads(args.plan.with_name('seal.json').read_text())['sha256'] != sha(args.plan):
        raise ValueError('selection seal mismatch')
    workspace = args.out / 'workspace'
    workspace.mkdir()
    for corpus in plan['corpus']:
        source = Path(corpus['fixture'])
        if run.real_cases.inventory(source, corpus['symlinks']) != corpus['inventory']:
            raise ValueError('selected real corpus changed')
        shutil.copytree(source, workspace / corpus['workspace_prefix'], symlinks=True)
    workspace.chmod(0o700)
    os.chown(workspace, 65534, 65534)
    subprocess.run(['git', 'init', '-q', str(workspace)], check=True)
    run.lifecycle.chown_owned(workspace / '.git')
    public = [{key: value for key, value in case.items() if key != 'expected'} for case in plan['cases']]
    for case in public:
        case['scope_is_file'] = (workspace / case['scope']).is_file()
    configurations = {arm: run.configuration(arm, 'replacement', 64, 'context') for arm in ('native', 'rust')}
    for configuration in configurations.values():
        configuration['compaction'] = {'auto': True}
    command = configurations['rust']['mcp']['servers']['code_tools']['command']
    command[command.index('context')] = 'fast'
    image = subprocess.check_output(['docker', 'image', 'inspect', args.image, '--format', '{{.Id}}'], text=True).strip()
    reference = HERE.parents[3] / 'runs/dec12-fast-image-a-r2/native-parallel-read/wire.json'
    builtin = json.loads(reference.read_text())[0]['tools']
    expectations = {'native': schema_sha(builtin)}
    for arm, binary in [('v2', args.v2), ('v3', args.v3)]:
        tools = catalog(binary, workspace)
        save(args.out / ('catalog-' + arm + '.json'), tools)
        serialized = [tool for tool in builtin if tool['name'] not in ('read', 'grep', 'glob')]
        serialized += [{'type': 'function', 'name': 'code_tools_' + tool['name'], 'description': tool['description'], 'parameters': tool['inputSchema'], 'strict': False} for tool in tools]
        expectations[arm] = schema_sha(serialized)
    runtime = args.out / 'runtime'
    runtime.mkdir()
    for path in HERE.glob('*'):
        if path.is_file():
            shutil.copyfile(path, runtime / path.name)
    pins = {str((run.ROOT / path).resolve()): digest for path, digest in run.source_pins().items()}
    for directory in (HERE, runtime, args.capture):
        pins.update({str(path.resolve()): sha(path) for path in directory.rglob('*') if path.is_file() and '__pycache__' not in path.parts})
    for path in (args.v2, args.v3, args.opencode, reference, args.plan, HERE.parent / 'controlled.py', HERE.parent / 'recovery.py', HERE.parent / 'recovery_v2.py', HERE.parent / 'live.py'):
        pins[str(path.resolve())] = sha(path)
    for binary in (args.v2, args.v3):
        for path in [binary.parent / 'manifest.json', *(binary.parent / 'source').rglob('*')]:
            if path.is_file():
                pins[str(path.resolve())] = sha(path)
    spec = {'schema': 'cami-v3-offline-replay/1', 'plan_sha256': sha(args.plan), 'plan_path': str(args.plan.resolve()), 'image': image, 'cases': public,
        'arm_order': ['native', 'v2', 'v3'], 'model': {'providerID': 'openai', 'id': 'gpt-6.1-sol', 'variant': 'high'}, 'configurations': configurations,
        'v2_sha256': sha(args.v2), 'v3_sha256': sha(args.v3), 'opencode_sha256': sha(args.opencode),
        'schema_expectations': expectations, 'native_schema_reference_sha256': sha(reference), 'all_input_pins': pins,
        'source_pins': {p.name: sha(p) for p in HERE.glob('*') if p.is_file()},
        'capture_pins': {str(p.relative_to(args.capture)): sha(p) for p in args.capture.rglob('*') if p.is_file()},
        'initial_resources': recovery_v2.base.resources(args.out), 'shared_source_preparation_seconds': time.monotonic() - began,
        'real_model_calls': 0, 'real_credentials_read': False, 'network': 'none',
        'policy': 'No oracle in worker/spec. Initial routes use public literal only; visible continuation/error/completeness controls recovery. Hidden path exact-file no-discovery recovers with explicit files read. All costs retained; no live claim.'}
    name = 'cami-v3-control-' + uuid.uuid4().hex
    argv = ['docker', 'run', '--name', name, '--rm', '--pull=never', '--network=none', '--user=65534:65534', '--cap-drop=ALL', '--security-opt=no-new-privileges', '--read-only', '--memory=1200m', '--cpus=1', '--pids-limit=128', '--tmpfs', '/tmp:rw,nosuid,nodev,size=512m', '--workdir', '/workspace']
    mounts = [(evidence, '/proof', False), (workspace, '/workspace', False), (runtime, '/opt/v3', True), (HERE.parent, '/opt/dec12', True), (run.HERE, '/opt/benchmark', True), (run.HARNESS, '/opt/harness', True),
              (args.opencode.resolve(), '/opt/opencode', True), (args.v2.resolve(), '/opt/v2', True), (args.v3.resolve(), '/opt/v3-server', True), (args.capture.resolve(), '/opt/task-env-plugin', True), (args.out / 'specification.json', '/spec.json', True)]
    for source, target, readonly in mounts:
        argv += ['--mount', f'type=bind,src={source},dst={target}' + (',readonly' if readonly else '')]
    argv += ['--entrypoint', 'python', image, '-B', '/opt/v3/replay.py', '--inside']
    save(args.out / 'command.json', argv)
    spec['command_sha256'] = sha(args.out / 'command.json')
    spec['shared_source_preparation_seconds'] = time.monotonic() - began
    save(args.out / 'specification.json', spec)
    save(args.out / 'seal.json', {'sha256': sha(args.out / 'specification.json')})
    print(json.dumps({'specification': str(args.out / 'specification.json'), 'sha256': sha(args.out / 'specification.json'), 'phase': 'frozen before Docker', 'real_model_calls': 0}), flush=True)
    if not args.freeze_only:
        execute(args.out)


def execute(out):
    sys.path.insert(0, str(HERE.parent))
    import recovery_v2
    out = out.resolve()
    spec = json.loads((out / 'specification.json').read_text())
    if json.loads((out / 'seal.json').read_text())['sha256'] != sha(out / 'specification.json'):
        raise ValueError('replay seal mismatch')
    def verify_inputs():
        for path, digest in spec['all_input_pins'].items():
            if sha(Path(path)) != digest:
                raise ValueError('frozen controller/runtime/binary/capture/corpus binding changed')
        if sha(out / 'command.json') != spec['command_sha256']:
            raise ValueError('frozen container command changed')
        plan = json.loads(Path(spec['plan_path']).read_text())
        for corpus in plan['corpus']:
            actual = recovery_v2.base.live.run.real_cases.inventory(out / 'workspace' / corpus['workspace_prefix'], corpus['symlinks'])
            if actual != corpus['inventory']:
                raise ValueError('copied source bytes/modes/links changed')
    verify_inputs()
    if (out / 'process.json').exists() or (out / 'evidence/rows.json').exists():
        raise ValueError('never replay a terminal or partial execution in place')
    recovery_v2.base.admit(out)
    argv = json.loads((out / 'command.json').read_text())
    name = argv[argv.index('--name') + 1]
    began = time.monotonic()
    samples = []
    with (out / 'process.log').open('w') as stream:
        process = subprocess.Popen(argv, stdout=stream, stderr=subprocess.STDOUT)
        try:
            while process.poll() is None:
                samples.append(recovery_v2.base.resources(out))
                if recovery_v2.guard(samples) or time.monotonic() - began > 600:
                    raise RuntimeError('own replay resource/deadline guard')
                time.sleep(1)
        finally:
            if process.poll() is None:
                subprocess.run(['docker', 'rm', '--force', name], capture_output=True)
                process.wait(timeout=10)
            save(out / 'process.json', {'returncode': process.returncode, 'seconds': time.monotonic() - began, 'resources': samples})
    if process.returncode:
        raise RuntimeError('replay failed; all evidence retained')
    verify_inputs()
    for path in (out / 'evidence').rglob('*'):
        os.chown(path, 0, 0, follow_symlinks=False)
        path.chmod(0o700 if path.is_dir() else 0o600)
    os.chown(out / 'evidence', 0, 0)
    (out / 'evidence').chmod(0o700)
    save(out / 'input-verification.json', {'before_and_after_match': True, 'pins': len(spec['all_input_pins'])})
    elapsed = time.monotonic() - began
    save(out / 'workflow.json', {'execution_seconds': elapsed, 'shared_preparation_seconds': spec['shared_source_preparation_seconds'],
        'seconds': elapsed + spec['shared_source_preparation_seconds'], 'scope': 'full source/catalog preparation plus all startup/replay/export/cleanup; post-run oracle and explicit review pause reported separately'})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inside', action='store_true')
    parser.add_argument('--plan', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--v2', type=Path)
    parser.add_argument('--v3', type=Path)
    parser.add_argument('--opencode', type=Path, default=Path('/root/.opencode/bin/opencode'))
    parser.add_argument('--capture', type=Path, default=(HERE.parents[3] if len(HERE.parents) > 3 else Path('/')) / 'runs/dec12-wire-runtime-r2')
    parser.add_argument('--image', default='cami-rust-tools-dev:20261209')
    parser.add_argument('--freeze-only', action='store_true')
    parser.add_argument('--execute-freeze', type=Path)
    args = parser.parse_args()
    if args.inside:
        inside()
    elif args.execute_freeze:
        execute(args.execute_freeze)
    else:
        host(args)


if __name__ == '__main__':
    main()
