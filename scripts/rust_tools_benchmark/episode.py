"""Host-owned chronological capture; no future prompts enter the worker mount."""
import hashlib
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import time

import real_cases


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_new(path, value):
    with Path(path).open('x') as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())


def validate(plan, tasks):
    if plan.get('schema') != 'cami-real-episode/1' or not plan.get('id'):
        raise ValueError('invalid host episode manifest')
    turns = plan.get('turns', [])
    if not turns or len({t['id'] for t in turns}) != len(turns):
        raise ValueError('episode needs unique ordered turn IDs')
    selected = [tasks[t['task_id']] for t in turns]
    first = selected[0]
    identity = ('fixture_inventory', 'symlinks', 'runtime_image', 'source_prefix')
    if any(t.get('kind') != 'repository' or any(t[k] != first[k] for k in identity) for t in selected):
        raise ValueError('episode stages need the same canonical repository and image')
    for turn, stage in zip(turns, selected):
        if set(turn) != {'id', 'task_id', 'prompt'} or not isinstance(turn['prompt'], str) or not turn['prompt']:
            raise ValueError('episode turn must contain only id, task_id and public prompt')
        if stage.get('turns') != [{'prompt': turn['prompt']}]:
            raise ValueError('episode prompt differs from independently admitted public stage')
    if type(plan.get('timeout_seconds')) is not int or plan['timeout_seconds'] <= 0:
        raise ValueError('positive episode timeout required')
    if type(plan.get('observed_token_budget')) is not int or plan['observed_token_budget'] <= 0:
        raise ValueError('positive episode token budget required')
    return first


def copy_source(source, destination, links):
    """Only called after host confirms all own-container writers are paused."""
    before = real_cases.inventory(source, links)
    destination.mkdir(mode=0o700)
    for relative, metadata in before.items():
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if metadata['mode'] == '120000':
            target.symlink_to(metadata['target'])
        else:
            shutil.copy2(Path(source) / relative, target)
    if real_cases.inventory(source, links) != before or real_cases.inventory(destination, links) != before:
        raise ValueError('source changed during paused export')
    return before


def capture(name, workspace, state, destination, turn_id, links, call):
    """Pause/export/unpause only a labelled container created by this harness."""
    destination.mkdir(mode=0o700)
    receipt = {'turn_id': turn_id, 'status': 'failed', 'pause': None, 'unpause': None}
    started = time.monotonic()
    owned = False
    try:
        identity = call(['docker', 'inspect', name, '--format', '{{json .Config.Labels}}'], timeout=10)
        if identity['returncode'] or json.loads(identity['stdout']).get('cami.rust.dev.owned') != 'true':
            raise ValueError('refuse pause of unowned container')
        owned = True
        receipt['pause'] = call(['docker', 'pause', name], timeout=10)
        paused = receipt['pause']['returncode'] == 0
        observed = call(['docker', 'inspect', name, '--format', '{{.State.Paused}}'], timeout=10)
        if not paused or observed['returncode'] or observed['stdout'].strip() != 'true':
            raise RuntimeError('container pause not proven')
        receipt['pause_confirmed'] = True
        receipt['inventory'] = copy_source(workspace, destination / 'source', links)
        exported = Path(state) / 'evidence/episode-current'
        evidence = destination / 'private-state/evidence'
        evidence.mkdir(parents=True)
        if exported.is_symlink() or exported.resolve() != Path(state).resolve() / 'evidence/episode-current':
            raise ValueError('unsafe current-turn evidence directory')
        for filename in ('receipt.json', 'messages.json', 'session.json', 'message-pages.json'):
            path = exported / filename
            if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1 or path.stat().st_size > 64 * 1024**2:
                raise ValueError('invalid current-turn evidence file')
            shutil.copyfile(path, evidence / filename)
        stage = json.loads((evidence / 'receipt.json').read_text())
        if stage['turn_id'] != turn_id or not stage['terminal_fence']:
            raise ValueError('current-turn capture identity mismatch')
        receipt['evidence_sha256'] = {p.name: digest(p) for p in evidence.iterdir()}
        receipt['status'] = 'captured'
    except BaseException as error:
        receipt['error'] = type(error).__name__ + ': ' + str(error)
    finally:
        # Also attempt unpause after an ambiguous pause timeout.
        receipt['unpause_confirmed'] = False
        try:
            if owned:
                receipt['unpause'] = call(['docker', 'unpause', name], timeout=10)
                observed = call(['docker', 'inspect', name, '--format', '{{.State.Paused}}'], timeout=10)
                receipt['unpause_confirmed'] = observed['returncode'] == 0 and observed['stdout'].strip() == 'false'
        except BaseException as error:
            receipt['recovery_error'] = type(error).__name__
        if not receipt['unpause_confirmed']:
            receipt['status'] = 'failed'
        receipt['seconds'] = time.monotonic() - started
        write_new(destination / 'capture.json', receipt)
    if receipt['status'] != 'captured':
        raise RuntimeError('episode snapshot failed; no next turn admitted')
    return receipt


