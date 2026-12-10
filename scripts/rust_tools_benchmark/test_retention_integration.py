"""Frozen episode runtime and default isolation without provider inference."""
import argparse
import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import freeze_retention_episode
import real_cases
import run


class RetentionIntegrationTest(unittest.TestCase):
    def test_freeze_binds_both_arms_without_mutating_the_native_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            plugin = root / 'integrations/opencode/working_set_plugin'
            plugin.mkdir(parents=True)
            (plugin / 'plugin.js').write_text('export default {};\n')
            (plugin / 'package.json').write_text('{"type":"module","exports":"./plugin.js"}')
            task_env = root / 'task-env'
            task_env.mkdir()
            (task_env / 'index.js').write_text('export default {};\n')
            (task_env / 'package.json').write_text('{"type":"module","exports":"./index.js"}')
            fixture = root / 'base'
            fixture.mkdir()
            (fixture / 'source.py').write_text('original = True\n')
            tasks = [{'id': str(index), 'kind': 'repository', 'fixture': str(fixture),
                      'fixture_inventory': real_cases.inventory(fixture, {}), 'symlinks': {},
                      'runtime_image': 'sha256:control', 'source_prefix': 'src/pkg',
                      'turns': [{'prompt': f'PUBLIC {index}'}], 'asset_hashes': {}} for index in range(3)]
            assets = root / 'assets'
            assets.mkdir()
            for name in ('manifest.json', 'runtime-images.json', 'trust.json', 'opencode', 'rust'):
                (assets / name).write_text('{}')
            plan = {'schema': 'cami-real-episode/1', 'id': 'diagnostic',
                    'turns': [{'id': str(index), 'task_id': str(index), 'prompt': f'PUBLIC {index}'} for index in range(3)]}
            (assets / 'episode.json').write_text(json.dumps(plan))
            proof = {'passed': True, 'raw_history_unchanged': True, 'exact_original_recall': True,
                     'changed_live_source_not_substituted': True, 'real_model_calls': 0,
                     'image': 'sha256:control', 'rust_sha256': run.sha(assets / 'rust'),
                     'opencode_sha256': run.sha(assets / 'opencode'),
                     'task_env_sha256': {path.name: run.sha(path) for path in task_env.iterdir()},
                     'task_env_trust_sha256': run.sha(assets / 'trust.json'),
                     'plugin_sha256': {path.name: run.sha(path) for path in plugin.iterdir()}}
            (assets / 'proof.json').write_text(json.dumps(proof))
            args = argparse.Namespace(stage_manifest=assets / 'manifest.json', manifest=assets / 'episode.json',
                real_preparation=root, runtime_images=assets / 'runtime-images.json', proof=assets / 'proof.json',
                rust_binary=assets / 'rust', opencode_binary=assets / 'opencode', task_env_plugin=task_env,
                trust_manifest=assets / 'trust.json', out=root / 'sealed', author_commit='author')
            def control(argv):
                stdout = 'manifest.json' if argv[1] == 'ls-tree' else 'commit' if argv[1] == 'rev-parse' else ''
                return {'returncode': 0, 'stdout': stdout}
            before = copy.deepcopy(run.configuration('native', 'replacement', 64, 'context'))
            with patch.object(run, 'ROOT', root), patch.object(run, 'call', control), \
                    patch.object(run, 'source_pins', return_value={}), \
                    patch.object(real_cases, 'load_tasks', return_value=tasks), contextlib.redirect_stdout(io.StringIO()):
                freeze_retention_episode.freeze(args)
                protocol = run.verify(args.out / 'protocol.json')
                sealed_plan = run.load(args.out / 'episode.json')
                self.assertEqual(protocol['configurations']['native'], before)
                self.assertEqual((sealed_plan['timeout_seconds'], sealed_plan['observed_token_budget']), (900, 750000))
                self.assertEqual([attempt['arm'] for attempt in protocol['attempts']], ['native', 'rust'])
                self.assertFalse(protocol['paid_execution_authorized'])
                self.assertNotIn('PUBLIC', json.dumps(protocol['configurations']))
                self.assertNotIn('PUBLIC', json.dumps(protocol['retention_runtime']))
                self.assertEqual(real_cases.inventory(args.out / 'fixture', {}), tasks[0]['fixture_inventory'])
                binary = Path(protocol['rust_binary'])
                binary.chmod(0o644)
                binary.write_text('changed')
                with self.assertRaises(AssertionError):
                    run.verify(args.out / 'protocol.json')

    def test_failed_or_different_binary_projection_proof_cannot_admit_paid_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'proof.json'
            run.save(path, {'passed': True, 'real_model_calls': 0, 'rust_sha256': 'other',
                            'opencode_sha256': 'same', 'raw_history_unchanged': True, 'exact_original_recall': True})
            with self.assertRaises(RuntimeError):
                run.require_inventory({'retention_runtime': {'proof': str(path)},
                                       'rust_sha256': 'expected', 'opencode_sha256': 'same'}, {})


if __name__ == '__main__':
    unittest.main()
