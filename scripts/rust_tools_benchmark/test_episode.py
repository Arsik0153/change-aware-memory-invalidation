"""Episode boundaries, writer barrier and source identity without inference."""
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
import time
from unittest.mock import patch

import episode
import real_cases
from test_contract import worker


class EpisodeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / 'work'
        self.source.mkdir()
        (self.source / 'file.py').write_text('value = 1\n')
        self.state = self.root / 'state'
        evidence = self.state / 'evidence/episode-current'
        evidence.mkdir(parents=True)
        for name in ('receipt.json', 'messages.json', 'session.json', 'message-pages.json'):
            (evidence / name).write_text(json.dumps({'turn_id': '1', 'terminal_fence': {'user_id': 'u1'}}))
        self.calls = []
        self.paused = False

    def tearDown(self):
        self.temp.cleanup()

    def call(self, argv, **kwargs):
        self.calls.append(argv)
        if argv[1] == 'pause':
            self.paused = True
        if argv[1] == 'unpause':
            self.paused = False
            (self.source / 'file.py').write_text('value = 2\n')
        output = json.dumps({'cami.rust.dev.owned': 'true'}) if argv[-1] == '{{json .Config.Labels}}' else str(self.paused).lower()
        return {'returncode': 0, 'stdout': output, 'wall_seconds': .001}

    def test_only_host_manifest_contains_future_prompts(self):
        row = {'kind': 'repository', 'fixture_inventory': {}, 'symlinks': {}, 'runtime_image': 'sha256:x', 'source_prefix': 'src/pkg'}
        plan = {'schema': 'cami-real-episode/1', 'id': 'e', 'timeout_seconds': 30, 'observed_token_budget': 100,
                'turns': [{'id': 'a', 'task_id': 'a', 'prompt': 'FIRST'}, {'id': 'b', 'task_id': 'b', 'prompt': 'FUTURE_CANARY'}]}
        a = {**row, 'turns': [{'prompt': 'FIRST'}]}
        b = {**row, 'turns': [{'prompt': 'FUTURE_CANARY'}]}
        self.assertEqual(episode.validate(plan, {'a': a, 'b': b}), a)
        other = {**b, 'runtime_image': 'sha256:y'}
        with self.assertRaises(ValueError):
            episode.validate(plan, {'a': a, 'b': other})
        with self.assertRaises(ValueError):
            episode.validate(plan, {'a': a, 'b': a})
        plan['turns'][1]['grader'] = '/private/future.py'
        with self.assertRaises(ValueError):
            episode.validate(plan, {'a': a, 'b': b})

    def test_new_user_completed_stop_and_new_idle_required(self):
        entries = [{'id': 'u', 'type': 'user', 'text': 'CURRENT'},
                   {'id': 'a', 'type': 'assistant', 'time': {'completed': 10}, 'finish': 'stop', 'content': []},
                   {'id': 'i', 'type': 'idle', 'outcome': 'succeeded'}]
        self.assertEqual(worker.episode_fence(entries, set(), 'CURRENT')['idle_id'], 'i')
        self.assertIsNone(worker.episode_fence(entries, {'u', 'a', 'i'}, 'CURRENT'))
        self.assertIsNone(worker.episode_fence(entries[:-1], set(), 'CURRENT'))
        busy = copy.deepcopy(entries)
        busy[1]['finish'] = 'tool-calls'
        self.assertIsNone(worker.episode_fence(busy, set(), 'CURRENT'))
        busy[1]['finish'] = 'stop'
        busy[1]['content'] = [{'type': 'tool', 'state': {'status': 'running'}}]
        self.assertIsNone(worker.episode_fence(busy, set(), 'CURRENT'))
        self.assertIsNone(worker.episode_fence(entries, set(), 'DIFFERENT'))

    def test_paused_snapshot_survives_resume_without_restoring_live_source(self):
        target = self.root / 'stage'
        result = episode.capture('owned', self.source, self.state, target, '1', {}, self.call)
        self.assertEqual(result['status'], 'captured')
        self.assertEqual((target / 'source/file.py').read_text(), 'value = 1\n')
        self.assertEqual((self.source / 'file.py').read_text(), 'value = 2\n')
        self.assertTrue(result['pause_confirmed'])
        self.assertTrue(result['unpause_confirmed'])
        with self.assertRaises(FileExistsError):
            episode.capture('owned', self.source, self.state, target, '1', {}, self.call)

    def test_unowned_container_is_never_paused_or_unpaused(self):
        def unowned(argv, **kwargs):
            self.calls.append(argv)
            return {'returncode': 0, 'stdout': '{}'}
        with self.assertRaises(RuntimeError):
            episode.capture('foreign', self.source, self.state, self.root / 'stage', '1', {}, unowned)
        self.assertEqual([a[1] for a in self.calls], ['inspect'])

    def test_export_failure_still_unpauses_and_does_not_admit_success(self):
        with patch.object(episode, 'copy_source', side_effect=ValueError('export failed')):
            with self.assertRaises(RuntimeError):
                episode.capture('owned', self.source, self.state, self.root / 'stage', '1', {}, self.call)
        saved = json.loads((self.root / 'stage/capture.json').read_text())
        self.assertEqual(saved['status'], 'failed')
        self.assertTrue(saved['unpause_confirmed'])

    def test_unpause_failure_is_retained_and_fatal(self):
        def fail(argv, **kwargs):
            if argv[1] == 'unpause':
                raise TimeoutError('authored timeout')
            return self.call(argv, **kwargs)
        with self.assertRaises(RuntimeError):
            episode.capture('owned', self.source, self.state, self.root / 'stage', '1', {}, fail)
        saved = json.loads((self.root / 'stage/capture.json').read_text())
        self.assertEqual(saved['recovery_error'], 'TimeoutError')
        self.assertEqual(saved['status'], 'failed')

    def test_safe_links_and_actual_candidate_deletions_are_preserved(self):
        (self.source / 'link').symlink_to('file.py')
        inventory = episode.copy_source(self.source, self.root / 'copy', {'link': 'file.py'})
        self.assertEqual(inventory, real_cases.inventory(self.root / 'copy', {'link': 'file.py'}))
        self.assertTrue((self.root / 'copy/link').is_symlink())
        (self.source / 'link').unlink()
        (self.source / 'file.py').unlink()
        self.assertEqual(episode.copy_source(self.source, self.root / 'deleted', {}), {})
        (self.source / 'evil').symlink_to('/etc/passwd')
        with self.assertRaises(ValueError):
            episode.copy_source(self.source, self.root / 'bad', {})

    def test_special_files_are_rejected_before_copy(self):
        __import__('os').mkfifo(self.source / 'fifo')
        with self.assertRaises(ValueError):
            episode.copy_source(self.source, self.root / 'bad', {})

    def test_captured_stages_grade_independently_and_unrun_stays_unrun(self):
        folder = self.root / 'episode'
        folder.mkdir()
        episode.capture('owned', self.source, self.state, folder / '1', '1', {}, self.call)
        receipt = folder / '1/private-state/evidence/receipt.json'
        receipt.write_text(json.dumps({'answer': 'DONE', 'observed_token_delta': 20,
            'cumulative_usage': {'known_observed_tokens': 20, 'observed_tokens': 20}}))
        calls = []
        def grade(task, source, answer, stage):
            calls.append((task['id'], (source / 'file.py').read_text(), answer))
            return {'quality': True}
        plan = {'turns': [{'task_id': 'a'}, {'task_id': 'b'}]}
        result = episode.finalize(folder, plan, {'a': {'id': 'a'}}, {}, set(),
            lambda *args, **kwargs: {'status': 'passed'}, grade)
        self.assertEqual(calls, [('a', 'value = 1\n', 'DONE')])
        self.assertEqual([r['status'] for r in result], ['graded', 'unrun'])
        self.assertFalse(result[1]['quality'])
        self.assertFalse((folder / '1/private-state').exists())
        self.assertEqual((self.source / 'file.py').read_text(), 'value = 2\n')

    def test_failed_publication_never_dispatches_grader(self):
        folder = self.root / 'episode'
        folder.mkdir()
        episode.capture('owned', self.source, self.state, folder / '1', '1', {}, self.call)
        with patch('builtins.print'):
            result = episode.finalize(folder, {'turns': [{'task_id': 'a'}]}, {}, {}, set(),
                lambda *args, **kwargs: {'status': 'partial'}, lambda *args: self.fail('grader called'))
        self.assertEqual(result[0]['status'], 'finalization_failed')
        self.assertFalse(result[0]['quality'])

    def test_submitted_without_capture_is_not_unrun_or_zero_cost(self):
        folder = self.root / 'episode'
        folder.mkdir()
        (folder / 'controller.json').write_text(json.dumps({'sent_turn_ids': ['1']}))
        (folder / 'terminal-1.json').write_text(json.dumps({'known_observed_tokens': 20}))
        outcomes = episode.finalize(folder, {'turns': [{'task_id': 'a'}, {'task_id': 'b'}]}, {}, {}, set(),
            lambda *args: self.fail('nothing to publish'), lambda *args: self.fail('nothing to grade'))
        self.assertEqual([r['status'] for r in outcomes], ['submitted_without_snapshot', 'unrun'])
        self.assertEqual(outcomes[0]['known_observed_tokens'], 20)
        self.assertFalse(outcomes[0]['quality'])
        self.assertNotIn('known_observed_tokens', outcomes[1])

    def test_usage_deltas_reconcile_unique_assistants_without_cumulative_double_count(self):
        class Server:
            def __init__(self):
                self.entries = []
                self.count = 0
            def request(self, method, path, body=None):
                if method == 'POST':
                    self.count += 1
                    n = self.count
                    usage = {'input': 10, 'output': 5, 'reasoning': 0, 'cache': {'read': 0, 'write': 0}}
                    self.entries.extend([{'id': f'u{n}', 'type': 'user', 'text': body['text']},
                        {'id': f'a{n}', 'type': 'assistant', 'time': {'completed': n}, 'finish': 'stop',
                         'tokens': usage, 'content': [{'type': 'text', 'text': 'DONE'}]},
                        {'id': f'i{n}', 'type': 'idle', 'outcome': 'succeeded'}])
                return {'data': {'outcome': 'succeeded', 'time': {'idle': self.count},
                    'tokens': {'input': self.count * 10, 'output': self.count * 5, 'reasoning': 0,
                               'cache': {'read': 0, 'write': 0}}}}
        server = Server()
        commands = [{'op': 'turn', 'turn_id': str(n), 'prompt': f'PUBLIC{n}'} for n in (1, 2)]
        wire = [commands[0], {'op': 'ack', 'turn_id': '1'}, commands[1], {'op': 'ack', 'turn_id': '2'}, {'op': 'finish'}]
        saved = []
        def capture(path, value):
            if path.name == 'receipt.json':
                saved.append(copy.deepcopy(value))
        with patch.object(worker.sys, 'stdin', io.StringIO(''.join(json.dumps(c) + '\n' for c in wire))), \
             patch.object(worker.sys, 'stdout', io.StringIO()), patch.object(worker, 'OUT', self.root), \
             patch.object(worker, 'messages', side_effect=lambda *args: (copy.deepcopy(server.entries), [])), \
             patch.object(worker.common, 'write', side_effect=capture):
            worker.episode_turns(server, 's', {'token_budget': 100}, {'answers': [], 'turns': []}, time.monotonic() + 10)
        self.assertEqual([r['observed_token_delta'] for r in saved], [15, 15])
        self.assertEqual(saved[-1]['cumulative_usage']['observed_tokens'], 30)
        self.assertEqual(saved[-1]['normalized_token_delta']['input'], 10)
        self.assertEqual(saved[-1]['terminal_fence']['assistant_ids'], ['a2'])


if __name__ == '__main__':
    unittest.main()
