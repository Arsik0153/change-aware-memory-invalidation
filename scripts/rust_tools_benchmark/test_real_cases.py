"""Real repository export controls without model or upstream functional oracles."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import real_cases


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)

    def tearDown(self):
        self.temporary.cleanup()

    def commit(self):
        subprocess.run(['git', '-C', str(self.repo), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(self.repo), '-c', 'user.name=Export', '-c', 'user.email=export@example.invalid', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'Fixture'], check=True)
        return subprocess.check_output(['git', '-C', str(self.repo), 'rev-parse', 'HEAD'], text=True).strip()

    def test_all_tracked_files_modes_and_confined_directory_links_survive(self):
        (self.repo / '.gitattributes').write_text('tests/** export-ignore\n')
        (self.repo / 'run.sh').write_text('#!/bin/sh\nexit 0\n')
        (self.repo / 'run.sh').chmod(0o755)
        (self.repo / 'tests/certs/expired/ca').mkdir(parents=True)
        (self.repo / 'tests/certs/expired/ca/test.pem').write_bytes(b'public fixture\x00bytes')
        (self.repo / 'tests/certs/valid').mkdir()
        (self.repo / 'tests/certs/valid/ca').symlink_to('../expired/ca')
        (self.repo / 'tests/certs/mtls/client').mkdir(parents=True)
        (self.repo / 'tests/certs/mtls/client/ca').symlink_to('../../expired/ca/')
        observed = real_cases.export_repository(self.repo, self.commit(), self.root / 'export')
        self.assertIn('tests/certs/expired/ca/test.pem', observed['inventory'])
        self.assertEqual(observed['inventory']['run.sh']['mode'], '100755')
        self.assertEqual(observed['symlinks']['tests/certs/valid/ca'], '../expired/ca')
        self.assertEqual((self.root / 'export/tests/certs/valid/ca/test.pem').read_bytes(), b'public fixture\x00bytes')
        self.assertFalse((self.root / 'export/.git').exists())
        json.dumps(observed)

    def test_absolute_escape_and_escape_through_chain_are_rejected(self):
        for target in ('/etc/passwd', '../../outside'):
            with self.subTest(target=target), self.assertRaises(ValueError):
                real_cases.link_destination('link', target)
        (self.repo / 'outside').symlink_to('/etc')
        (self.repo / 'chain').symlink_to('outside/passwd')
        with self.assertRaises(ValueError):
            real_cases.inventory(self.repo)

    def test_candidate_changed_link_and_special_file_are_rejected(self):
        (self.repo / 'target').write_text('one')
        (self.repo / 'link').symlink_to('target')
        real_cases.inventory(self.repo, {'link': 'target'})
        (self.repo / 'link').unlink()
        (self.repo / 'link').symlink_to('other')
        with self.assertRaises(ValueError):
            real_cases.inventory(self.repo, {'link': 'target'})
        (self.repo / 'link').unlink()
        os.mkfifo(self.repo / 'pipe')
        with self.assertRaises(ValueError):
            real_cases.inventory(self.repo, {})

    def test_hardlinked_candidate_source_is_rejected(self):
        (self.repo / 'one').write_text('data')
        os.link(self.repo / 'one', self.repo / 'two')
        with self.assertRaises(ValueError):
            real_cases.inventory(self.repo)

    def make_submission(self):
        (self.repo / 'src/example').mkdir(parents=True)
        (self.repo / 'src/example/__init__.py').write_text('value = 1\n')
        (self.repo / 'tests').mkdir()
        (self.repo / 'tests/test_example.py').write_text('CANONICAL_TEST\n')
        (self.repo / 'pyproject.toml').write_text('CANONICAL_CONFIG\n')
        candidate = self.root / 'candidate'
        __import__('shutil').copytree(self.repo, candidate)
        task = {'id': 'case', 'fixture': str(self.repo), 'fixture_inventory': real_cases.inventory(self.repo, {}),
                'source_prefix': 'src/example', 'symlinks': {}, 'require_source_unchanged': True}
        return task, candidate

    def test_nav_guard_allows_generated_cache_but_rejects_source_or_mode_edits(self):
        task, candidate = self.make_submission()
        (candidate / '.pytest_cache').mkdir()
        (candidate / '.pytest_cache/result').write_text('generated')
        self.assertTrue(real_cases.submission_inventory(task, candidate)['source_policy_pass'])
        (candidate / 'src/example/new.py').write_text('new source')
        self.assertFalse(real_cases.submission_inventory(task, candidate)['source_policy_pass'])
        (candidate / 'src/example/new.py').unlink()
        (candidate / 'src/example/__init__.py').chmod(0o755)
        self.assertFalse(real_cases.submission_inventory(task, candidate)['source_policy_pass'])

    def test_external_grade_restores_canonical_tests_and_config(self):
        task, candidate = self.make_submission()
        task['require_source_unchanged'] = False
        (candidate / 'src/example/__init__.py').write_text('value = 2\n')
        (candidate / 'tests/test_example.py').write_text('CANDIDATE_TEST\n')
        (candidate / 'pyproject.toml').write_text('CANDIDATE_CONFIG\n')
        grader = self.root / 'grade.py'
        grader.write_text('trusted grader placeholder')
        counts = dict(collected=1, executed=1, passed=1, failed=0, skipped=0, xfailed=0, xpassed=0, error=0)
        task.update(grader=str(grader), asset_hashes={str(grader): real_cases.sha_bytes(grader.read_bytes())},
                    expected_regression_counts=counts, expected_regression_nodeids=['test_protected'],
                    expected_acceptance_checks=1, runtime_image='sha256:unused')
        output = self.root / 'grade-out'
        output.mkdir()

        def fake_process(argv, **kwargs):
            mount = next(s for s in argv if isinstance(s, str) and 'dst=/workspace,' in s)
            stage = Path(mount.split('src=', 1)[1].split(',dst=', 1)[0])
            self.assertEqual((stage / 'src/example/__init__.py').read_text(), 'value = 2\n')
            self.assertEqual((stage / 'tests/test_example.py').read_text(), 'CANONICAL_TEST\n')
            self.assertEqual((stage / 'pyproject.toml').read_text(), 'CANONICAL_CONFIG\n')
            references = next(s for s in argv if isinstance(s, str) and 'dst=/references,' in s)
            self.assertEqual(list(Path(references.split('src=', 1)[1].split(',dst=', 1)[0]).iterdir()), [])
            return {'returncode': 0, 'stdout': json.dumps({'quality': True, 'acceptance_checks_executed': 1,
                    'regression': {'counts': counts, 'nodeids': ['test_protected']}})}

        result = real_cases.grade(task, candidate, ['done'], output, fake_process)
        self.assertTrue(result['quality'])
        self.assertEqual(result['candidate_test_changes'], ['tests/test_example.py'])
        self.assertEqual(result['outside_source_changes'], ['pyproject.toml'])

    def test_runtime_image_must_match_case_admission_before_loading_assets(self):
        manifest = self.root / 'manifest.json'
        manifest.write_text(json.dumps({'schema': 'cami-real-code-development/1', 'status': 'admitted',
            'repositories': {'example': {'runtime_image': 'sha256:admitted'}},
            'tasks': [{'id': 'case', 'repository': 'example', 'runtime_image': 'sha256:admitted'}]}))
        images = self.root / 'images.json'
        images.write_text(json.dumps({'repositories': [{'repository': 'example', 'image': 'sha256:different'}]}))
        with self.assertRaisesRegex(ValueError, 'runtime image'):
            real_cases.load_tasks(manifest, self.root, images)


if __name__ == '__main__':
    unittest.main()
