"""Three independent scorecards: one regression cannot be offset by other wins."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import paired  # noqa: E402


def receipt():
    docs = []
    for letter in 'abc':
        items = [dict(id='private' + str(i), workload=str(i) * 64, phase=phase, highRisk=i == 0,
                      correct=True, falsePositive=False, unsafePass=False, elapsedMs=10, tokens=None, rework=0)
                 for i, phase in enumerate(('first', 'change', 'merge', 'audit'))]
        docs.append(dict(version=letter * 64, conditions='e' * 64, items=items))
    return docs


class Trial(unittest.TestCase):
    def test_lost_high_risk_not_offset(self):
        data = receipt()
        data[2]['items'][0].update(correct=False, unsafePass=True)
        for i in (1, 2):
            data[1]['items'][i]['correct'] = False
        result = paired.trials(data)
        self.assertFalse(result['authorized'])
        self.assertEqual(result['vsPrevious']['gains'], 2)
        self.assertEqual(result['vsPrevious']['losses'], 1)
        self.assertEqual(result['vsPrevious']['highRiskLosses'], 1)
        self.assertEqual(result['arms'][2]['unsafePass'], 1)
        self.assertEqual(result['arms'][2]['phases']['first']['correct'], 0)
        self.assertNotIn('private', str(result))

    def test_cost_only_on_matched_observations(self):
        docs = receipt()
        docs[1]['items'][0]['tokens'] = 0
        docs[1]['items'][1]['tokens'] = 7
        docs[2]['items'][0]['tokens'] = 3
        docs[2]['items'][3]['tokens'] = 90
        result = paired.trials(docs)
        self.assertEqual(result['vsPrevious']['cost']['tokens'], {'pairs': 1, 'delta': 3})
        self.assertEqual(result['vsNative']['cost']['tokens'], {'pairs': 0, 'delta': None})
        self.assertIsNone(result['arms'][2]['tokens'])
        self.assertEqual(result['arms'][2]['elapsedMs'], 40)

    def test_fail_closed(self):
        for field, bad in [('workload', 'c' * 64), ('phase', 'audit'), ('tokens', True), ('rework', -1),
                           ('correct', 1), ('highRisk', False), ('unsafePass', True), ('id', 'private1')]:
            docs = receipt()
            docs[2]['items'][0][field] = bad
            with self.subTest(field=field), self.assertRaises(ValueError):
                paired.trials(docs)
        docs = receipt()
        docs[2]['items'].pop()
        with self.assertRaises(ValueError):
            paired.trials(docs)
        with self.assertRaises(ValueError):
            paired.trials([docs[0]] * 3)

    def test_external_pin(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'private.json'
            path.write_text(json.dumps({'arms': receipt()}))
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            cmd = [sys.executable, '-IB', ROOT / 'paired.py', '--trials', path, '--trials-sha256', sha]
            for expected in (0, 2):
                p = subprocess.run(cmd, capture_output=True, timeout=10)
                self.assertEqual(p.returncode, expected, p.stderr)
                self.assertNotIn(b'private', p.stdout)
                self.assertFalse(json.loads(p.stdout)['complete'])
                path.write_bytes(path.read_bytes() + b' ')
