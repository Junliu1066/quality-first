"""Exercise the public report, not the heuristic in isolation."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / 'skills/quality-first/pr/assess.py'


class Outcome(unittest.TestCase):
    def inspect(self, files, code=0, text=False):
        with tempfile.TemporaryDirectory() as tmp:
            for path, source in files.items():
                (Path(tmp)/path).write_text(source)
            args = [sys.executable, '-IB', CLI, 'checkup', tmp]
            run = subprocess.run(args if text else args + ['--json'], capture_output=True, text=True, timeout=10)
            self.assertEqual(run.returncode, code, run.stdout[:250] + run.stderr)
            self.assertNotIn('private_marker', run.stdout)
            return run.stdout if text else json.loads(run.stdout)

    def test_tests_do_not_stand_in_for_implementation(self):
        files = {'test_private_marker.py': 'def test_send(): assert send()'}
        data = self.inspect(files, 2)
        self.assertEqual(data['gaps'], ['NO_PRODUCTION_CODE'])
        self.assertEqual(data['inventory'], dict(discovered=1, analyzed=1, testsOnly=1, candidates=0, unknown=0))
        self.assertIn('不能评价业务行为', self.inspect(files, 2, text=True))
        files['send.py'] = 'def send(): return True'
        self.assertEqual(self.inspect(files)['inventory']['candidates'], 1)

    def test_unreadable_and_empty_modules_do_not_fill_the_gap(self):
        files = {'test_send.py': 'def test_send(): assert send()', '__init__.py': '# package',
                 'private_marker.py': 'def broken(', 'notes.md': 'overview'}
        data = self.inspect(files, 2)
        self.assertIn('PARSE_FAILED', data['gaps'])
        self.assertIn('NO_PRODUCTION_CODE', data['gaps'])
        self.assertEqual(data['inventory'], dict(discovered=4, analyzed=2, testsOnly=1, candidates=0, unknown=3))

    def test_mixed_module_keeps_implementation_and_evidence(self):
        data = self.inspect({'test_send.py': 'def test_send(): assert send()\ndef send(): return retry()'})
        self.assertEqual([e['code'] for e in data['evidence']], ['RECOVERY'])
        self.assertEqual(data.get('inventory', {}).get('candidates'), 1)

    def test_fixture_scaffolding_is_not_implementation(self):
        for source in ['AMOUNT=42\ndef test_fee(): assert fee()==AMOUNT',
                       'class TestFee:\n def setUp(self): self.n=42\n def test_fee(self): assert fee()==self.n']:
            with self.subTest(source=source):
                data = self.inspect({'test_fee.py': source}, 2)
                self.assertIn('NO_PRODUCTION_CODE', data['gaps'])
                self.assertEqual(data['inventory']['candidates'], 0)
                self.assertEqual(data['inventory']['unknown'], 1)

    def test_fixture_provider_cannot_supply_missing_business_code(self):
        fixture = ('import pytest\n' '@pytest.fixture(scope="module")\ndef amount(): return 42\n')
        test = 'def test_fee(amount): assert amount == 42'
        for files in [{'test_fee.py': fixture + test}, {'conftest.py': fixture, 'test_fee.py': test}]:
            with self.subTest(paths=list(files)):
                self.assertIn('NO_PRODUCTION_CODE', self.inspect(files, 2)['gaps'])
                self.assertEqual(self.inspect({**files, 'fee.py': 'def fee(): return 42'})['inventory']['candidates'], 1)

    def test_same_guard_sets_and_rejects(self):
        data = self.inspect({'private_marker.py': 'def send(item, refused):\n if item.blocked: return False\n'
                             ' if refused: item.blocked = True\n return not refused'})
        self.assertEqual([q['topic'] for q in data['questions']], ['recovery'])
        self.assertEqual({e['line'] for e in data['evidence'] if e.get('recoveryReason')}, {2, 3})
        self.assertFalse(data['blocks'])

    def test_independent_signals_remain_visible_without_a_verdict(self):
        files = {'private_marker.py': 'def parse(x):\n try: return int(x)\n except ValueError: return 0\n'
                 'def hours(timeout): return timeout / 3600'}
        data = self.inspect(files)
        self.assertEqual({e['code'] for e in data['evidence']}, {'TIME_BOUND', 'FAILURE_GUARD'})
        self.assertFalse(data['questions'])
        self.assertIn('尚未形成', self.inspect(files, text=True))

    def test_weak_is_not_empty(self):
        self.assertIn('尚未形成', self.inspect({'a.py': 'retry()'}, text=True))
        self.assertIn('未提取', self.inspect({'a.py': 'def add(a,b): return a+b'}, text=True))

    def test_recovery_summary_contrasts(self):
        writer = 'def hold(item): item.blocked = True\n'
        reader = 'def send(item): return not item.blocked\n'
        convert = 'def parse(x):\n try: return int(x)\n except ValueError: return 0\n'
        cases = [({'a.py': writer + reader}, True), ({'a.py': writer, 'b.py': reader}, True),
                 ({'a.py': 'loop.call_later(30, retry)'}, True),
                 ({'a.py': 'def send(item, refused):\n if item.blocked: return False\n'
                           ' if refused: item.blocked = True\n return not refused'}, True),
                 ({'a.py': convert}, False), ({'a.py': 'label = "failure"'}, False),
                 ({'a.py': convert + 'def hours(timeout): return timeout / 3600'}, False),
                 ({'a.py': '# if item.blocked: retry()'}, False)]
        for index, (files, expected) in enumerate(cases):
            with self.subTest(index=index):
                report = self.inspect(files)
                self.assertEqual(any(q['topic'] == 'recovery' for q in report['questions']), expected)
                self.assertFalse(report['executed'] or report['authorized'])
