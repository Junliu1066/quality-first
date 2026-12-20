import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts'
BASE = 'refs/remotes/origin/main'


class DeliveryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'private-project'
        self.root.mkdir()
        self.env = {'PATH': os.defpath, 'HOME': tmp.name, 'GIT_CONFIG_NOSYSTEM': '1',
                    'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_ALLOW_PROTOCOL': '',
                    'GIT_TERMINAL_PROMPT': '0', 'GIT_NO_LAZY_FETCH': '1'}
        self.git('init', '--template=', '-b', 'private-branch')
        self.file = self.root / 'private-file'
        self.initial = self.commit('base')
        self.git('update-ref', BASE, self.initial)

    def git(self, *args):
        command = ['/usr/bin/git', '-c', 'core.hooksPath=' + os.devnull,
                   '-c', 'core.fsmonitor=false', '-c', 'commit.gpgSign=false',
                   '-c', 'tag.gpgSign=false', '-c', 'user.name=Fixture',
                   '-c', 'user.email=fixture' + '@' + 'example.invalid', *args]
        return subprocess.check_output(command, cwd=self.root, env=self.env,
                                       stderr=subprocess.DEVNULL).decode().strip()

    def commit(self, text):
        self.file.write_text(text, encoding='utf-8')
        self.git('add', self.file.name)
        self.git('commit', '-m', 'private-message')
        return self.git('rev-parse', 'HEAD')

    def snapshot(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes())
                for p in self.root.rglob('*') if p.is_file()}

    def receipt(self, code, *args, observed=True, base=BASE, root=None):
        cmd = [sys.executable, '-IB', str(SCRIPTS / 'delivery.py'), str(root or self.root),
               '--base', base, *args]
        if observed:
            cmd.extend(['--observed-base', self.initial])
        before = self.snapshot()
        run = subprocess.run(cmd, capture_output=True, env=dict(self.env, GIT_DIR='/invalid'))
        self.assertEqual(run.stderr, b'')
        self.assertEqual(run.returncode, code, run.stdout)
        self.assertNotIn(b'private-', run.stdout)
        result = json.loads(run.stdout)
        self.assertIs(result['authorized'], False)
        self.assertIs(result['remoteVerified'], False)
        self.assertEqual(result['status'], ['LOCAL_CHECKED', 'BLOCK', 'UNVERIFIED', 'STALE'][code])
        self.assertEqual(before, self.snapshot())
        return result

    def test_cached_base_and_observed_local_ahead(self):
        head = self.commit('local')
        self.assertIn('CACHE_ONLY', self.receipt(2, observed=False)['issues'])
        result = self.receipt(0, '--required', self.initial, '--required', head)
        self.assertEqual((result['head'], result['ahead'], result['behind']), (head, 1, 0))
        self.assertEqual(result['required'], ['ANCESTOR', 'ANCESTOR'])
        self.assertEqual(result['branch'], 'ATTACHED')

    def test_behind_divergence_and_stale_observation(self):
        remote = self.commit('new main')
        self.git('update-ref', BASE, remote)
        self.git('checkout', '-b', 'local', self.initial)
        result = self.receipt(1, '--observed-base', remote, observed=False)
        self.assertEqual((result['ahead'], result['behind']), (0, 1))
        self.assertIn('BEHIND', result['issues'])
        self.commit('different')
        result = self.receipt(1, '--required', remote)
        self.assertEqual(result['required'], ['NOT_ANCESTOR'])
        self.assertTrue({'DIVERGED', 'BASE_CHANGED'} <= set(result['issues']))
        self.git('checkout', 'private-branch')
        self.assertIn('BASE_CHANGED', self.receipt(3)['issues'])

    def test_required_unknown_not_commit_and_shallow(self):
        blob = self.git('rev-parse', 'HEAD:' + self.file.name)
        result = self.receipt(2, '--required', 'f' * 40, '--required', blob)
        self.assertEqual(result['required'], ['UNKNOWN', 'UNKNOWN'])
        (self.root / '.git/shallow').write_text(self.initial + '\n', encoding='ascii')
        self.assertIn('SHALLOW', self.receipt(2)['issues'])

    def test_dirty_untracked_and_conflict(self):
        self.file.write_text('stage', encoding='utf-8')
        self.git('add', '.')
        self.file.write_text('edit', encoding='utf-8')
        (self.root / 'private-other').touch()
        self.assertEqual(self.receipt(1)['worktree'],
                         dict(staged=1, unstaged=1, untracked=1, conflicts=0))
        self.git('commit', '-am', 'one')
        self.git('checkout', '-b', 'side', self.initial)
        self.commit('other')
        with self.assertRaises(subprocess.CalledProcessError):
            self.git('merge', 'private-branch')
        self.assertEqual(self.receipt(1)['worktree']['conflicts'], 1)

    def test_version_advice_duplicate_tags_and_name_collision(self):
        for kind, expected in [('none', '1.2.3'), ('fix', '1.2.4'),
                               ('feature', '1.3.0'), ('breaking', '2.0.0')]:
            result = self.receipt(0, '--current', '1.2.3', '--change', kind)
            self.assertEqual(result['suggestedVersion'], expected)
        options = ('--current', '1.2.3', '--change', 'fix')
        self.git('branch', 'v1.2.4')
        self.assertIn('NAME_COLLISION', self.receipt(1, *options)['issues'])
        self.git('tag', '1.2.4')
        self.git('tag', '-a', 'v1.2.4', '-m', 'duplicate')
        self.assertIn('TAG_EXISTS', self.receipt(1, *options)['issues'])

    def test_unsafe_arguments_wrong_root_and_detached(self):
        for args in [('--current', '1.2.3'), ('--change', 'fix'), ('--required', 'HEAD'),
                     ('--current', '01.2.3', '--change', 'fix'), ('--private-arg',)]:
            self.receipt(2, *args)
        for name in ['HEAD', BASE + '~1', BASE + '@{0}', 'refs/tags/test', 'refs/heads/missing']:
            self.receipt(2, base=name)
        subdir = self.root / 'nested'
        subdir.mkdir()
        self.receipt(2, root=subdir)
        self.git('checkout', '--detach')
        self.assertIn('DETACHED', self.receipt(2)['issues'])

    def test_no_external_commands_and_unsupported_snapshots(self):
        for key in ['core.fsmonitor', 'diff.external', 'core.hooksPath']:
            self.git('config', key, './private-program')
        self.receipt(0)
        self.git('update-index', '--assume-unchanged', self.file.name)
        self.file.write_text('hidden', encoding='utf-8')
        self.assertIn('INDEX_UNCERTAIN', self.receipt(2)['issues'])
        self.git('config', 'remote.origin.promisor', 'true')
        self.assertIs(self.receipt(2)['rootVerified'], False)

    def test_local_branch_shadow_squash_and_malformed_tag(self):
        self.git('branch', 'main')
        other = self.commit('same content')
        self.git('branch', 'refs/heads/main')
        self.git('checkout', '-b', 'squash', self.initial)
        self.commit('intermediate')
        self.commit('same content')
        result = self.receipt(1, '--required', other, base='refs/heads/main')
        self.assertEqual(result['required'], ['NOT_ANCESTOR'])
        self.assertEqual(result['base'], self.initial)
        self.assertEqual(result['ahead'], 2)
        (self.root / '.git/refs/tags/v1.2.4').write_bytes(b'invalid\n')
        self.receipt(2, '--current', '1.2.3', '--change', 'fix')