def drive(name, specification, plan, workspace, state, folder, links, call):
    """One long-lived docker exec; stdin contains current turns, never the plan."""
    started = time.monotonic()
    records, sent = [], []
    status, error_type = 'failed', None
    process = None
    folder.mkdir(mode=0o700)
    events = queue.Queue()
    deadline = started + specification['timeout_seconds'] + 100
    def receive(stream):
        try:
            for line in stream:
                events.put(json.loads(line))
        except BaseException as error:
            events.put({'event': 'protocol_error', 'error': type(error).__name__})
        finally:
            events.put({'event': 'eof'})

    def wait(kind, turn_id=None):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('episode controller deadline')
        event = events.get(timeout=remaining)
        if event.get('event') != kind or (turn_id is not None and event.get('turn_id') != turn_id):
            raise ValueError('unexpected episode control event')
        return event

    try:
        with (folder / 'worker-stderr.private').open('wb') as diagnostics:
            process = subprocess.Popen(['docker', 'exec', '-i', name, 'python', '/opt/worker.py'],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=diagnostics, text=True, bufsize=1)
            threading.Thread(target=receive, args=(process.stdout,), daemon=True).start()
            def send(command):
                process.stdin.write(json.dumps(command, allow_nan=False) + '\n')
                process.stdin.flush()
            send(specification)
            wait('episode_ready')
            for index, turn in enumerate(plan['turns']):
                opaque = str(index + 1)
                sent.append(opaque)
                send({'op': 'turn', 'turn_id': opaque, 'prompt': turn['prompt']})
                ready = wait('turn_terminal', opaque)
                write_new(folder / f'terminal-{opaque}.json', ready)
                captured = capture(name, workspace, state, folder / opaque, opaque, links, call)
                records.append({'turn_id': opaque, 'task_id': turn['task_id'], 'capture_seconds': captured['seconds']})
                if not ready.get('operational'):
                    raise RuntimeError('turn operational/usage failure; no future prompt sent')
                send({'op': 'ack', 'turn_id': opaque})
            send({'op': 'finish'})
            process.stdin.close()
            wait('episode_finished')
            code = process.wait(timeout=max(1, deadline - time.monotonic()))
            status = 'finished' if code == 0 else 'worker_failed'
            return {'returncode': code, 'wall_seconds': time.monotonic() - started, 'turns': records}
    except BaseException as error:
        error_type = type(error).__name__
        raise
    finally:
        if process and process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        write_new(folder / 'controller.json', {'status': status, 'error_type': error_type,
                                               'seconds': time.monotonic() - started, 'captured_turns': records,
                                               'sent_turn_ids': sent,
                                               'delivery_limit': 'Sent means attempted current-turn pipe write; IPC errors may leave delivery unknown, never zero-cost.',
                                               'unrun_turn_ids': [str(i + 1) for i in range(len(plan['turns'])) if str(i + 1) not in sent]})


def finalize(folder, plan, tasks, links, secrets, scrub, grade):
    """Called only after removal: each captured candidate is independently graded."""
    folder.mkdir(mode=0o700, exist_ok=True)
    controller_path = folder / 'controller.json'
    sent = set(json.loads(controller_path.read_text())['sent_turn_ids']) if controller_path.exists() else set()
    outcomes = []
    for index, turn in enumerate(plan['turns'], 1):
        stage = folder / str(index)
        temporary = stage / 'private-state'
        outcome = {'turn_id': str(index), 'task_id': turn['task_id'], 'status': 'unrun', 'quality': False}
        try:
            if str(index) in sent:
                outcome.update(status='submitted_without_snapshot', costs='unknown; preserve final session and any observed lower bound')
            terminal = folder / f'terminal-{index}.json'
            if terminal.exists():
                observed = json.loads(terminal.read_text())
                outcome['known_observed_tokens'] = observed.get('known_observed_tokens')
            if not (stage / 'capture.json').exists():
                outcomes.append(outcome)
                continue
            captured = json.loads((stage / 'capture.json').read_text())
            outcome['status'] = 'capture_failed'
            if captured['status'] == 'captured':
                publication = scrub(temporary, expect_credential=False, initial_private_values=secrets)
                write_new(stage / 'publication.json', publication)
                if publication['status'] != 'passed':
                    raise ValueError('episode stage publication failed closed')
                shutil.copytree(temporary / 'evidence', stage / 'evidence')
                receipt = json.loads((stage / 'evidence/receipt.json').read_text())
                outcome['known_observed_tokens'] = receipt['cumulative_usage']['known_observed_tokens']
                if real_cases.inventory(stage / 'source', links) != captured['inventory']:
                    raise ValueError('sealed episode source changed before grading')
                outcome.update(grade(tasks[turn['task_id']], stage / 'source', receipt['answer'], stage))
                outcome['status'] = 'graded'
                outcome['cumulative_observed_tokens'] = receipt['cumulative_usage']['observed_tokens']
                outcome['observed_token_delta'] = receipt['observed_token_delta']
                outcome['published_evidence_sha256'] = {p.name: digest(p) for p in (stage / 'evidence').iterdir()}
        except BaseException as error:
            outcome.update(status='finalization_failed', quality=False, error_type=type(error).__name__)
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)
        outcomes.append(outcome)
    write_new(folder / 'outcomes.json', outcomes)
    return outcomes
