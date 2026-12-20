import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'skills/quality-first/scripts/memory.py'


class NotebookTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home / 'project'
        shutil.copytree(ROOT / 'examples', self.root)
        self.source = self.root / 'shop'
        self.policy = self.root / 'policy.json'
        self.adapter = self.root / 'adapter.py'
        self.run_args = ['run', self.source, '--policy', self.policy, '--trusted-adapter', self.adapter]

    def cli(self, *args, code=0, root=None, module='price'):
        proc = subprocess.run([sys.executable, '-IB', SCRIPT, root or self.root, module, *args],
                              env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)),
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, code, (proc.stdout, proc.stderr))
        return json.loads(proc.stdout)

    def reference(self, decision='0', revision='a' * 40):
        return ['learn', 'boundary', '--decision', decision, '--source',
                f'https://github.com/example/repo/blob/{revision}/rules.py#L3',
                '--license', 'MIT', '--lesson', '分离预览与发布', '--applies', '正式报告',
                '--exclude', '本地草稿', '--counterexample', '预览直接发布', '--control', '只读预览']

    def test_reference_is_inert_and_deduplicated(self):
        first = self.cli(*self.reference())
        self.assertEqual(self.cli(*self.reference()), first)
        self.assertEqual(first['state'], 'CANDIDATE')
        self.assertEqual(len(self.cli('history')['records']), 1)
        self.cli('confirm', str(first['revision']), code=2)
        self.cli(*self.reference(revision='main'), code=2)
        self.cli(*self.reference(decision='100'), code=2)
        self.assertEqual(self.cli('recall', module='other')['records'], [])

    def test_decision_change_reopens_reference_review(self):
        from unittest.mock import patch
        sys.path.insert(0, str(SCRIPT.parent))
        self.addCleanup(sys.path.remove, str(SCRIPT.parent))
        import memory_notes
        from argparse import Namespace
        self.cli(*self.reference())
        draft = self.cli('propose', '预览可以保存草稿，不能发布')['revision']
        self.assertEqual(self.cli('recall')['records'][-1]['state'], 'CANDIDATE')
        args = Namespace(command='confirm', revision=draft)
        with patch.object(Path, 'home', return_value=self.home), patch('sys.stdin.isatty', return_value=True), \
                patch('sys.stdout.isatty', return_value=True), patch('builtins.input', return_value=f'CONFIRM {draft}'), \
                patch('builtins.print'):
            _, decision = memory_notes.record(args, self.root.resolve(), 'price')
        records = self.cli('recall')['records']
        self.assertEqual(next(r['state'] for r in records if r['kind'] == 'reference'), 'REVIEW_REQUIRED')
        self.cli(*self.reference(), code=2)
        self.assertEqual(self.cli(*self.reference(str(decision['revision'])))['state'], 'CANDIDATE')
        history = self.cli('history')['records']
        self.assertEqual(sum(r['kind'] == 'reference' for r in history), 2)

    def test_draft_cannot_confirm_itself(self):
        self.assertEqual(self.cli('recall')['records'], [])
        self.assertFalse((self.home / '.quality-first').exists())
        first = self.cli('propose', '预览只读')['revision']
        self.cli('confirm', str(first), code=2)
        self.cli('propose', '预览和导出共用筛选')
        self.cli('confirm', str(first), code=2)
        self.assertEqual([r['state'] for r in self.cli('recall')['records']], ['DRAFT'])
        self.assertEqual(len(self.cli('history')['records']), 2)

    def test_separate_projects_and_modules(self):
        self.cli('bug', 'B1', '重复点击导致多次提交')
        self.cli('bug', 'B1', '同一问题的补充现象')
        other = self.home / 'other'
        other.mkdir()
        self.assertEqual(self.cli('recall', root=other)['records'], [])
        self.assertEqual(self.cli('recall', module='export')['records'], [])
        self.assertEqual(len(self.cli('recall')['records']), 1)
        self.assertEqual(len(self.cli('history')['records']), 2)
        self.cli('bug', 'B2', 'token' + '=example', code=2)

    def break_price(self):
        path = self.source / 'pricing.py'
        original = path.read_text()
        path.write_text(original.replace('return n * 100', 'return n * 100 + (1 if n == 99 else 0)'))
        return path, original

    def test_failure_fix_recurrence(self):
        path, original = self.break_price()
        first = self.cli(*self.run_args, code=1)
        self.assertIn(['business:ninety-nine-items', 'FAILED'], first['events'])
        self.assertEqual(self.cli(*self.run_args, code=1)['events'], [])
        path.write_text(original)
        self.assertIn(['business:ninety-nine-items', 'RETESTED'], self.cli(*self.run_args)['events'])
        self.break_price()
        self.assertIn(['business:ninety-nine-items', 'REOPENED'], self.cli(*self.run_args, code=1)['events'])
        history = self.cli('history')['records']
        self.assertEqual(len(history), 19)
        for topic in ('business:large-quantity', 'business:exact-cents', 'business:save-once',
                      'regression:preview-read-only', 'regression:rejected-save-no-write'):
            self.assertEqual([r['state'] for r in history if r['topic'] == topic], ['SEEN'])

    def test_recovery_is_per_case(self):
        path, original = self.break_price()
        self.cli(*self.run_args, code=1)
        path.write_text(original.replace('type(n) is not int', 'not isinstance(n, int)'))
        middle = self.cli(*self.run_args, code=1)
        self.assertIn(['business:ninety-nine-items', 'RETESTED'], middle['events'])
        self.break_price()
        self.assertIn(['business:ninety-nine-items', 'REOPENED'], self.cli(*self.run_args, code=1)['events'])

    def test_changed_harness_cannot_clear_failure(self):
        path, original = self.break_price()
        self.cli(*self.run_args, code=1)
        path.write_text(original)
        self.adapter.write_text(self.adapter.read_text() + '\n')
        result = self.cli(*self.run_args, code=2)
        self.assertTrue(result['unresolved'])
        self.assertEqual(result['events'], [])

    def test_removed_case_stays_visible(self):
        self.cli(*self.run_args)
        policy = json.loads(self.policy.read_text())
        policy['cases']['business'].remove('ninety-nine-items')
        self.policy.write_text(json.dumps(policy))
        self.adapter.write_text(self.adapter.read_text().replace(", 'ninety-nine-items': correct(99)", ''))
        result = self.cli(*self.run_args, code=2)
        self.assertEqual(result['missingHistoricalCases'], ['business:ninety-nine-items'])

    def test_scope_binding_survives_rename(self):
        path, original = self.break_price()
        self.cli(*self.run_args, code=1)
        before = self.cli('history')
        path.write_text(original)
        renamed = self.cli(*self.run_args, module='renamed', code=2)
        self.assertIn('SCOPE_CONFLICT', renamed['reasons'])
        self.assertEqual(self.cli('history', module='renamed')['records'], [])
        alias = self.root / 'SHOP'
        if alias.exists() and alias.samefile(self.source):
            result = self.cli('run', alias, *self.run_args[2:], module='renamed', code=2)
            self.assertIn('SCOPE_CONFLICT', result['reasons'])
        other = self.root / 'other'
        shutil.copytree(self.source, other)
        args = ['run', other, *self.run_args[2:]]
        self.assertIn('SCOPE_CONFLICT', self.cli(*args, code=2)['reasons'])
        self.assertEqual(self.cli(*args, module='other')['status'], 'LOCAL_PASS')
        self.assertEqual(self.cli('history'), before)
        self.assertIn(['business:ninety-nine-items', 'RETESTED'], self.cli(*self.run_args)['events'])

    def test_changed_adapter_never_runs_or_replaces_history(self):
        self.cli(*self.run_args)
        saved = self.cli('history')
        moved = self.root / 'relocated.py'
        shutil.copyfile(self.adapter, moved)
        relocated = self.cli(*self.run_args[:-1], moved, code=2)
        self.assertEqual(relocated['reasons'], ['HARNESS_CHANGED'])
        marker = self.root / 'unexpected'
        self.adapter.write_text('from pathlib import Path\nPath("unexpected").touch()\n')
        result = self.cli(*self.run_args, code=2)
        self.assertEqual(result['reasons'], ['HARNESS_CHANGED'])
        self.assertFalse(marker.exists())
        self.assertEqual(saved, self.cli('history'))

    def test_weaker_architecture_policy_is_not_learned(self):
        self.cli(*self.run_args)
        policy = json.loads(self.policy.read_text())
        policy['architecture']['rules'].clear()
        policy['writers'].clear()
        self.policy.write_text(json.dumps(policy))
        self.assertEqual(self.cli(*self.run_args, code=2)['reasons'], ['HARNESS_CHANGED'])

    def test_corrupt_store_is_not_silently_reset(self):
        self.cli('bug', 'B1', 'duplicate')
        db = next((self.home / '.quality-first').glob('*.sqlite3'))
        db.write_bytes(b'broken')
        self.cli('bug', 'B2', 'missing', code=2)
        self.assertEqual(db.read_bytes(), b'broken')
