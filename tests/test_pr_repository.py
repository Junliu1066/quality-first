import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
sys.path[:0] = [str(SKILL / 'pr'), str(SKILL / 'scripts')]
BASE = 'refs/remotes/local/base'


class RepositoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'repo: test'
        self.root.mkdir()
        self.env = {'PATH': '/usr/bin:/bin', 'HOME': tmp.name, 'GIT_CONFIG_NOSYSTEM': '1',
                    'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_ALLOW_PROTOCOL': ''}
        self.git('init', '--template=', '-b', 'topic')
        self.initial = self.commit({'file': b'initial\n'})
        self.git('update-ref', BASE, self.initial)

    def git(self, *args, data=None):
        # Commit can spawn a repack. Finish fixture writes before freezing all
        # bytes and mtimes, including pack files, for the read-only assertion.
        return subprocess.check_output([
            '/usr/bin/git', '-c', 'core.hooksPath=' + os.devnull,
            '-c', 'maintenance.autoDetach=false', '-c', 'gc.autoDetach=false',
            '-c', 'user.name=Fixture', '-c', 'user.email=', *args,
        ], cwd=self.root, env=self.env, input=data, stderr=subprocess.PIPE).decode().strip()

    def commit(self, files):
        for name, data in files.items():
            (self.root / name).write_bytes(data)
        self.git('add', '-A')
        self.git('commit', '-m', 'fixture')
        return self.git('rev-parse', 'HEAD')

    def fork(self, files):
        base = self.commit(files)
        self.git('update-ref', BASE, base)
        self.git('checkout', '-b', 'change', self.initial)
        return base

    def state(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.root.rglob('*')
                if not p.is_symlink() and p.is_file()}

    def inspect(self, base=BASE, head='HEAD'):
        import repository
        state = self.state()
        try:
            return repository.inspect_pair(self.root, base, head)
        finally:
            self.assertEqual(self.state(), state)

    def test_conflict(self):
        self.fork({'file': b'base'})
        self.commit({'file': b'head'})
        pair = self.inspect()
        self.assertEqual(pair['conflicts'], ['file'])
        self.assertIsNone(pair['tree'])
        self.assertIsNone(pair['after'])
        self.assertEqual(pair['executables']['merged'], set())
        self.assertEqual(pair['headFiles'], {'file': b'head'})
        self.assertEqual([(f['code'], f['level']) for f in pair['findings']],
                         [('MERGE_CONFLICT', 'block')])

    def test_equal_trees(self):
        self.git('commit', '--allow-empty', '-m', 'extra')
        base = self.fork({'file': b'final'})
        head = self.commit({'file': b'final'})
        pair = self.inspect()
        self.assertEqual((pair['base'], pair['head'], pair['ancestor']), (base, head, self.initial))
        self.assertEqual((pair['ahead'], pair['behind']), (1, 2))
        self.assertIs(pair['sameTree'], True)
        self.assertEqual(pair['tree'], self.git('rev-parse', 'HEAD^{tree}'))
        self.assertEqual(pair['conflicts'], [])

    def test_conflict_without_path(self):
        import merge
        run = merge._run

        def omit_paths(store, command, *args, **kwargs):
            status, data = run(store, command, *args, **kwargs)
            if command == 'merge-tree':
                self.assertEqual(status, 1)
                return status, data.partition(b'\0')[0] + b'\0'
            return status, data

        self.fork({'file': b'left'})
        self.commit({'file': b'right'})
        with patch.object(merge, '_run', omit_paths):
            pair = self.inspect()
        self.assertEqual(pair['conflicts'], [])
        self.assertIsNone(pair['tree'])
        self.assertIsNone(pair['after'])
        self.assertEqual(pair['findings'][0]['level'], 'block')

    def test_disjoint_changes_ignore_index_and_untracked_files(self):
        self.fork({'中文 name': b'\0binary'})
        self.git('mv', 'file', 'new')
        self.commit({'other': b'added'})
        self.git('update-index', '--chmod=+x', 'other')
        (self.root / 'untracked').write_bytes(b'local')
        pair = self.inspect()
        self.assertEqual(pair['ours'], {'file', 'new', 'other'})
        self.assertEqual(pair['theirs'], {'中文 name'})
        self.assertEqual(pair['before'], {'file': b'initial\n', '中文 name': b'\0binary'})
        self.assertEqual(pair['after'], {'new': b'initial\n', 'other': b'added', '中文 name': b'\0binary'})
        self.assertEqual(pair['modeChanges'], set())
        self.assertIs(pair['sameTree'], False)
        self.assertEqual(pair['findings'], [])

    def test_executable_only(self):
        self.git('update-index', '--chmod=+x', 'file')
        self.git('commit', '-m', 'mode')
        pair = self.inspect()
        self.assertEqual(pair['after'], pair['before'])
        self.assertEqual(pair['modeChanges'], {'file'})
        self.assertEqual(pair['executables'], {'base': set(), 'head': {'file'}, 'merged': {'file'}})
        self.assertEqual(pair['ours'], {'file'})

    def test_driver_not_invoked(self):
        self.git('config', 'merge.custom.driver', 'touch invoked')
        with self.assertRaisesRegex(ValueError, '^UNSUPPORTED_REPOSITORY$'):
            self.inspect()

    def test_ref_resolution(self):
        import repository
        for ref in ('HEAD', BASE, 'refs/heads/topic', self.initial):
            self.assertEqual(repository.resolve(self.root, ref), self.initial)
        for ref in ('topic', '--help', 'HEAD~0', 'refs/heads/topic^0', 'refs/tags/tag',
                    self.initial[:8], self.git('rev-parse', 'HEAD^{tree}')):
            with self.subTest(ref=ref), self.assertRaisesRegex(ValueError, '^[A-Z_]+$'):
                repository.resolve(self.root, ref)

    def test_unrelated_and_ambiguous_history(self):
        tree = self.git('rev-parse', 'HEAD^{tree}')
        unrelated = self.git('commit-tree', tree, '-m', 'independent')
        with self.assertRaisesRegex(ValueError, '^NO_COMMON_ANCESTOR$'):
            self.inspect(head=unrelated)
        other = self.commit({'file': b'edited'})
        left = self.git('commit-tree', tree, '-p', other, '-p', unrelated, '-m', 'left')
        right = self.git('commit-tree', tree, '-p', unrelated, '-p', other, '-m', 'right')
        with self.assertRaisesRegex(ValueError, '^AMBIGUOUS_ANCESTOR$'):
            self.inspect(left, right)

    def test_shallow(self):
        (self.root / '.git/shallow').write_text(self.initial + '\n', encoding='ascii')
        with self.assertRaisesRegex(ValueError, '^SHALLOW_REPOSITORY$'):
            self.inspect()

    def test_unsafe_path(self):
        blob = self.git('rev-parse', 'HEAD:file')
        tree = self.git('mktree', data=f'100644 blob {blob}\t.GiT\n'.encode())
        head = self.git('commit-tree', tree, '-p', self.initial, '-m', 'unsafe')
        with self.assertRaisesRegex(ValueError, '^UNSAFE_TREE_PATH$'):
            self.inspect(head=head)

    def test_case_insensitive_directory_collision(self):
        blob = self.git('rev-parse', 'HEAD:file')
        tree = self.git('rev-parse', 'HEAD^{tree}')
        rows = f'100644 blob {blob}\tDir\n040000 tree {tree}\tdir\n'
        bad = self.git('mktree', data=rows.encode())
        head = self.git('commit-tree', bad, '-p', self.initial, '-m', 'collision')
        with self.assertRaisesRegex(ValueError, '^UNSAFE_TREE_PATH$'):
            self.inspect(head=head)

    def test_missing_blob(self):
        missing = 'a' * len(self.initial)
        row = f'100644 blob {missing}\tfile\n'
        tree = self.git('mktree', '--missing', data=row.encode())
        head = self.git('commit-tree', tree, '-p', self.initial, '-m', 'incomplete')
        with self.assertRaisesRegex(ValueError, '^GIT_UNVERIFIED$'):
            self.inspect(head=head)

    def test_overlapping_file_merges_both_edits(self):
        self.initial = self.commit({'file': b'one\ntwo\nthree\nfour\nfive\n'})
        self.fork({'file': b'first\ntwo\nthree\nfour\nfive\n'})
        self.commit({'file': b'one\ntwo\nthree\nfour\nlast\n'})
        pair = self.inspect()
        self.assertEqual(pair['ours'] & pair['theirs'], {'file'})
        self.assertEqual(pair['after'], {'file': b'first\ntwo\nthree\nfour\nlast\n'})
        self.assertEqual(pair['conflicts'], [])

    def test_link_and_submodule(self):
        (self.root / 'link').symlink_to('../outside')
        link = self.commit({})
        self.git('update-index', '--add', '--cacheinfo', f'160000,{self.initial},module')
        self.git('update-index', '--force-remove', 'link')
        self.git('commit', '-m', 'gitlink')
        for head in (link, 'HEAD'):
            with self.subTest(head=head), self.assertRaisesRegex(ValueError, '^UNSUPPORTED_TREE_ENTRY$'):
                self.inspect(head=head)

    def test_file_and_tree_limits(self):
        self.commit({'oversize': b'x' * (2 * 1024 * 1024 + 1)})
        with self.assertRaisesRegex(ValueError, '^TREE_LIMIT$'):
            self.inspect()
        for count, size in ((4001, 1), (17, 2 * 1024 * 1024)):
            blob = self.git('hash-object', '-w', '--stdin', data=b'x' * size)
            entries = ''.join(f'100644 blob {blob}\tf{i}\n' for i in range(count))
            tree = self.git('mktree', data=entries.encode())
            head = self.git('commit-tree', tree, '-p', self.initial, '-m', 'large')
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, '^TREE_LIMIT$'):
                self.inspect(head=head)
