import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT), str(ROOT/'skills/quality-first/scripts'), *sys.path]):
    import proof_demo
    from verdict import evaluate


class IndependentReceipt(unittest.TestCase):
    def test_real_sqlite_replay_rejects_overfix_false_summary_and_missing_run(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for sql, status in [(proof_demo.ONCE, 'IN_SCOPE_ONLY'),
                            (proof_demo.ONCE.replace(':member = 1', '1 = 0'), 'BLOCK')]:
            code, observation = proof_demo.run(path, proof_demo.INSERT, sql)
            self.assertEqual(code, int(status == 'BLOCK'))
            spec = json.loads((path/'plan.json').read_text())
            common = dict(subject=spec['candidate'], revision='1')
            rules = {'ORDER-1': dict(kind='proof', plan=spec)}
            plan = dict(common, rules=rules)
            bundle = dict(common, records={'ORDER-1': observation})

            def check():
                return evaluate(plan, bundle, spec['candidate'])['status']

            self.assertEqual(check(), 'BLOCK' if code else 'UNVERIFIED')
            rules['review'] = dict(kind='review', author='writer', reviewer='other', expect={'kept': 3})
            bundle['records']['review'] = dict(subject=spec['candidate'], reviewer='other',
                                               evidence='f'*64, observed={'kept': 3})
            self.assertEqual(check(), status)
            observation['status'] = 'DISCRIMINATES'
            for row in observation['runs']:
                row['differences'] = []
            self.assertEqual(check(), status)
            observation['runs'].pop()
            self.assertNotEqual(check(), 'IN_SCOPE_ONLY')
