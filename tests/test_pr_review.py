"""Exercise the public CLI on disposable projects, never on the developer checkout."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'skills/quality-first/pr/review.py'
CASES = ['test_public.Public.test_' + name for name in ('target', 'neighbor', 'denied')]
SUITE = '''import unittest
import producer
import reader

class Public(unittest.TestCase):
    def test_target(self):
        self.assertEqual(reader.present(producer.days()), 7)

    def test_neighbor(self):
        self.assertEqual(reader.present(0), 0)

    def test_denied(self):
        with self.assertRaises(ValueError):
            reader.present(-1)
'''
READER = '''def present(value):
    if int(value) < 0:
        raise ValueError
    return int(value)
'''


class ReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.root = self.folder / 'workspace'
        self.root.mkdir()
        self.env = dict(HOME=str(self.folder), PATH=os.defpath, GIT_CONFIG_NOSYSTEM='1',
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL='')
        self.git('init', '--template=', '-b', 'stable')
        self.policy = self.folder / 'review.json'
        self.initial = self.commit({'producer.py': 'def days():\n    return 7\n',
                                    'reader.py': READER, 'test_public.py': SUITE})

    def git(self, *args):
        return subprocess.check_output(['/usr/bin/git', '-c', 'user.name=Fixture', '-c', 'user.email=',
                                        '-c', 'core.hooksPath=' + os.devnull, *args], cwd=self.root,
                                       env=self.env, stderr=subprocess.DEVNULL, text=True).strip()

    def commit(self, changes):
        for name, text in changes.items():
            (self.root / name).write_text(text, encoding='utf-8')
        self.git('add', '--', *changes)
        self.git('commit', '-qm', 'fixture')
        return self.git('rev-parse', 'HEAD')

    def run_cli(self, code, *options, text=False):
        self.assertTrue(CLI.is_file(), 'Missing PR inspector')
        command = [sys.executable, '-IB', CLI, *options]
        if not text:
            command.append('--json')
        p = subprocess.run(command, cwd=self.folder, capture_output=True, text=True, env=self.env, timeout=30)
        self.assertEqual(p.stderr, '')
        self.assertNotIn(str(self.folder), p.stdout)
        self.assertEqual(p.returncode, code, p.stdout[:1200])
        if text:
            return p.stdout
        result = json.loads(p.stdout)
        self.assertIs(result['authorized'], False)
        self.assertEqual(result['status'], ('SCOPED_CHECK', 'BLOCK', 'UNVERIFIED', 'STALE')[code])
        return result

    def test_combination(self):
        # Neither change alone fails. Their integrated dispatch violates the old type contract.
        base = self.commit({'reader.py': READER.replace('return int(value)', 'return value + 0')})
        self.git('checkout', '-qb', 'independent', self.initial)
        head = self.commit({'producer.py': 'def days():\n    return "7"\n'})
        self.policy.write_text(json.dumps({'schema': 1, 'scope': ['producer.py'], 'intent': 'DAYS-1',
                                           'checks': {'runner': 'python', 'required': CASES}}))
        args = [self.root, '--base', base, '--head', head, '--policy', self.policy, '--locations']
        report = self.run_cli(2, *args)
        self.assertEqual(report['history']['behind'], 1)
        self.assertEqual(report['history']['ahead'], 1)
        self.assertEqual(report['conflicts'], [])
        self.assertIn('test_public.py', report['affected'])
        self.assertFalse(report['runs'])
        result = self.run_cli(1, *args, '--managed', '--expect', report['subject'])
        self.assertEqual([item['status'] for item in result['runs']], ['MATCH', 'MATCH', 'BLOCK'])
        self.assertIn('INTEGRATION_REGRESSION', {f['code'] for f in result['findings']})
        self.assertEqual(result['runs'][-1]['failed'], [CASES[0]])
        self.assertEqual(result['runs'][-1]['passed'], 2)
        self.assertEqual(self.git('status', '--porcelain'), '')

    def test_policy_pin_and_two_fresh_integration_runs(self):
        self.commit({'producer.py': 'def days():\n    return 1 + 6\n'})
        options = [self.root, '--base', self.initial, '--policy', self.policy]
        config = {'schema': 1, 'intent': 'DAYS-2', 'checks': {'runner': 'python', 'required': CASES}}
        self.policy.write_text(json.dumps(config))
        baseline = self.run_cli(2, *options)
        self.assertFalse(self.run_cli(2, *options, '--managed')['runs'])
        result = self.run_cli(0, *options, '--managed', '--expect', baseline['subject'])
        self.assertEqual([r['phase'] for r in result['runs']], ['base', 'head', 'merged', 'repeat'])
        self.assertTrue(all(r['passed'] == 3 and r['status'] == 'MATCH' for r in result['runs']))
        self.policy.write_text(json.dumps(dict(config, intent='DAYS-3')))
        self.assertFalse(self.run_cli(3, *options, '--managed', '--expect', baseline['subject'])['runs'])

    def test_policy_cannot_be_taken_from_candidate_or_choose_commands(self):
        for path, contents in [(self.root / 'policy', '{"schema":1}'),
                               (self.policy, '{"schema":1,"schema":1}'),
                               (self.policy, '{"schema":true}'),
                               (self.policy, '{"schema":1,"command":"do-not-echo"}'),
                               (self.policy, '{"schema":1,"writers":{"price":"unknown"}}'),
                               (self.policy, '{"schema":1,"scope":["../*"]}')]:
            with self.subTest(contents=contents):
                path.write_text(contents)
                result = self.run_cli(2, self.root, '--base', self.initial, '--policy', path)
                self.assertEqual(result['findings'][0]['code'], 'INVALID_POLICY')
                self.assertNotIn('do-not-echo', json.dumps(result))

    def test_same_content_is_not_a_conflict_and_local_dirt_is_visible(self):
        base = self.commit({'intro.md': 'hello'})
        self.git('checkout', '-qb', 'topic', self.initial)
        self.commit({'note.md': 'temporary'})
        (self.root / 'note.md').unlink()
        self.git('add', '-u')
        self.commit({'intro.md': 'hello'})
        args = (self.root, '--base', base)
        report = self.run_cli(0, *args)
        self.assertTrue(report['history']['sameTree'])
        self.assertFalse(report['changed'])
        self.assertFalse(report['conflicts'])
        (self.root / 'reader.py').write_text('raise RuntimeError')
        self.assertIn('WORKTREE_EXCLUDED', {f['code'] for f in self.run_cli(2, *args)['findings']})
        text = self.run_cli(2, *args, text=True)
        self.assertIn('内容相同', text)
        self.assertIn('未提交', text)

    def test_change_outside_user_scope_and_sensitive_name(self):
        self.commit({'intro.md': 'added', '.env.private': 'redacted-synthetic', 'x.rs': 'fn main() {}'})
        self.policy.write_text('{"schema":1,"scope":["*.md"]}')
        result = self.run_cli(1, self.root, '--base', self.initial, '--policy', self.policy, '--locations')
        self.assertIn('OUT_OF_SCOPE', {f['code'] for f in result['findings']})
        self.assertNotIn('.env.private', json.dumps(result))
        self.assertNotIn('redacted-synthetic', json.dumps(result))

    def test_cross_language_consumer_and_peer_overlap(self):
        base = self.commit({'public.ts': 'export const item = {durationDays: 3};',
                            'mobile.kt': 'fun show() = bundle.getInt("durationDays")',
                            'theme.kt': 'fun title() = bundle.getInt("themeId")'})
        peer = self.commit({'mobile.kt': 'fun show() = data.getInt("durationDays")'})
        self.git('checkout', '-qb', 'edit', base)
        self.commit({'public.ts': 'export const item = {durationDays: "3"};'})
        result = self.run_cli(2, self.root, '--base', base, '--peer', peer, '--locations')
        self.assertIn('mobile.kt', result['affected'])
        self.assertNotIn('theme.kt', result['affected'])
        self.assertIn('mobile.kt', result['peers'][0]['overlap'])
        self.assertFalse(result['peers'][0]['conflicts'])

    def test_clean_docs_and_subject_change(self):
        self.commit({'使用说明.md': '读我'})
        report = self.run_cli(0, self.root, '--base', self.initial)
        self.assertNotIn('使用说明', json.dumps(report, ensure_ascii=False))
        self.assertFalse(report['runs'])
        self.assertEqual(report['changedCount'], 1)
        self.commit({'使用说明.md': '再读我'})
        self.run_cli(3, self.root, '--base', self.initial, '--expect', report['subject'])

    def test_no_git_two_snapshots_and_renamed_rules(self):
        for name, field in [('calendar', 'date'), ('library', 'bookmark')]:
            with self.subTest(name=name):
                before, after = self.folder / (name + '-old'), self.folder / name
                before.mkdir()
                after.mkdir()
                for folder in (before, after):
                    (folder / (name + '.py')).write_text(f'def save(s):\n    s.{field} = 3\n')
                (after / 'preview.py').write_text(f'def show(s):\n    s.{field} = 4\n')
                self.policy.write_text(json.dumps({'schema': 1, 'modules': {'core': [name + '.py'],
                                                                             'view': ['preview.py']},
                                                   'writers': {field: 'core'}, 'owners': {'view': 'mobile'}}))
                result = self.run_cli(1, after, '--before', before, '--policy', self.policy, '--locations')
                self.assertIn('UNAUTHORIZED_WRITE', {f['code'] for f in result['findings']})
                self.assertEqual(result['owners'], ['mobile'])
                self.assertNotIn('theme.py', result['affected'])

    def test_standalone_skill_contains_the_review_guide(self):
        skill = CLI.parents[1]
        self.assertIn('(references/pr.md)', (skill / 'SKILL.md').read_text())
        self.assertIn('pr/review.py', (skill / 'references/pr.md').read_text())

    def test_worktree_review_includes_new_and_deleted_paths_without_staging(self):
        (self.root / 'reader.py').unlink()
        (self.root / 'new.py').write_text('raise RuntimeError("not executed")')
        self.git('add', 'reader.py')
        index = self.root / '.git/index'
        before = index.read_bytes()
        report = self.run_cli(2, self.root, '--worktree', '--locations')
        self.assertEqual(report['changed'], ['new.py', 'reader.py'])
        self.assertIn('test_public.py', report['affected'])
        self.assertEqual(index.read_bytes(), before)
        self.assertFalse(report['runs'])
        (self.root / 'link').symlink_to(self.policy)
        self.assertIn('UNSAFE_WORKTREE', {f['code'] for f in self.run_cli(2, self.root, '--worktree')['findings']})

    def test_index_only_does_not_look_like_no_changes(self):
        path = self.root / 'reader.py'
        path.write_text('changed = True')
        self.git('add', 'reader.py')
        path.write_text(READER)
        output = self.run_cli(2, self.root, '--worktree')
        self.assertIn('INDEX_DIFFERS', {f['code'] for f in output['findings']})

    def test_declared_cross_stack_contract_is_not_specific_to_languages(self):
        before = self.commit({'writer.ex': 'original', 'screen.dart': 'consumer', 'elsewhere.dart': 'unchanged'})
        self.commit({'writer.ex': 'changed'})
        self.policy.write_text(json.dumps({'schema': 1, 'contracts': {
            'event': {'providers': ['*.ex'], 'consumers': ['screen.dart']}}}))
        result = self.run_cli(2, self.root, '--base', before, '--policy', self.policy, '--locations')
        self.assertEqual(result['affected'], ['screen.dart', 'writer.ex'])
        self.assertEqual(result['contracts'], ['event'])

    def test_missing_coverage_and_invalid_input_are_not_clearance(self):
        self.commit({'book.py': 'def page(): return 2'})
        output = self.run_cli(2, self.root, '--base', self.initial)
        self.assertIn('NO_EXECUTION', {f['code'] for f in output['findings']})
        for args in [('--base', self.initial, '--base', self.initial), ('--github', 'invalid'),
                     ('--worktree', '--managed'), ('--worktree', '--peer', self.initial)]:
            with self.subTest(args=args):
                result = self.run_cli(2, self.root, *args)
                self.assertEqual(result['findings'][0]['code'], 'INVALID_INPUT')

    def test_changed_test_cannot_supply_its_own_execution_evidence(self):
        self.commit({'test_public.py': SUITE.replace('self.assertEqual(reader.present(0), 0)', 'pass')})
        self.policy.write_text(json.dumps({'schema': 1, 'checks': {'runner': 'python', 'required': CASES}}))
        opts = (self.root, '--base', self.initial, '--policy', self.policy)
        result = self.run_cli(1, *opts)
        self.assertIn('TEST_EMPTY', {item['code'] for item in result['findings']})
        again = self.run_cli(1, *opts, '--managed', '--expect', result['subject'])
        self.assertEqual(again['runs'], [])

    def test_demo_checks_expected_failures(self):
        demo = ROOT / 'pr_demo.py'
        self.assertTrue(demo.is_file())
        cmd = subprocess.run([sys.executable, '-IB', demo], capture_output=True, cwd=self.folder,
                             text=True, timeout=40, env=self.env)
        self.assertEqual((cmd.returncode, cmd.stderr), (0, ''))
        self.assertIn('INTEGRATION_REGRESSION', cmd.stdout)
        self.assertIn('UNAUTHORIZED_WRITE', cmd.stdout)
        self.assertIn('SCOPED_CHECK', cmd.stdout)

    def test_prompt_and_executable_docs_are_not_inert(self):
        path = self.root / 'start.md'
        path.write_text('operational')
        path.chmod(0o755)
        self.commit({'SKILL.md': 'conditional instructions', 'start.md': 'operational'})
        self.git('update-index', '--chmod=+x', 'start.md')
        if self.git('diff', '--cached', '--name-only'):
            self.git('commit', '-qm', 'mode')
        items = self.run_cli(2, self.root, '--base', self.initial, '--locations')['findings']
        self.assertIn(('CONTROL_CHANGED', 'SKILL.md'), [(f['code'], f.get('path')) for f in items])
        self.assertIn(('EXECUTABLE_CHANGED', 'start.md'), [(f['code'], f.get('path')) for f in items])

    def test_added_tests_need_distinct_protected_inventories(self):
        extra = 'test_public.Public.test_extra'
        self.commit({'test_public.py': SUITE + '\n    def test_extra(self):\n        self.assertEqual(7, producer.days())\n'})
        config = {'schema': 1, 'intent': 'DAYS-4', 'checks': {'runner': 'python', 'required': CASES,
                                                               'headExtra': [extra]}}
        self.policy.write_text(json.dumps(config))
        opts = (self.root, '--base', self.initial, '--policy', self.policy)
        baseline = self.run_cli(2, *opts)
        self.assertIn('subject', baseline)
        outcome = self.run_cli(0, *opts, '--managed', '--expect', baseline['subject'])
        self.assertEqual([r['passed'] for r in outcome['runs']], [3, 4, 4, 4])

    def test_suppressed_base_test_never_disappears_under_directory_detection(self):
        before = self.commit({'cases.txt': 'old\nkeep\n', 'safety.md': 'unchanged'})
        self.commit({'cases.txt': 'keep\nnew\n'})
        result = self.run_cli(1, self.root, '--base', before)
        self.assertEqual(result['testDelta']['removedCases'], 1)
        self.assertEqual(result['testDelta']['addedCases'], 1)
        self.assertIn('CASE_REMOVED', {item['code'] for item in result['findings']})

    def test_review_requires_explicit_nonempty_targets(self):
        self.commit({'intro.md': 'changes'})
        for args in [('--head', ''), ('--head=',), ('--github', '', '--target', 'main', '--pr', '7')]:
            with self.subTest(args=args):
                result = self.run_cli(2, self.root, '--base', self.initial, *args)
                self.assertEqual(result['findings'][0]['code'], 'INVALID_INPUT')
        cached = 'refs/remotes/cached/topic'
        self.git('update-ref', cached, 'HEAD')
        result = self.run_cli(2, self.root, '--base', self.initial, '--head', cached)
        self.assertIn('REMOTE_CACHE', {f['code'] for f in result['findings']})

    def test_review_requires_declared_manifest_even_on_same_tree(self):
        self.policy.write_text('{"schema":1,"cases":"required.list"}')
        for content in (None, 'one\none\n'):
            if content:
                self.commit({'required.list': content})
            with self.subTest(content=content):
                result = self.run_cli(2, self.root, '--base', 'HEAD', '--policy', self.policy)
                self.assertIn('CASE_LIST_INVALID', {f['code'] for f in result['findings']})

    def test_review_follows_contract_to_indirect_caller_and_peer(self):
        before = self.commit({'provider.ex': 'old', 'screen.py': 'import reader'})
        peer = self.commit({'screen.py': 'import reader\nactive = True'})
        self.git('checkout', '-qb', 'write', before)
        self.commit({'provider.ex': 'new'})
        self.policy.write_text(json.dumps({'schema': 1, 'modules': {'view': ['screen.py'], 'logic': ['provider.ex']},
                                           'owners': {'view': 'client'}, 'contracts': {'plan': {
                                               'providers': ['provider.ex'], 'consumers': ['reader.py']}}}))
        result = self.run_cli(2, self.root, '--base', before, '--policy', self.policy, '--peer', peer, '--locations')
        self.assertIn('screen.py', result['affected'])
        self.assertIn('client', result['owners'])
        self.assertIn('screen.py', result['peers'][0]['overlap'])

    def test_review_distinguishes_executable_content_from_docs(self):
        path = self.root / 'start.md'
        path.write_text('first')
        path.chmod(0o755)
        base = self.commit({'start.md': 'first'})
        path.write_text('second')
        self.run_cli(2, self.root, '--worktree')
        self.commit({'start.md': 'second'})
        self.run_cli(2, self.root, '--base', base)

    def test_review_reports_peer_conflict_without_blocking_own_docs(self):
        base = self.commit({'reader.py': 'a = 1'})
        self.git('checkout', '-qb', 'parallel', self.initial)
        peer = self.commit({'reader.py': 'a = 2'})
        self.git('checkout', '-qb', 'docs', self.initial)
        self.commit({'manual.md': 'only docs'})
        text = self.run_cli(0, self.root, '--base', base, '--peer', peer, text=True)
        self.assertIn('PEER_TARGET_CONFLICT', text)

    def test_review_runs_despite_language_gap_but_keeps_gap(self):
        # Static analysis is unavailable for the other component; run the actual protected suite.
        self.commit({'other.go': 'package shared'})
        self.policy.write_text(json.dumps({'schema': 1, 'checks': {'runner': 'python', 'required': CASES}}))
        args = (self.root, '--base', self.initial, '--policy', self.policy)
        info = self.run_cli(2, *args)
        result = self.run_cli(2, *args, '--managed', '--expect', info['subject'])
        self.assertEqual([r['status'] for r in result['runs']], ['MATCH'] * 4)
        self.assertIn('UNSUPPORTED_SOURCE', {f['code'] for f in result['findings']})
