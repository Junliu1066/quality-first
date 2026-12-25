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
    from gateway import audit, template
    from evolution import replay


class EvidenceRegressions(unittest.TestCase):
    def test_old_proof_does_not_prove_a_changed_input(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        _, observation = proof_demo.run(root, proof_demo.INSERT, proof_demo.ONCE)
        original = (root/'plan.json').read_text()
        plan = json.loads(original)
        subject = plan['candidate']
        common = dict(subject=subject, revision='R1')
        plan['cases']['retry']['input']['cents'] = 999
        rules = {'ORDER-1': dict(kind='proof', plan=plan, planText=json.dumps(plan)),
                 'peer': dict(kind='review', author='A', reviewer='B', expect=dict(writes=1))}
        records = {'ORDER-1': observation, 'peer': dict(subject=subject, reviewer='B', evidence='b'*64, observed=dict(writes=1))}
        self.assertEqual(evaluate(dict(common, rules=rules), dict(common, records=records), subject)['status'], 'UNVERIFIED')

    def test_stale_block_not_applied_to_another_plan(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        _, observation = proof_demo.run(root, proof_demo.INSERT, proof_demo.ONCE.replace(':member = 1', '1 = 0'))
        plan = json.loads((root/'plan.json').read_text())
        subject = plan['candidate']
        common = dict(subject=subject, revision='R1')
        rules = {'ORDER-1': dict(kind='proof', plan=plan)}
        records = {'ORDER-1': observation}
        observation['runs'].pop()
        self.assertEqual(evaluate(dict(common, rules=rules), dict(common, records=records), subject)['status'], 'BLOCK')
        observation['status'] = 'DISCRIMINATES'
        self.assertEqual(evaluate(dict(common, rules=rules), dict(common, records=records), subject)['status'], 'BLOCK')
        observation['status'] = 'BLOCK'
        plan['cases']['retry']['input']['cents'] = 999
        self.assertEqual(evaluate(dict(common, rules=rules), dict(common, records=records), subject)['status'], 'UNVERIFIED')

    def test_illegal_amount_type_cannot_hide_a_second_write(self):
        subject = 'a'*64
        common = dict(subject=subject, revision='R1')
        plan = dict(common, rules=dict(B01=dict(kind='check', expect=dict(credits=1, deniedWrites=0))))
        record = dict(subject=subject, observed=dict(credits=2, deniedWrites=0.0))
        result = evaluate(plan, dict(common, records=dict(B01=record)), subject)
        self.assertIn('B01:credits', result['blocks'])
        self.assertTrue(result['gaps'])

    def test_missing_round_cannot_hide_disabled_auth(self):
        plan = dict(subject='a'*64, source='expectation', expected=template())
        trace = dict(subject='a'*64, source='receiver', runs=[
            dict(initial='one', observed={'auth': {'target': 1}}), dict(initial='two')])
        result = audit(plan, trace, 'a'*64)
        self.assertEqual(result['status'], 'BLOCK')
        self.assertTrue(result['gaps'])

    def test_retirement_survives_proposal_and_rollback(self):
        sources = dict(spec='1'*64)
        events = [dict(action='retire', version='v1', approval='a'*64),
                  dict(action='propose', version='v2', reason='miss')]
        book = dict(scope='P', rules=dict(B01=dict(base='v1', events=events, sources=sources)))
        current = dict(scope='P', sources=sources)
        self.assertIsNone(replay(book, current)['rules']['B01']['selected'])
        events.extend([dict(action='compare', before='v1', after='v2',
                            expected=dict(A='critical', B='normal', C='unknown'),
                            old=dict(A='clear', B='clear', C='gap'), new=dict(A='block', B='clear', C='gap')),
                       dict(action='activate', version='v2', approval='b'*64),
                       dict(action='rollback', version='v2', approval='c'*64)])
        self.assertIsNone(replay(book, current)['rules']['B01']['selected'])

    def test_recheck_survives_rollback(self):
        sources = dict(spec='1'*64)
        events = [dict(action='recheck', version='v1', approval='a'*64),
                  dict(action='propose', version='v2', reason='miss'),
                  dict(action='compare', before='v1', after='v2',
                       expected=dict(A='critical', B='normal', C='unknown'),
                       old=dict(A='clear', B='clear', C='gap'), new=dict(A='block', B='clear', C='gap')),
                  dict(action='activate', version='v2', approval='b'*64),
                  dict(action='rollback', version='v2', approval='c'*64)]
        book = dict(scope='P', rules=dict(B01=dict(base='v1', events=events, sources=sources)))
        self.assertEqual(replay(book, dict(scope='P', sources=sources))['rules']['B01']['state'], 'recheck')
