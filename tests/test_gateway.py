from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1]/'skills/quality-first/scripts'), *sys.path]):
    from gateway import audit, template


class Gateway(unittest.TestCase):
    def setUp(self):
        self.subject = '1'*64
        self.plan = dict(subject=self.subject, source='policy', expected=template())
        samples = dict(provider='B', tenant='B', shared='', unknown='', telemetry='AB', auth='B',
                       saturation='B', idle='!', late='B', resume='AB', lost_ack='AB')
        runs = []
        for initial in ('clean-1', 'clean-2'):
            observations = {case: dict(target=events.count('A'), neighbor=events.count('B'),
                                       notices=events.count('!'), billed=len(events.strip('!')), leakedSlots=0)
                            for case, events in samples.items()}
            runs.append(dict(initial=initial, observed=observations))
        self.trace = dict(subject=self.subject, source='receiver', runs=runs)

    def test_both_failure_directions_and_no_traffic(self):
        self.assertEqual(audit(self.plan, self.trace, self.subject)['status'], 'OBSERVED_MATCH')
        actual = self.trace['runs'][1]['observed']
        errors = dict(provider=('neighbor', 0), tenant=('neighbor', 0), shared=('target', 1),
                      unknown=('neighbor', 1), telemetry=('target', 0), auth=('target', 1),
                      saturation=('leakedSlots', 1), idle=('notices', 0), late=('target', 1),
                      resume=('target', 0), lost_ack=('billed', 3))
        for key, (metric, wrong) in errors.items():
            with self.subTest(case=key), patch.dict(actual[key], {metric: wrong}):
                result = audit(self.plan, self.trace, self.subject)
                self.assertEqual(result['status'], 'BLOCK')
                self.assertEqual(result['differences'], [f'2:{key}:{metric}'])

    def test_gap_does_not_hide_failure_or_same_source(self):
        del self.trace['runs'][0]['observed']['resume']
        self.assertEqual(audit(self.plan, self.trace, self.subject)['status'], 'UNVERIFIED')
        self.trace['runs'][1]['observed']['auth']['target'] = False
        self.assertEqual(audit(self.plan, self.trace, self.subject)['status'], 'BLOCK')
        self.trace['source'] = 'policy'
        with self.assertRaises(ValueError):
            audit(self.plan, self.trace, self.subject)
