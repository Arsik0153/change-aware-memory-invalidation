"""Cheap controls for behavior grading and observed usage accounting."""
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fixtures  # noqa: E402
import grade  # noqa: E402
import run  # noqa: E402

spec = importlib.util.spec_from_file_location('rust_tools_worker', HERE / 'worker.py')
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


class ContractTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temporary.name)
        for name, content in fixtures.FILES.items():
            path = self.workspace / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)

    def tearDown(self):
        self.temporary.cleanup()
        for name in list(sys.modules):
            if name == 'dispatch' or name.startswith('dispatch.'):
                del sys.modules[name]
        sys.path[:] = [p for p in sys.path if p != str(self.workspace)]

    def test_base_rejects_bugs_even_when_model_tests_are_removed(self):
        for path in (self.workspace / 'tests').glob('*.py'):
            path.write_text('')
        for identifier in ('bounded-retry', 'header-redaction'):
            with self.subTest(case=identifier), self.assertRaises(AssertionError):
                grade.grade(identifier, self.workspace, ['done'])

    def test_fixed_retry_passes_and_wrong_cap_fails(self):
        path = self.workspace / 'dispatch/retry.py'
        path.write_text(path.read_text().replace('max(cap,', 'min(cap,'))
        grade.grade('bounded-retry', self.workspace, ['done'])

    def test_fixed_redaction_preserves_names_and_inputs(self):
        path = self.workspace / 'dispatch/redact.py'
        path.write_text(path.read_text().replace('name in SENSITIVE', 'name.lower() in SENSITIVE'))
        grade.grade('header-redaction', self.workspace, ['done'])

    def test_navigation_requires_actual_correct_answer(self):
        with self.assertRaises(AssertionError):
            grade.grade('navigate', self.workspace, ['request=1;batch=1'])
        grade.grade('navigate', self.workspace, ['request=3000;batch=1500'])

    def test_dirty_followup_requires_updated_source_and_cross_file_api(self):
        path = self.workspace / 'dispatch/config.py'
        path.write_text(path.read_text().replace('3000', '4200'))
        with self.assertRaises(TypeError):
            grade.grade('dirty-followup', self.workspace, ['default=3000', 'done'])
        for name in list(sys.modules):
            if name == 'dispatch' or name.startswith('dispatch.'):
                del sys.modules[name]
        path = self.workspace / 'dispatch/client.py'
        path.write_text(path.read_text().replace('def request_options(options):', 'def request_options(options, *, timeout_scale=1):').replace('timeout_ms(options),', 'timeout_ms(options) * timeout_scale,'))
        path = self.workspace / 'dispatch/batch.py'
        path.write_text(path.read_text().replace('def batch_options(options):', 'def batch_options(options, *, timeout_scale=1):').replace('request_options(merged)', 'request_options(merged, timeout_scale=timeout_scale)'))
        grade.grade('dirty-followup', self.workspace, ['default=3000', 'done'])

    def test_usage_counts_cache_once_and_uses_completed_tool_state(self):
        tokens = {'input': 2, 'output': 3, 'reasoning': 5, 'cache': {'read': 11, 'write': 7}}
        message = {'type': 'assistant', 'time': {'completed': 10}, 'tokens': tokens,
                   'content': [{'type': 'tool', 'name': 'read', 'executed': False,
                                'state': {'status': 'completed', 'content': [{'type': 'text', 'text': 'actual source'}]},
                                'time': {'ran': 1, 'completed': 6}}]}
        session = {'outcome': 'succeeded', 'time': {'idle': 11}, 'tokens': copy.deepcopy(tokens)}
        result = worker.summarize(session, [message], True)
        self.assertTrue(result['usage_complete'])
        self.assertEqual(result['observed_tokens'], 28)
        self.assertEqual(result['tools'][0]['status'], 'completed')
        self.assertEqual(result['tools'][0]['output_field'], 'content')
        self.assertGreater(result['tools'][0]['output_json_bytes'], 0)
        self.assertIsNone(result['tool_attributable_provider_tokens'])
        session['tokens']['input'] += 1
        self.assertFalse(worker.summarize(session, [message], True)['usage_complete'])
        self.assertIsNone(worker.summarize(session, [message], True)['observed_tokens'])

    def test_missing_normalized_zero_usage_is_not_complete(self):
        tokens = {'input': 2, 'output': 3, 'reasoning': 0, 'cache': {'read': 0, 'write': 0}}
        message = {'type': 'assistant', 'time': {'completed': 10}, 'tokens': copy.deepcopy(tokens)}
        del message['tokens']['reasoning']
        session = {'outcome': 'succeeded', 'time': {'idle': 11}, 'tokens': tokens}
        self.assertFalse(worker.summarize(session, [message], True)['usage_complete'])

    def test_completed_shell_with_nonzero_exit_remains_failed_command(self):
        tokens = {'input': 2, 'output': 3, 'reasoning': 0, 'cache': {'read': 0, 'write': 0}}
        message = {'type': 'assistant', 'time': {'completed': 10}, 'tokens': tokens,
                   'content': [{'type': 'tool', 'name': 'shell', 'state': {'status': 'completed', 'metadata': {'exit': 1}, 'content': []}}]}
        session = {'outcome': 'succeeded', 'time': {'idle': 11}, 'tokens': tokens}
        result = worker.summarize(session, [message], True)
        self.assertTrue(result['usage_complete'])
        self.assertFalse(result['tools'][0]['success'])
        self.assertEqual(result['failed_commands'], 1)
        self.assertEqual(result['failed_tool_calls'], 0)

    def test_native_task_environment_restores_normal_python_imports(self):
        original = {'PYTHONSAFEPATH': '1', 'PYTHONPATH': '/opt/harness', 'OTHER': 'unchanged'}
        actual = worker.task_environment(original)
        self.assertNotIn('PYTHONSAFEPATH', actual)
        self.assertEqual(actual, {'PYTHONPATH': '/opt/harness', 'OTHER': 'unchanged'})
        self.assertIn('PYTHONSAFEPATH', original)

    def test_installed_plugin_fence_waits_for_active_registration(self):
        names = ['opencode.tool.shell', 'opencode.tool.patch', 'opencode.tool.skill',
                 'cami.task_proxy_environment', 'opencode.tool.read', 'opencode.tool.grep', 'opencode.tool.glob']
        active = [{'id': name, 'state': {'status': 'active'}} for name in names]
        replies = iter([{'data': []}, {'data': active}])
        server = SimpleNamespace(request=lambda *args, **kwargs: next(replies))
        with patch.object(worker.time, 'sleep'):
            self.assertEqual(worker.wait_plugins(server, 'native', 'replacement')['polls'], 2)

    def test_installed_plugin_fence_rejects_failed_and_excluded_plugins(self):
        failed = SimpleNamespace(request=lambda *args, **kwargs: {'data': [
            {'id': 'cami.task_proxy_environment', 'state': {'status': 'failed'}}]})
        with self.assertRaisesRegex(ValueError, 'failed activation'):
            worker.wait_plugins(failed, 'native', 'replacement')
        excluded = SimpleNamespace(request=lambda *args, **kwargs: {'data': [
            {'id': 'opencode.tool.read', 'state': {'status': 'active'}}]})
        with self.assertRaisesRegex(ValueError, 'excluded native'):
            worker.wait_plugins(excluded, 'rust', 'replacement')

    def test_native_baseline_keeps_production_tools_and_batching(self):
        native, rust = run.configuration('native'), run.configuration('rust')
        self.assertNotIn('mcp', native)
        rust.pop('mcp')
        self.assertEqual(native, rust)
        self.assertIn('Batch independent', native['agents']['research']['system'])
        self.assertNotIn('-opencode.tool.shell', native['plugins'])
        self.assertNotIn('-opencode.tool.read', native['plugins'])

    def test_replacement_profile_changes_inventory_and_keeps_native_fallback(self):
        native = run.configuration('native', 'replacement')
        replacement = run.configuration('rust', 'replacement')
        self.assertEqual(native, run.configuration('native'))
        added = set(replacement['plugins']) - set(native['plugins'])
        self.assertEqual(added, {'-opencode.tool.read', '-opencode.tool.grep', '-opencode.tool.glob'})
        self.assertNotIn('-opencode.tool.shell', replacement['plugins'])
        self.assertNotIn('-opencode.tool.patch', replacement['plugins'])

    def test_context_profile_is_explicit_and_native_configuration_stays_identical(self):
        native = run.configuration('native', 'replacement', 64)
        self.assertEqual(native, run.configuration('native', 'replacement', 64, 'context'))
        compatibility = run.configuration('rust', 'replacement', 64)
        context = run.configuration('rust', 'replacement', 64, 'context')
        command = context['mcp']['servers']['code_tools']['command']
        self.assertEqual(command[-2:], ['--profile', 'context'])
        self.assertNotIn('--profile', compatibility['mcp']['servers']['code_tools']['command'])
        context['mcp']['servers']['code_tools']['command'] = compatibility['mcp']['servers']['code_tools']['command']
        self.assertEqual(context, compatibility)

    def test_deferred_image_cannot_enter_paid_execution(self):
        protocol = {'candidate_profile': 'replacement', 'image': 'control',
                    'inventory_readiness_by_image': {'click': {'path': 'proof'}}}
        run.require_inventory(protocol, {'runtime_image': 'click'})
        with self.assertRaisesRegex(RuntimeError, 'deferred'):
            run.require_inventory(protocol, {'runtime_image': 'requests'})
        with self.assertRaisesRegex(RuntimeError, 'deferred'):
            run.require_inventory(protocol, {})

    def test_primary_clock_contract_serializes_both_scopes_and_keeps_full(self):
        full = json.loads(json.dumps(run.time_contract()))
        client = json.loads(json.dumps(run.time_contract('client-observed')))
        self.assertEqual(full['scope'], 'full-workflow')
        self.assertEqual(full['field'], 'timing.seconds')
        self.assertEqual(client['scope'], 'client-observed')
        self.assertEqual(client['field'], 'phases.agent_interval_seconds')
        self.assertEqual(full['mandatory_full_workflow'], client['mandatory_full_workflow'])
        self.assertEqual(client['mandatory_full_workflow']['field'], 'timing.seconds')
        self.assertIn('HTTP polling', client['description'])

    def test_real_matrix_cannot_silently_drop_retained_controls(self):
        args = SimpleNamespace(out=self.workspace / 'protocol', image='sha256:fixture', repetitions=1,
                               real_manifest=self.workspace / 'manifest.json', real_preparation=self.workspace,
                               runtime_images=self.workspace / 'images.json', tasks=['real-case-0'])
        cases = [{'id': f'real-case-{i}'} for i in range(4)]
        with patch.object(run, 'call', return_value={'returncode': 0, 'stdout': args.image}), patch.object(run.real_cases, 'load_tasks', return_value=cases):
            with self.assertRaisesRegex(ValueError, 'all four controls'):
                run.freeze(args)


if __name__ == '__main__':
    unittest.main()
