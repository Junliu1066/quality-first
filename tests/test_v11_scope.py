"""Exercise production scope selection only against disposable, synthetic inputs."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
with patch.object(sys, 'path', [str(SKILL / 'pr'), str(SKILL / 'scripts'), *sys.path]):
    from inspection_scope import capture, fresh


class InspectionScopeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / 'project'
        self.root.mkdir()

    def test_project_has_no_invented_baseline_and_prunes_before_open(self):
        (self.root / 'old.py').write_bytes(b'pass')
        (self.root / 'dist').mkdir()
        (self.root / 'dist/copy.py').write_bytes(b'pass')
        (self.root / '.uma').mkdir()
        os.mkfifo(self.root / '.uma/never-open')
        (self.root / '.env.local').write_bytes(b'fixture')
        data = capture(self.root, 'checkup')
        self.assertEqual(data['kind'], 'project')
        self.assertIsNone(data['before'])
        self.assertEqual(data['after'], {'old.py': b'pass'})
        self.assertEqual(data['changed'], set())
        self.assertEqual(data['excluded'], {'private': 2, 'artifact': 1})
        self.assertCountEqual(data['gaps'], ['PRIVATE_EXCLUDED', 'ARTIFACT_EXCLUDED'])
        self.assertNotIn('.env.local', repr(data))
        self.assertTrue(fresh(data, self.root, 'checkup'))
        (self.root / 'old.py').chmod(0o755)
        self.assertFalse(fresh(data, self.root, 'checkup'))

    def test_export_includes_mode_and_deletion_and_rejects_overlap(self):
        old = self.home / 'old'
        old.mkdir()
        (old / 'gone.py').touch()
        for root in (old, self.root):
            (root / 'runner').write_bytes(b'pass')
        (self.root / 'runner').chmod(0o755)
        data = capture(self.root, 'daily', before=old)
        self.assertEqual(data['kind'], 'export')
        self.assertEqual(data['changed'], {'gone.py', 'runner'})
        with self.assertRaises(ValueError):
            capture(self.root, 'daily', before=self.home)
        (old / 'gone.py').unlink()
        (old / 'runner').chmod(0o755)
        self.assertFalse(fresh(data, self.root, 'daily', before=old))
        self.assertEqual(capture(self.root, 'daily', before=old)['changed'], set())

    def test_refuses_links_special_files_and_aliases(self):
        link = self.home / 'alias'
        link.symlink_to(self.root)
        with self.assertRaises(ValueError):
            capture(link, 'checkup')
        outside = self.home / 'outside'
        outside.touch()
        for setup in (lambda p: p.symlink_to(outside), lambda p: p.hardlink_to(outside),
                      os.mkfifo, lambda p: p.with_name('bad.').touch()):
            with self.subTest(setup=setup):
                item = self.root / 'item'
                setup(item)
                with self.assertRaises(ValueError):
                    capture(self.root, 'checkup')
                for path in self.root.iterdir():
                    path.unlink()

    def test_invalid_scope_never_falls_back_to_project(self):
        for mode, options in [('daily', {}), ('checkup', dict(before=self.home)),
                              ('daily', dict(worktree=1)), ('daily', dict(before=self.home, worktree=True)),
                              ('daily', dict(worktree=True, head='HEAD')), ('other', {}),
                              ('daily', dict(base='HEAD', result='HEAD'))]:
            with self.subTest(mode=mode, options=options), self.assertRaisesRegex(ValueError, '^INVALID_SCOPE$'):
                capture(self.root, mode, **options)

    def test_rejects_private_root_and_detects_equal_byte_root_substitution(self):
        for name in ('.uma', 'secrets', '.env'):
            private = self.home / name
            private.mkdir()
            with self.assertRaisesRegex(ValueError, '^PRIVATE_TREE$'):
                capture(private, 'checkup')
        other = self.home / 'other'
        other.mkdir()
        self.assertFalse(fresh(capture(self.root, 'checkup'), other, 'checkup'))

    def test_physical_overlap_and_nested_repositories_are_not_export_inputs(self):
        alias = self.home / 'PROJECT'
        if alias.exists():
            with self.assertRaises(ValueError):
                capture(self.root, 'daily', before=alias)
        (self.root / 'nested').mkdir()
        (self.root / 'nested/.git').mkdir()
        with self.assertRaisesRegex(ValueError, '^UNSUPPORTED_REPOSITORY$'):
            capture(self.root, 'checkup')

    def git(self, *args):
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(self.home), 'GIT_CONFIG_NOSYSTEM': '1',
               'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_ALLOW_PROTOCOL': ''}
        return subprocess.check_output([
            '/usr/bin/git', '-c', 'core.hooksPath=' + os.devnull, '-c', 'user.name=Fixture',
            '-c', 'user.email=', '-c', 'maintenance.autoDetach=false', '-c', 'gc.autoDetach=false',
            *args], cwd=self.root, env=env, stderr=subprocess.PIPE).decode().strip()

    def commit(self, name, data):
        (self.root / name).write_bytes(data)
        self.git('add', '--', name)
        self.git('commit', '-m', 'fixture')
        return self.git('rev-parse', 'HEAD')

    def state(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.root.rglob('*') if p.is_file()}

    def test_unborn_and_clean_git_checkup_keep_project_files(self):
        self.git('init', '--template=')
        self.assertEqual(capture(self.root, 'checkup')['after'], {})
        (self.root / 'new.py').touch()
        self.assertEqual(capture(self.root, 'checkup')['after'], {'new.py': b''})
        with self.assertRaises(ValueError):
            capture(self.root, 'daily', worktree=True)
        self.commit('new.py', b'pass')
        self.assertEqual(capture(self.root, 'checkup')['after'], {'new.py': b'pass'})
        self.assertEqual(capture(self.root, 'daily', worktree=True)['changed'], set())

    def test_worktree_current_bytes_ignore_rules_and_index_drift(self):
        self.git('init', '--template=')
        self.commit('tracked.py', b'old')
        (self.root / '.gitignore').write_bytes(b'*.py\n')
        (self.root / 'ignored.py').touch()
        (self.root / 'new.ts').touch()
        (self.root / '.env').touch()
        (self.root / 'tracked.py').write_bytes(b'new')
        state = self.state()
        data = capture(self.root, 'daily', worktree=True)
        self.assertEqual(data['kind'], 'worktree')
        self.assertEqual(data['before'], {'tracked.py': b'old'})
        self.assertEqual(data['after'], {'tracked.py': b'new', 'new.ts': b'', '.gitignore': b'*.py\n'})
        self.assertEqual(data['after'], capture(self.root, 'checkup')['after'])
        self.assertEqual(data['changed'], {'tracked.py', 'new.ts', '.gitignore'})
        self.assertEqual(data['excluded'], {'private': 1})
        self.assertEqual(self.state(), state)
        self.git('add', 'tracked.py')
        self.assertFalse(fresh(data, self.root, 'daily', worktree=True))
        self.assertIn('INDEX_DIFFERS', capture(self.root, 'daily', worktree=True)['gaps'])

    def test_private_commit_is_excluded_locally_but_never_sent_to_preview(self):
        self.git('init', '--template=')
        base = self.commit('main.py', b'pass')
        self.commit('.env', b'fixture')
        self.assertEqual(capture(self.root, 'checkup')['after'], {'main.py': b'pass'})
        with self.assertRaisesRegex(ValueError, '^PRIVATE_TREE$'):
            capture(self.root, 'daily', base=base)

    def test_exclusions_are_pruned_roots_not_repeated_for_each_file_and_parent(self):
        self.git('init', '--template=')
        (self.root / 'build').mkdir()
        base = self.commit('build/a.js', b'first')
        self.commit('build/b.js', b'second')
        for data in (capture(self.root, 'checkup'), capture(self.root, 'daily', worktree=True),
                     capture(self.root, 'daily', base=base)):
            self.assertEqual(data['excluded'], {'artifact': 1})
            self.assertEqual(data['changed'], set())
            self.assertEqual(data['after'], {})

    def test_artifact_parent_does_not_allow_committed_private_payload_into_merge(self):
        self.git('init', '--template=')
        base = self.commit('main.py', b'initial')
        (self.root / 'dist').mkdir()
        self.commit('dist/.env', b'fixture')
        with self.assertRaisesRegex(ValueError, '^PRIVATE_TREE$'):
            capture(self.root, 'daily', base=base)

    def test_index_symlink_and_filter_never_treated_as_plain_export(self):
        self.git('init', '--template=')
        self.commit('main.py', b'pass')
        (self.root / 'link').symlink_to(self.home)
        with self.assertRaises(ValueError):
            capture(self.root, 'checkup')
        (self.root / 'link').unlink()
        self.git('config', 'filter.fixture.clean', 'false')
        with self.assertRaisesRegex(ValueError, '^UNSUPPORTED_REPOSITORY$'):
            capture(self.root, 'checkup')

    def diverge(self, conflict=False):
        self.git('init', '--template=')
        ancestor = self.commit('main.py', b'initial')
        base = self.commit('main.py' if conflict else 'base.py', b'target')
        self.git('checkout', '--detach', ancestor)
        head = self.commit('main.py' if conflict else 'topic.py', b'topic')
        return ancestor, base, head

    def result(self, base, head):
        self.git('add', '-A')
        tree = self.git('write-tree')
        return self.git('commit-tree', tree, '-p', base, '-p', head, '-m', 'fixture')

    def test_ordered_parents_and_result_delta_are_not_preview(self):
        ancestor, base, head = self.diverge()
        (self.root / 'base.py').write_bytes(b'target')
        (self.root / 'extra.py').write_bytes(b'added during merge')
        result = self.result(base, head)
        state = self.state()
        preview = capture(self.root, 'daily', base=base)
        self.assertEqual(preview['kind'], 'preview')
        self.assertEqual(preview['identities']['ancestor'], ancestor)
        self.assertEqual(preview['targetChanges'], {'base.py'})
        self.assertEqual(preview['topicChanges'], {'topic.py'})
        self.assertEqual(preview['changed'], {'topic.py'})
        self.assertNotIn('base.py', preview['topicFiles'])
        actual = capture(self.root, 'daily', base=base, head=head, result=result)
        self.assertEqual(actual['kind'], 'result')
        self.assertEqual(actual['identities']['previewTree'], preview['identities']['tree'])
        self.assertEqual(actual['identities']['tree'], self.git('rev-parse', result + '^{tree}'))
        self.assertEqual(actual['identities']['result'], result)
        self.assertEqual(actual['changed'], {'extra.py', 'topic.py'})
        self.assertEqual(actual['topicDelta'], {'extra.py', 'base.py'})
        self.assertEqual(actual['resultOnly'], {'extra.py'})
        for a, b, r in [(head, base, result), (base, head, head)]:
            with self.assertRaisesRegex(ValueError, '^RESULT_PARENT_MISMATCH$'):
                capture(self.root, 'daily', base=a, head=b, result=r)
        with self.assertRaisesRegex(ValueError, '^INVALID_REF$'):
            capture(self.root, 'daily', base='--all')
        self.assertEqual(self.state(), state)

    def test_conflict_is_history_not_a_missing_actual_tree(self):
        _, base, head = self.diverge(conflict=True)
        preview = capture(self.root, 'daily', base=base)
        self.assertIsNone(preview['after'])
        self.assertEqual(preview['conflicts'], ['main.py'])
        (self.root / 'main.py').write_bytes(b'resolved')
        actual = capture(self.root, 'daily', base=base, head=head, result=self.result(base, head))
        self.assertIsNone(actual['identities']['previewTree'])
        self.assertIsNone(actual['resultOnly'])
        self.assertEqual(actual['after'], {'main.py': b'resolved'})
        self.assertEqual(actual['conflicts'], ['main.py'])
