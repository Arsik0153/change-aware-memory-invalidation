"""One private native OpenCode session; no evaluator or expected answers."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, '/opt/harness')
import container_common as common  # noqa: E402
import container_worker as existing  # noqa: E402

OUT = Path('/state/evidence')


def task_environment(environment):
    result = dict(environment)
    # Keep trusted Python imports for this worker, while native user commands
    # use Python's ordinary cwd imports, as in the existing isolated worker.
    result.pop('PYTHONSAFEPATH', None)
    return result


def write(name, value):
    common.write(OUT / name, value)


def wait_plugins(server, arm, profile, timeout=30, *, retention=False):
    """Plugin.Info active means setup and registrations completed in this binary."""
    required = {'opencode.tool.shell', 'opencode.tool.patch', 'opencode.tool.skill',
                'cami.task_proxy_environment'}
    reads = {'opencode.tool.read', 'opencode.tool.grep', 'opencode.tool.glob'}
    excluded = reads if arm == 'rust' and profile == 'replacement' else set()
    required |= reads - excluded
    if retention:
        required.add('cami.working_set')
    started = time.monotonic()
    polls = 0
    while True:
        remaining = timeout - (time.monotonic() - started)
        if remaining <= 0:
            raise TimeoutError('installed plugin readiness deadline')
        rows = server.request('GET', '/api/plugin?location%5Bdirectory%5D=%2Fworkspace', timeout=remaining)['data']
        polls += 1
        states = {row.get('id'): row.get('state', {}).get('status') for row in rows}
        if excluded & states.keys():
            raise ValueError('excluded native plugin is installed')
        if any(states.get(key) == 'failed' for key in required):
            raise ValueError('required plugin failed activation')
        if all(states.get(key) == 'active' for key in required):
            return {'source': 'GET /api/plugin Plugin.Info state=active after setup/registration',
                    'seconds': time.monotonic() - started, 'polls': polls,
                    'required': sorted(required), 'excluded': sorted(excluded),
                    'observed_states': states}
        time.sleep(min(.1, max(0, timeout - (time.monotonic() - started))))


def messages(server, sid):
    entries, pages, seen = [], [], set()
    cursor = None
    for _ in range(1000):
        query = {'limit': '200', **({'cursor': cursor} if cursor else {'order': 'asc'})}
        page = server.request('GET', f'/api/session/{sid}/message?' + __import__('urllib.parse', fromlist=['urlencode']).urlencode(query))
        pages.append({'count': len(page['data']), 'cursor': page.get('cursor')})
        for item in page['data']:
            if item['id'] in seen:
                raise ValueError('repeated message ID')
            seen.add(item['id'])
            entries.append(item)
        following = page.get('cursor', {}).get('next')
        if not page['data'] or not following:
            return entries, pages
        if following == cursor:
            raise ValueError('pagination did not advance')
        cursor = following
    raise ValueError('pagination limit')


def summarize(session, entries, export_complete):
    assistants = [m for m in entries if m.get('type') == 'assistant']
    sums = {'input': 0, 'output': 0, 'reasoning': 0, 'cache': {'read': 0, 'write': 0}}
    tools = []
    normalized_fields_complete = True
    for message in assistants:
        usage = message.get('tokens', {})
        try:
            parts = [usage[key] for key in ('input', 'output', 'reasoning')]
            parts += [usage['cache'][key] for key in ('read', 'write')]
            normalized_fields_complete = normalized_fields_complete and all(
                type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in parts)
        except (KeyError, TypeError):
            normalized_fields_complete = False
        for key in ('input', 'output', 'reasoning'):
            sums[key] += usage.get(key, 0)
        for key in ('read', 'write'):
            sums['cache'][key] += usage.get('cache', {}).get(key, 0)
        for part in message.get('content', []):
            if part.get('type') == 'tool':
                state = part.get('state', {})
                timestamps = part.get('time', {})
                duration = (timestamps['completed'] - timestamps['ran']) / 1000 if all(k in timestamps for k in ('completed', 'ran')) else None
                output_field = 'content' if 'content' in state else 'output' if 'output' in state else None
                exit_code = state.get('metadata', {}).get('exit') if part.get('name') == 'shell' else None
                success = state.get('status') == 'completed'
                if part.get('name') == 'shell':
                    success = None if exit_code is None else success and exit_code == 0
                tools.append({'name': part.get('name'), 'id': part.get('id'), 'status': state.get('status'),
                              'elapsed_seconds': duration,
                              'command_exit_code': exit_code,
                              'success': success,
                              'output_field': output_field,
                              'output_json_bytes': len(json.dumps(state[output_field], ensure_ascii=False).encode()) if output_field else None})
    tokens = session.get('tokens')
    terminal = session.get('outcome') in ('succeeded', 'failed', 'interrupted') and bool(session.get('time', {}).get('idle'))
    complete = (export_complete and normalized_fields_complete and terminal and bool(assistants) and tokens == sums
                and all(m.get('time', {}).get('completed') and not m.get('error') for m in assistants))
    return {'session_tokens': tokens, 'message_token_sum': sums,
            'known_observed_tokens': existing.reported_tokens(tokens) if tokens else None,
            'observed_tokens': existing.reported_tokens(tokens) if complete else None,
            'usage_complete': complete, 'assistant_requests': len(assistants), 'tools': tools,
            'failed_tool_calls': sum(t['status'] == 'error' for t in tools),
            'failed_commands': sum(t['command_exit_code'] is not None and t['command_exit_code'] != 0 for t in tools),
            'tool_attributable_provider_tokens': None,
            'token_attribution_limit': 'Actual serialized provider request spans and schemas unavailable; session totals are observed native normalization, hidden retries/billing unverified.',
            'provider_tiers': [(m.get('native') or {}).get('serviceTier') for m in assistants]}


def episode_fence(entries, previous_ids, prompt):
    """Require a new genuine user, completed assistants and a subsequent idle."""
    added = [m for m in entries if m['id'] not in previous_ids]
    users = [i for i, m in enumerate(added) if m.get('type') == 'user' and m.get('text') == prompt]
    if len(users) != 1:
        return None
    current = added[users[0]:]
    assistants = [m for m in current if m.get('type') == 'assistant']
    if (not assistants or current[-1].get('type') != 'idle'
            or any(not m.get('time', {}).get('completed') for m in assistants)):
        return None
    if any(p.get('state', {}).get('status') not in ('completed', 'error')
           for m in assistants for p in m.get('content', []) if p.get('type') == 'tool'):
        return None
    if current[-1].get('outcome') == 'succeeded' and assistants[-1].get('finish') != 'stop':
        return None
    return {'user_id': current[0]['id'], 'assistant_ids': [m['id'] for m in assistants],
            'idle_id': current[-1]['id'], 'outcome': current[-1].get('outcome')}


def episode_turns(server, sid, specification, result, deadline):
    """Current-turn JSONL only; controller owns every future prompt and grader."""
    import queue
    import threading
    commands = queue.Queue()
    def receive():
        for line in sys.stdin:
            commands.put(line)
        commands.put(None)
    threading.Thread(target=receive, daemon=True).start()
    def emit(event):
        print(json.dumps(event, allow_nan=False), flush=True)
    def command():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('episode IPC deadline')
        line = commands.get(timeout=remaining)
        if not line:
            raise EOFError('episode controller disconnected')
        return json.loads(line)
    emit({'event': 'episode_ready'})
    seen_turns = set()
    before_usage = 0
    before_components = {'input': 0, 'output': 0, 'reasoning': 0, 'cache': {'read': 0, 'write': 0}}
    while True:
        turn = command()
        if turn == {'op': 'finish'}:
            emit({'event': 'episode_finished'})
            return
        if (set(turn) != {'op', 'turn_id', 'prompt'} or turn['op'] != 'turn'
                or not isinstance(turn['prompt'], str) or not turn['prompt']
                or not isinstance(turn['turn_id'], str) or turn['turn_id'] in seen_turns):
            raise ValueError('invalid current-turn command')
        seen_turns.add(turn['turn_id'])
        previous, _ = messages(server, sid)
        previous_ids = {m['id'] for m in previous}
        prior_idle = server.request('GET', f'/api/session/{sid}')['data'].get('time', {}).get('idle')
        started = time.monotonic()
        server.request('POST', f'/api/session/{sid}/prompt', {'text': turn['prompt']})
        while time.monotonic() < deadline:
            session = server.request('GET', f'/api/session/{sid}')['data']
            if existing.reported_tokens(session['tokens']) > specification['token_budget']:
                raise RuntimeError('episode observed token threshold exceeded (may overshoot)')
            if session.get('time', {}).get('idle') and session['time']['idle'] != prior_idle:
                entries, pages = messages(server, sid)
                fence = episode_fence(entries, previous_ids, turn['prompt'])
                if fence and fence['outcome'] == session.get('outcome'):
                    break
            time.sleep(.25)
        else:
            raise TimeoutError('episode turn deadline')
        summary = summarize(session, entries, True)
        answers = [p.get('text', '') for m in entries if m['id'] in fence['assistant_ids']
                   for p in m.get('content', []) if p.get('type') == 'text']
        answer = answers[-1] if answers else ''
        usage = summary['known_observed_tokens']
        delta = None
        if summary['usage_complete']:
            delta = {key: session['tokens'][key] - before_components[key] for key in ('input', 'output', 'reasoning')}
            delta['cache'] = {key: session['tokens']['cache'][key] - before_components['cache'][key] for key in ('read', 'write')}
            if any(value < 0 for value in [delta['input'], delta['output'], delta['reasoning'], *delta['cache'].values()]):
                raise ValueError('episode cumulative normalized usage decreased')
        receipt = {'turn_id': turn['turn_id'], 'terminal_fence': fence, 'answer': answer,
                   'client_seconds': time.monotonic() - started,
                   'cumulative_usage': summary, 'normalized_token_delta': delta,
                   'observed_token_delta': usage - before_usage if usage is not None else None}
        current = OUT / 'episode-current'
        current.mkdir(exist_ok=True)
        for name, value in [('receipt.json', receipt), ('messages.json', entries), ('session.json', session),
                            ('message-pages.json', pages)]:
            common.write(current / name, existing.public(value))
        result['answers'].append(answer)
        result['turns'].append({'turn_id': turn['turn_id'], 'message_count': len(entries),
                                'outcome': session.get('outcome'), 'terminal_fence': fence})
        operational = summary['usage_complete'] and fence['outcome'] == 'succeeded'
        emit({'event': 'turn_terminal', 'turn_id': turn['turn_id'], 'operational': operational,
              'known_observed_tokens': usage, 'usage_complete': summary['usage_complete']})
        if command() != {'op': 'ack', 'turn_id': turn['turn_id']}:
            raise ValueError('snapshot ACK mismatch')
        if not operational:
            raise RuntimeError('episode turn failed')
        before_usage = usage
        before_components = session['tokens']


def main():
    specification = json.loads(sys.stdin.readline())
    OUT.mkdir(parents=True, exist_ok=True)
    private = Path('/state/server-private')
    private.mkdir(parents=True, exist_ok=True)
    existing.load_redaction_secrets()
    server = common.PrivateServer(task_environment(os.environ), Path('/workspace'), private)
    existing.SECRETS.add(server.password)
    (private / 'server-password.private').write_text(server.password)
    os.chmod(private / 'server-password.private', 0o600)
    result = {'status': 'failed', 'answers': [], 'turns': [], 'usage_complete': False}
    sid, entries, complete = None, [], False
    started = time.monotonic()
    try:
        boundary = {'workspace': str(Path.cwd()),
                    'host_repo_visible': os.access('/root/apps/change-aware-memory-invalidation', os.R_OK),
                    'docker_socket_visible': Path('/var/run/docker.sock').exists(),
                    'evaluation_visible': Path('/grade.py').exists(),
                    'grader_directory_visible': Path('/grader').exists(),
                    'reference_directory_visible': Path('/references').exists(),
                    'uid': os.getuid()}
        write('boundary.json', boundary)
        assert boundary == {'workspace': '/workspace', 'host_repo_visible': False,
                            'docker_socket_visible': False, 'evaluation_visible': False,
                            'grader_directory_visible': False, 'reference_directory_visible': False, 'uid': 65534}
        write('mounts.json', {'mountinfo': Path('/proc/self/mountinfo').read_text()})
        if specification.get('runtime_subject'):
            subject = specification['runtime_subject']
            probe = '''import importlib,json,pathlib,sys
module=importlib.import_module(sys.argv[1])
origin=pathlib.Path(module.__file__).resolve()
expected=pathlib.Path('/workspace')/sys.argv[2]
assert origin.is_relative_to(expected), str(origin)
print(json.dumps({'module':module.__name__,'file':str(origin),'python':sys.executable}))
'''
            process = subprocess.run([sys.executable, '-c', probe, subject['module'], subject['source_prefix']],
                                     cwd='/', env=task_environment(os.environ), capture_output=True, text=True, timeout=15)
            write('runtime-provenance.json', {'returncode': process.returncode, 'stdout': process.stdout,
                                              'stderr': existing.public(process.stderr), 'outside_project_cwd': True})
            assert process.returncode == 0, 'normal editable runtime import provenance failed'
        write('readiness.json', existing.public(server.wait_ready()))
        query = '?location%5Bdirectory%5D=%2Fworkspace'
        registry_deadline = time.monotonic() + 30
        while True:
            catalog = server.request('GET', '/api/mcp' + query)['data']
            if specification['arm'] == 'native':
                if catalog:
                    raise ValueError('unexpected MCP on native baseline')
                break
            if len(catalog) == 1 and catalog[0]['name'] == 'code_tools':
                status = catalog[0]['status']['status']
                if status == 'connected':
                    break
                if status != 'pending':
                    raise ValueError('MCP terminal startup error')
            if time.monotonic() > registry_deadline:
                raise TimeoutError('MCP readiness')
            time.sleep(.1)
        write('mcp.json', existing.public(catalog))
        write('plugin-readiness.json', wait_plugins(server, specification['arm'],
                                                   specification.get('candidate_profile', 'additive'),
                                                   retention=specification.get('retention', False)))
        created = server.request('POST', '/api/session', {'location': {'directory': '/workspace'},
                                 'title': 'Rust tools development comparison', 'agent': 'research', 'model': specification['model']})['data']
        sid = created['id']
        assert created['location']['directory'] == '/workspace' and created['model'] == specification['model']
        write('binding.json', existing.public(created))
        write('cgroup-before.json', existing.cgroup())
        result['startup_seconds'] = time.monotonic() - started
        agent_started = time.monotonic()
        deadline = time.monotonic() + specification['timeout_seconds']
        if specification.get('mode') == 'episode':
            if 'turns' in specification:
                raise ValueError('future turns must remain controller-only')
            episode_turns(server, sid, specification, result, deadline)
        for index, turn in enumerate(specification.get('turns', [])):
            for path, content in turn.get('replace', {}).items():
                target = Path('/workspace') / path
                if not target.resolve().is_relative_to(Path('/workspace')) or target.is_symlink():
                    raise ValueError('invalid trusted mutation path')
                target.write_text(content)
            write(f'prompt-{index}.json', {'text': turn['prompt']})
            write(f'admission-{index}.json', {'time_ns': time.time_ns(), 'session_id': sid})
            prior_idle = server.request('GET', f'/api/session/{sid}')['data'].get('time', {}).get('idle')
            server.request('POST', f'/api/session/{sid}/prompt', {'text': turn['prompt']})
            while time.monotonic() < deadline:
                session = server.request('GET', f'/api/session/{sid}')['data']
                if existing.reported_tokens(session['tokens']) > specification['token_budget']:
                    raise RuntimeError('observed token threshold exceeded (may overshoot)')
                if (session.get('time', {}).get('idle') and session['time']['idle'] != prior_idle
                        and session.get('outcome') in ('succeeded', 'failed', 'interrupted')):
                    break
                time.sleep(.25)
            else:
                raise TimeoutError('task deadline')
            entries, pages = messages(server, sid)
            complete = True
            write(f'message-pages-{index}.json', pages)
            previous = result['turns'][-1]['message_count'] if result['turns'] else 0
            added = entries[previous:]
            assert any(item.get('type') == 'assistant' for item in added), 'new turn has no new assistant request'
            text = [part.get('text', '') for item in added if item.get('type') == 'assistant'
                    for part in item.get('content', []) if part.get('type') == 'text']
            result['answers'].append(text[-1] if text else '')
            result['turns'].append({'message_count': len(entries), 'outcome': session.get('outcome')})
            write('partial-result.json', result)
            if session.get('outcome') != 'succeeded':
                raise RuntimeError('model session failed')
        result['agent_interval_seconds'] = time.monotonic() - agent_started
        result['status'] = 'passed'
    except BaseException as error:
        result['error'] = type(error).__name__ + ': ' + str(error)
        if sid:
            try:
                server.request('POST', f'/api/session/{sid}/interrupt', {})
            except Exception:
                pass
    finally:
        if sid:
            try:
                session = server.request('GET', f'/api/session/{sid}')['data']
                entries, pages = messages(server, sid)
                complete = True
                write('message-pages.json', pages)
                write('messages.json', existing.public(entries))
                write('session.json', existing.public(session))
                result.update(summarize(session, entries, complete))
            except Exception as error:
                result['capture_error'] = type(error).__name__
                result['usage_complete'] = False
        write('cgroup-after.json', existing.cgroup())
        cleanup_started = time.monotonic()
        write('server-stop.json', server.stop())
        result['server_cleanup_seconds'] = time.monotonic() - cleanup_started
        result['worker_seconds'] = time.monotonic() - started
        write('manifest.json', existing.public(result))
    return result['status'] == 'passed'


if __name__ == '__main__':
    raise SystemExit(0 if main() else 1)
