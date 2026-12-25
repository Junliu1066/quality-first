"""Exercise what a coding assistant actually receives. No reviewed source is imported."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
CLI = SKILL / 'pr/assess.py'


def invoke(cli, *args, cwd, codes=(0,)):
    proc = subprocess.run([sys.executable, '-IB', cli, *args], cwd=cwd, capture_output=True,
                          text=True, timeout=30)
    if proc.stderr or proc.returncode not in codes:
        raise AssertionError((proc.returncode, proc.stderr[:250], proc.stdout[:400]))
    return proc.stdout


class OptionalExamples(unittest.TestCase):
    def test_prose_request_is_not_a_veto_on_writing_code(self):
        for text in ('写一段处理支付回调重试的代码', '请撰写一个支付回调去重的单元测试',
                     'Write a handler for payment webhook retries'):
            with self.subTest(text=text):
                data = json.loads(invoke(SKILL/'scripts/experience.py', '--task', text, cwd=SKILL))
                topics = [r['topic'] for r in data['references']]
                self.assertIn(topics[0], {'webhook-delivery', 'payment-notification-inbox', 'test-replay-effect'})
                self.assertNotIn('charge-unknown-outcome', topics)

    def test_text_about_code_does_not_request_code(self):
        for text in ('写一段关于支付回调重试代码的宣传文案', '撰写一份支付流程说明',
                     '写一段关于缓存的诗', '写一段支付成功的祝福语',
                     '把这段支付代码翻译成法文', 'Compose an email about retrying failed payments'):
            with self.subTest(text=text):
                data = json.loads(invoke(SKILL/'scripts/experience.py', '--task', text, cwd=SKILL, codes=(2,)))
                self.assertEqual(data['status'], 'NO_REFERENCE')


class Modes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.root = self.top/'candidate'
        self.old = self.top/'prior'
        self.old.mkdir()
        self.root.mkdir()

    def query(self, mode, *flags, codes=(0,), cli=CLI):
        output = invoke(cli, mode, self.root, *flags, '--json', cwd=self.top, codes=codes)
        self.assertNotIn(str(self.top), output)
        data = json.loads(output)
        self.assertEqual(data['schema'], 'qf-inspection/1')
        self.assertIs(data['authorized'], False)
        self.assertIs(data['executed'], False)
        self.assertIs(data['advisory'], True)
        self.assertNotIn('PASS', data['status'])
        return data

    def test_unchanged_cycle_belongs_to_checkup_not_the_current_edit(self):
        for folder in (self.root, self.old):
            (folder/'one.py').write_text('import two\n')
            (folder/'two.py').write_text('import one\n')
        (self.root/'manual.md').write_text('说明')
        delta = self.query('daily', '--before', self.old, '--locations')
        self.assertEqual(delta['changed'], ['manual.md'])
        self.assertEqual(delta['questions'], [])
        self.assertNotIn('one.py', str(delta))
        check = self.query('checkup', '--locations')
        self.assertEqual(check['changed'], [])
        self.assertIn('one.py', check['affected'])
        self.assertIn('DEPENDENCY_CYCLE', {r['code'] for r in check['evidence']})
        self.assertTrue(check['questions'])
        self.assertIn('two.py', str(check['links']))
        self.assertIn('项目体检', invoke(CLI, 'checkup', self.root, cwd=self.top))

    def test_default_output_contains_no_source_names_or_project_commands(self):
        (self.root/'internal_price.py').write_text(
            'def private_policy(total):\n    if total >= 520: return 9\n'
            'def alternate(total):\n    if total >= 520: return 9\n'
            'raise RuntimeError("never-load-this")\n')
        (self.root/'assess.py').write_text('raise RuntimeError("untrusted")')
        result = self.query('checkup')
        self.assertIn('DUPLICATE_DECISION', str(result['evidence']))
        for name in ('internal_price', 'private_policy', 'alternate', 'never-load-this', 'assess.py'):
            self.assertNotIn(name, str(result))
        self.assertIn('internal_price.py', str(self.query('checkup', '--locations')['evidence']))
        self.assertEqual(len(list(self.root.iterdir())), 2)

    def test_rereading_a_different_tree_does_not_reuse_the_old_subject(self):
        f = self.root/'state.py'
        f.write_text('count = 1')
        one = self.query('checkup')
        two = self.query('checkup', '--locations', '--expect', one['subject'])
        self.assertEqual(two['subject'], one['subject'])
        f.write_text('count = 2')
        stale = self.query('checkup', '--expect', one['subject'], codes=(3,))
        self.assertEqual(stale['status'], 'STALE')
        self.assertNotEqual(stale['subject'], one['subject'])
        self.assertEqual(stale['questions'], [])

    def test_checkup_understands_partial_and_empty_inputs(self):
        self.assertEqual(self.query('checkup', codes=(2,))['status'], 'UNVERIFIED')
        (self.root/'module.py').write_text('def f(:')
        (self.root/'opaque.dat').write_bytes(b'\0\xff')
        (self.root/'okay.py').write_text('x = 1')
        report = self.query('checkup', '--locations', codes=(2,))
        self.assertTrue(report['gaps'])
        self.assertIn('module.py', report['gapFiles'])
        self.assertNotIn('okay.py', report['gapFiles'])
        self.assertIn('okay.py', report['affected'])
        self.assertTrue(report['coverage'])

    def test_isolated_error_handler_does_not_demand_recovery_or_restructuring(self):
        (self.root/'text.py').write_text('def parse(x):\n    try: return int(x)\n    except ValueError: return 0\n')
        report = self.query('checkup')
        self.assertFalse(report['questions'])
        self.assertFalse(report['blocks'])

    def test_local_increment_is_not_evidence_of_two_actors(self):
        (self.root/'counter.py').write_text('def bump(item):\n    item.count = item.count + 1\n')
        report = self.query('checkup')
        self.assertFalse(report['questions'])
        self.assertNotIn('SHARED_STATE', str(report['evidence']))
        (self.root/'view.py').write_text('def show(item): return item.count\n')
        self.assertIn('SHARED_STATE', str(self.query('checkup')['evidence']))

    def test_two_functions_in_one_module_are_not_one_reader(self):
        path = self.root/'queue.py'
        writer = 'def hold(item): item.blocked = True\n'
        reader = 'def send(item): return not item.blocked\n'
        for source in (writer + reader, reader + writer):
            path.write_text(source)
            report = self.query('checkup', '--locations')
            self.assertIn('SHARED_STATE', {r['code'] for r in report['evidence']})
            self.assertIn('recovery', {q['topic'] for q in report['questions']})
        path.write_text('def toggle(item):\n    was = item.blocked\n    item.blocked = not was\n')
        self.assertFalse(self.query('checkup')['questions'])

    def test_checkup_with_only_documents_or_configuration_has_no_analyzed_code(self):
        (self.root/'notes.md').write_text('project outline')
        for name in ('notes.md', 'config.yml'):
            (self.root/name).write_text('flag: true')
            result = self.query('checkup', codes=(2,))
            self.assertIn('NO_ANALYZED_CODE', result['gaps'])
        (self.root/'main.py').write_text('def run(): return 0')
        self.assertNotIn('NO_ANALYZED_CODE', self.query('checkup')['gaps'])

    def test_export_subject_includes_both_git_indexes(self):
        env = dict(PATH=os.defpath, HOME=str(self.top), GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_CONFIG_NOSYSTEM='1', GIT_ALLOW_PROTOCOL='')
        for folder in (self.old, self.root):
            subprocess.run(['/usr/bin/git', 'init', '--template=', '-q'], cwd=folder, env=env, check=True)
            (folder/'example.py').write_text('a = 1')
        args = ['--before', self.old]
        original = self.query('daily', *args)
        for folder in (self.root, self.old):
            subprocess.run(['/usr/bin/git', 'add', 'example.py'], cwd=folder, env=env, check=True)
            stale = self.query('daily', *args, '--expect', original['subject'], codes=(3,))
            self.assertEqual(stale['status'], 'STALE')
            original = self.query('daily', *args)

    def test_no_code_delta_does_not_repeat_old_risk_questions(self):
        code = 'def send(item):\n    if item.blocked: return False\n    return retry(item)\n'
        (self.root/'app.py').write_text('# clearer comment\n' + code)
        (self.old/'app.py').write_text(code)
        data = self.query('daily', '--before', self.old, '--locations')
        self.assertEqual(data['changed'], ['app.py'])
        self.assertEqual(data['questions'], [])
        self.assertIn('recovery', str(self.query('checkup')['questions']))

    def test_ambiguous_requests_never_expand_scope_or_echo_private_values(self):
        for mode, flags in [('daily', []), ('checkup', ['--worktree']), ('checkup', ['--base', 'HEAD']),
                            ('daily', ['--before', self.old, '--result', 'HEAD']),
                            ('daily', ['--worktree', '--head', 'HEAD']), ('merge', []),
                            ('daily', ['--before', self.old, '--before', self.old]),
                            ('daily', ['--before', self.old, '--managed', 'secret-private-test'])]:
            with self.subTest(mode=mode, flags=flags):
                data = self.query(mode, *flags, codes=(2,))
                self.assertEqual(data['status'], 'UNVERIFIED')
                self.assertNotIn('secret-private-test', str(data))
                self.assertFalse(data['evidence'])

    def test_static_recovery_prompts_work_without_a_library(self):
        copy = self.top/'offline'
        for part in ['pr', 'scripts']:
            shutil.copytree(SKILL/part, copy/part)
        (self.root/'state.py').write_text('async def hold(item):\n    item.blocked = True\n    await save(item)\n')
        (self.root/'gate.py').write_text('def send(item):\n    if item.blocked: return False\n    return True\n')
        baseline = self.query('checkup', '--locations')
        offline = self.query('checkup', '--locations', cli=copy/'pr/assess.py')
        self.assertEqual(baseline, offline)
        self.assertTrue(offline['evidence'])
        self.assertIn('没有新请求', str(offline['questions']))
        self.assertIn('原业务', str(offline['questions']))
        self.assertNotIn('已确认故障', str(offline['questions']))

    def test_changed_rule_keeps_untouched_peer_and_disproving_example(self):
        def sample(limit):
            return (f'def accept(n):\n    if n >= {limit}: return 1\n'
                    'def confirm(n):\n    if n >= 10: return 1\n')
        (self.old/'price.py').write_text(sample(10))
        (self.root/'price.py').write_text(sample(12))
        data = self.query('daily', '--before', self.old, '--locations')
        self.assertIn('DECISION_DIVERGENCE', str(data['evidence']))
        self.assertIn('独立', str(data['questions']))
        self.assertIn('price.py', str(data['questions']))
        self.assertTrue(all(q['probe'] and q['why'] for q in data['questions']))

    def test_protected_test_inventory_changes_are_not_advisory_successes(self):
        (self.old/'cases.txt').write_text('first\nsecond\n')
        (self.root/'cases.txt').write_text('first\n')
        result = self.query('daily', '--before', self.old, codes=(1,))
        self.assertIn('CASE_REMOVED', result['blocks'])
        self.assertEqual(result['status'], 'BLOCK')

    def test_checkup_ignores_sensitive_material_even_with_locations(self):
        (self.root/'module.py').write_text('a = 1')
        (self.root/'.env').write_text('fake material')
        data = self.query('checkup', '--locations', codes=(2,))
        self.assertGreater(sum(data['excluded'].values()), 0)
        self.assertNotIn('fake material', str(data))
        self.assertNotIn('.env', str(data))

    def test_test_like_names_do_not_hide_production_guards(self):
        code = 'def send(item):\n    if item.blocked: return False\n    return retry(item)\n'
        (self.root/'spec').mkdir()
        for path in ('testimonials.py', 'spec/dispatcher.py', 'test_connection.py'):
            (self.root/path).write_text(code)
        (self.root/'test_send.py').write_text('def test_recovery():\n    assert retry()\n')
        view = self.query('checkup', '--locations')
        self.assertEqual({e['path'] for e in view['evidence'] if e['code'] == 'RECOVERY'},
                         {'testimonials.py', 'spec/dispatcher.py', 'test_connection.py'})

    def _git(self, *args):
        env = dict(PATH=os.defpath, HOME=str(self.top), GIT_CONFIG_NOSYSTEM='1',
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL='')
        return subprocess.check_output(['/usr/bin/git', '-c', 'core.hooksPath='+os.devnull,
                                        '-c', 'user.name=Fixture', '-c', 'user.email=', *args],
                                       cwd=self.root, text=True, env=env).strip()

    def test_both_sides_removing_the_same_check_must_not_cancel_out(self):
        git = self._git
        git('init', '--template=', '-q')
        cases = self.root/'cases.txt'
        cases.write_text('preserve\nother\n')
        (self.root/'service.py').write_text('def read(): return 5\n')
        (self.root/'test_required.py').write_text('from service import read\ndef test_preserve(): assert read() == 5\n')
        git('add', '.')
        ancestor = git('commit-tree', git('write-tree'), '-m', 'original')
        cases.write_text('other\n')
        git('add', 'cases.txt')
        git('update-index', '--force-remove', 'test_required.py')
        tree = git('write-tree')
        left, right = [git('commit-tree', tree, '-p', ancestor, '-m', msg) for msg in ('left', 'right')]
        result = git('commit-tree', tree, '-p', left, '-p', right, '-m', 'both')
        for extra in ([], ['--result', result]):
            data = self.query('daily', '--base', left, '--head', right, *extra, codes=(1,))
            self.assertEqual(data['changed'], [])
            self.assertIn('CASE_REMOVED', data['blocks'])
            self.assertIn('TEST_REMOVED', data['gaps'])
            self.assertIn('ancestor', [r['snapshot'] for r in data['evidence']])
        restored = git('commit-tree', ancestor + '^{tree}', '-p', left, '-p', right, '-m', 'restore')
        data = self.query('daily', '--base', left, '--head', right, '--result', restored, codes=(2,))
        self.assertNotIn('CASE_REMOVED', data['blocks'])
        self.assertNotIn('TEST_REMOVED', data['gaps'])
        one = self.query('daily', '--base', ancestor, '--head', left, codes=(1,))
        self.assertIn('CASE_REMOVED', one['blocks'])

    def test_two_branches_touch_different_connected_files_and_actual_result(self):
        git = self._git

        def commit(name, text):
            (self.root/name).write_text(text)
            git('add', name)
            git('commit', '-qm', 'fixture')
            return git('rev-parse', 'HEAD')

        git('init', '--template=', '-b', 'stable')
        commit('source.py', 'def read(): return 5\n')
        ancestor = commit('usage.py', 'from source import read\ndef n(): return int(read())\n')
        base = commit('usage.py', 'from source import read\ndef n(): return read()+1\n')
        git('checkout', '-qb', 'feature', ancestor)
        head = commit('source.py', 'def read(): return "5"\n')
        args = ['--base', base, '--head', head, '--locations']
        data = self.query('daily', *args)
        self.assertEqual(data['scope'], 'preview')
        self.assertEqual(data['merge']['targetChanges'], ['usage.py'])
        self.assertEqual(data['merge']['topicChanges'], ['source.py'])
        self.assertIn('usage.py', data['merge']['interactions'])
        self.assertIn('合并', str(data['questions']))
        self.assertEqual(git('rev-parse', 'HEAD'), head)
        self.assertEqual(git('status', '--porcelain'), '')
        result = git('commit-tree', 'HEAD^{tree}', '-p', base, '-p', head, '-m', 'manual resolution')
        real = self.query('daily', *args, '--result', result, codes=(2,))
        self.assertEqual(real['scope'], 'result')
        self.assertEqual(real['identities']['result'], result)
        self.assertIn('usage.py', real['merge']['targetChanges'])
        self.assertTrue(real['gaps'])
        self.assertIn('usage.py', real['merge']['resultOnly'])
        self.assertEqual(git('rev-parse', 'HEAD'), head)

        # Two branches also edit the same line. A conflict isn't a preview tree.
        other = commit('usage.py', 'from source import read\ndef n(): return len(read())\n')
        conflict = self.query('daily', '--base', base, '--head', other, codes=(1,))
        self.assertIn('MERGE_CONFLICT', conflict['blocks'])
        self.assertIsNone(conflict['identities']['tree'])
        self.assertNotIn('usage.py', str(conflict))
        self.assertEqual(git('rev-parse', 'HEAD'), other)
