"""Inspect receipts, not the demonstrator's self-assessment."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'resilience_demo.py'


class ResilienceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        result = subprocess.run([sys.executable, '-IB', SCRIPT], capture_output=True, timeout=10)
        if result.returncode:
            raise AssertionError(result.stderr)
        cls.report = json.loads(result.stdout)

    def test_repeated_fresh_controls(self):
        self.assertIs(self.report['synthetic'], True)
        self.assertIs(self.report['authorized'], False)
        self.assertTrue(self.report['untested'])
        first, second = self.report['rounds']
        self.assertEqual(list(first), ['QF-01', 'QF-02', 'QF-03', 'QF-04'])
        self.assertEqual(list(second), list(reversed(first)))
        self.assertEqual(first, second)
        for cases in first.values():
            self.assertFalse(cases['fixed']['violations'])
            self.assertTrue(cases['broken']['violations'])
            self.assertTrue(cases['overcorrected']['violations'])

    def test_unknown_is_bounded_not_global(self):
        cases = self.report['rounds'][0]['QF-01']
        self.assertEqual(cases['fixed']['received'], ['independent', 'outside'])
        self.assertEqual(cases['fixed']['alerts'], [8])
        self.assertNotIn('independent', cases['broken']['received'])
        self.assertIn('uncertain', cases['overcorrected']['received'])

    def test_idle_wake_and_manual_handoff(self):
        cases = self.report['rounds'][0]['QF-02']
        fixed = cases['fixed']
        self.assertEqual(fixed['idle'], {'jobs': 0, 'alerts': [8], 'charges': 0})
        self.assertEqual(fixed['checks'], [['manual', False], ['manual', True], ['timer', True]])
        self.assertEqual(fixed['received'], ['after-manual', 'after-timer'])
        self.assertEqual(cases['broken']['idle']['alerts'], [])
        self.assertGreater(cases['overcorrected']['idle']['charges'], 0)
        self.assertEqual(fixed['before_due'], 0)
        self.assertEqual(fixed['manual_unapproved'], 0)

    def test_stale_success_and_reopen(self):
        cases = self.report['rounds'][0]['QF-03']
        self.assertEqual(cases['fixed']['held'], [True, True, True, True, False])
        self.assertEqual(cases['fixed']['received'], ['before', 'old-session', 'outside'])
        self.assertFalse(cases['broken']['held'][0])
        self.assertNotIn('old-session', cases['overcorrected']['received'])
        self.assertEqual(cases['fixed']['readback'], {'desk': ['B', 2]})

    def test_shared_and_unknown_delivery(self):
        cases = self.report['rounds'][0]['QF-04']
        self.assertEqual(cases['fixed']['received'], ['lost-ack', 'outside', 'new-job'])
        self.assertEqual(cases['fixed']['unconfirmed'], ['lost-ack'])
        self.assertIn('alternate', cases['broken']['received'])
        self.assertEqual(cases['overcorrected']['received'].count('lost-ack'), 2)

    def test_missing_rule_or_wrong_receipt_fails_closed(self):
        for mutation in ("del rules['QF-01']['alerts']", "rules['QF-01']['alerts'] = [99]"):
            code = ("import runpy, sys; demo = runpy.run_path(sys.argv[1]); "
                    "rules = demo['EXPECTED']; " + mutation + "; demo['exercise']('QF-01')")
            result = subprocess.run([sys.executable, '-IB', '-c', code, SCRIPT],
                                    capture_output=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b'AssertionError', result.stderr)

    def test_actionable_escalation(self):
        for case, scope, action in [('QF-01', 'unknown', 'trace-scope'), ('QF-02', 'desk', 'manual')]:
            record = self.report['rounds'][0][case]['fixed']['inbox']
            self.assertEqual(record, [dict(to='print-duty', owner='A', scope=scope, due=8, action=action)])

    def test_reopen_rotation_and_rollback(self):
        cases = self.report['persistence']
        self.assertEqual(cases['fixed'], dict(rejected_again=True, rotated=True, preserved=True,
                                             legacy_received=['neighbor'], received=['resumed']))
        self.assertFalse(cases['ignore-generation']['rejected_again'])
        self.assertFalse(cases['ignore-credential']['rotated'])
        self.assertFalse(cases['erase']['preserved'])
        self.assertEqual(cases['skip']['legacy_received'], ['neighbor', 'rollback'])
        self.assertNotIn('resumed', cases['never-clear']['received'])

    def test_new_rejection_with_identical_identity_survives_delayed_success(self):
        queue = runpy.run_path(str(SCRIPT))['Queue']
        for cleared in (False, True):
            with self.subTest(cleared=cleared), TemporaryDirectory() as tmp:
                path = Path(tmp)/'local.json'
                first = queue(path, None)
                first.reject()
                old = first.dispatch('manual', 'desk', permitted=True, answer=True)
                if cleared:
                    first.settle(first.dispatch('manual', 'desk', permitted=True, answer=True))
                    self.assertEqual(json.loads(path.read_bytes()), {})
                another = queue(path, None)
                another.reject()
                new_bytes = path.read_bytes()
                first.settle(old)
                self.assertEqual(path.read_bytes(), new_bytes)
                first.print_job('late')
                self.assertFalse(first.received)
                another.settle(another.dispatch('manual', 'desk', permitted=True, answer=True))
                first.print_job('live')
                self.assertEqual(first.received, ['live'])

    def test_rollback_runs_independently_in_both_orders(self):
        self.assertEqual(self.report['persistence'], self.report['persistenceReverse'])
        self.assertEqual(list(self.report['persistenceReverse']), list(reversed(self.report['persistence'])))
