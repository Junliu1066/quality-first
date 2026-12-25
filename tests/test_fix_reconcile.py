import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts/reconcile.py'


class Comparison(unittest.TestCase):
    def setUp(self):
        self.plan = dict(subject='a'*64, mode='each', source='contract', expected={'C': [7, 7], 'D': [5]})
        self.trace = dict(subject='a'*64, source='observer', observed={'D': [5], 'C': [7, 0]})

    def run_check(self, code, claim=None, *, stale=False, corrupt=False):
        with tempfile.TemporaryDirectory() as home:
            args = [sys.executable, '-IB', CLI]
            for name, obj in [('plan', self.plan), ('trace', self.trace)]:
                path = Path(home) / name
                raw = json.dumps(obj).encode()
                if corrupt and name == 'trace':
                    raw = b'{"source":"other",'+raw[1:]
                path.write_bytes(raw)
                args.extend([path, 'b'*64 if stale else hashlib.sha256(raw).hexdigest()])
            if claim is not None:
                args.append('--check-claims')
            p = subprocess.run(args, input=json.dumps(claim).encode(), capture_output=True, timeout=10)
            self.assertEqual(p.returncode, code, p.stderr)
            result = json.loads(p.stdout)
            self.assertIs(result['authorized'], False)
            return result

    def test_cannot_substitute_contract_for_actual(self):
        result = self.run_check(1, {'C': ['ok', 7, 'equal'], 'D': ['ok', 5, 'equal']})
        self.assertEqual(result['rows'][0], {'case': 1, 'step': 2, 'status': 'bug', 'reason': 'different'})
        self.assertEqual(result['conflicts'], [1])

    def test_contradictory_reason_or_value_never_matches(self):
        self.trace['observed']['C'][1] = 7
        for claim in (['ok', 7, 'different'], ['bug', 7, 'equal'], ['ok', 0, 'equal'], ['ok', 7, 'private-text']):
            result = self.run_check(2, {'C': claim, 'D': ['ok', 5, 'equal']})
            self.assertEqual(result['conflicts'], [1])
            self.assertNotIn('private-text', str(result))

    def test_final_is_explicit_and_boolean_is_not_integer(self):
        self.plan['expected']['C'] = [1, 0]
        self.run_check(1)
        self.plan['mode'] = 'final'
        self.run_check(0, {'C': ['ok', 0, 'equal'], 'D': ['ok', 5, 'equal']})
        self.trace['observed']['C'][-1] = False
        self.run_check(1)

    def test_bad_evidence_never_compares(self):
        self.run_check(2, corrupt=True)
        self.run_check(2, stale=True)
        original = self.trace
        for change in [dict(source='contract'), dict(subject='b'*64), dict(observed={'C': [7], 'D': [5]}),
                       dict(observed={'C': [7, 0]}), dict(observed={'C': [7, 0], 'D': [5], 'E': [0]})]:
            self.trace = original | change
            self.run_check(2)
