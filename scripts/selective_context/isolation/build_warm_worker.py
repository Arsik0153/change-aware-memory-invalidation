"""Generate a three-turn worker without modifying the frozen cold-study worker."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HELPERS = r'''
def warm_turns(server, session, args, manifest, request):
    turns = json.loads(request['prompt'])['turns']
    assert len(turns) == 3 and all(isinstance(t, str) and t for t in turns)
    prior_idle, seen_assistants = None, set()
    started = time.monotonic()
    profiles = Path(os.environ['CAMI_CONTEXT_PROFILES'])
    profiles.mkdir(parents=True, exist_ok=True)
    receipts = []
    for index, prompt in enumerate(turns, 1):
        turn_out = OUT / 'turns' / str(index)
        turn_out.mkdir(parents=True)
        turn_start = time.monotonic()
        before = server.request('GET', '/api/session/' + session['id'])['data']
        prior_idle = before.get('time', {}).get('idle')
        profile = {'schema':'cami-native-context/1','sessionID':session['id'],
                   'activation':__import__('uuid').uuid4().hex,'workspace':'/workspace',
                   'state':'/state/cami-context','task':prompt,'budget':1800,
                   'mode':os.environ['CAMI_NATIVE_MODE'],'model':'openai/gpt-6.1-sol#high',
                   'auditFile':'/state/evidence/context-projection.jsonl'}
        write(profiles / (session['id'] + '.json'), profile)
        write(turn_out / 'prompt.json', {'text':prompt})
        manifest['model_session_launches'] += 1
        write(turn_out / 'admission.json', {'session_id':session['id'],'turn':index})
        observed, entries = before, []
        status = 'failed'
        try:
            response = server.request('POST', f"/api/session/{session['id']}/prompt", {'text':prompt})
            write(turn_out / 'prompt-admitted.json', public(response))
            deadline = time.monotonic() + 900
            while time.monotonic() < deadline:
                observed = server.request('GET', '/api/session/' + session['id'])['data']
                if reported_tokens(observed['tokens']) - reported_tokens(before['tokens']) > 2000000:
                    raise RuntimeError('warm per-turn observed token threshold exceeded')
                idle = observed.get('time', {}).get('idle')
                if observed.get('outcome') in ['succeeded','failed','interrupted'] and idle and idle != prior_idle:
                    _, entries = messages_all(server, session['id'], args.message_page_size)
                    completed = {m['id'] for m in entries if m.get('type') == 'assistant' and m.get('time', {}).get('completed')}
                    if completed - seen_assistants:
                        seen_assistants = completed
                        status = observed['outcome']
                        break
                time.sleep(.25)
            else:
                raise TimeoutError('warm turn deadline reached')
        except BaseException:
            try:
                server.request('POST', f"/api/session/{session['id']}/interrupt", {})
            except Exception:
                pass
            raise
        finally:
            source = WORKSPACE / 'src/querykit.py'
            if source.is_file() and not source.is_symlink():
                (turn_out / 'querykit.source.txt').write_bytes(source.read_bytes())
            receipt = {'turn':index,'status':status,'seconds':time.monotonic()-turn_start,
                       'cumulative_seconds':time.monotonic()-started,
                       'before_tokens':before.get('tokens'),'after_tokens':observed.get('tokens'),
                       'assistant_count':sum(m.get('type')=='assistant' for m in entries),
                       'new_idle_fence':observed.get('time',{}).get('idle') != prior_idle,
                       'source_sha256':sha(source) if (turn_out / 'querykit.source.txt').exists() else None}
            write(turn_out / 'receipt.json', public(receipt))
            receipts.append(receipt)
    write(OUT / 'warm-sequence.json', {'turns':receipts,'all_turns_succeeded':all(r['status']=='succeeded' for r in receipts)})

'''


def main():
    source = (ROOT / 'runs/selective-isolated/runtime/native_worker.py').read_text()
    start = source.index('        if args.run_model:\n            request = json.load(')
    end = source.index('        pages, entries = messages_all(', start)
    replacement = '''        if args.run_model:
            request = json.load(__import__('sys').stdin)
            warm_turns(server, session, args, manifest, request)
'''
    source = source[:start] + replacement + source[end:]
    source = source.replace('\ndef main():\n', '\n' + HELPERS + '\ndef main():\n')
    target = ROOT / 'runs/selective-isolated/runtime/warm_worker.py'
    target.write_text(source)
    compile(source, str(target), 'exec')


if __name__ == '__main__':
    main()
