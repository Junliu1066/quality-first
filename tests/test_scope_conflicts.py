import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import test_drift
import test_independent_receipt as replay

with patch.object(sys, 'path', [str(replay.ROOT / 'skills/quality-first/scripts'), *sys.path]):
    from privacy import classify


class ScopeConflicts(unittest.TestCase):
    def test_confirmed_path_blocks_despite_unrelated_gap(self):
        after = test_drift.facts('b', 'db')
        del after['graph']['job']
        for routes, status in [((), 'NEW_VIOLATION'), (('db',), 'EXISTING_VIOLATION')]:
            with self.subTest(status=status):
                report = test_drift.DriftTest().compare(test_drift.facts('a', *routes), after, 1)
                self.assertEqual(report['status'], status)
                self.assertEqual(report['gaps'], ['SCOPE_SHRANK_OR_UNMAPPED_RENAME'])
                self.assertEqual(report['witnesses'][0]['path'], ['ui', 'db'])
                self.assertNotIn('removed', report)

    def test_success_cannot_contradict_candidate_failure(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        demo = replay.proof_demo
        overfix = demo.ONCE.replace(':member = 1', '1 = 0')
        for sql, expected in [(demo.ONCE, 'UNVERIFIED'), (overfix, 'BLOCK')]:
            with self.subTest(expected=expected):
                code, observation = demo.run(path, demo.INSERT, sql)
                self.assertEqual(code, int(expected == 'BLOCK'))
                spec = json.loads((path / 'plan.json').read_bytes())
                subject = spec['candidate']
                common = dict(subject=subject, revision='1')
                review = dict(kind='review', author='writer', reviewer='other', expect={'kept': 3})
                record = dict(subject=subject, reviewer='other', evidence='f'*64, observed={'kept': 3})
                plan = dict(common, rules={'ORDER-1': dict(kind='proof', plan=spec), 'review': review})
                observation.update(status='DISCRIMINATES', candidateFailed=True)
                bundle = dict(common, records={'ORDER-1': observation, 'review': record})
                self.assertEqual(replay.evaluate(plan, bundle, subject)['status'], expected)

    def test_fixture_source_and_real_address_are_distinct(self):
        source = Path(__file__).with_name('test_v11_outcome.py').read_text()
        self.assertIn('EMAIL', classify(source + '\n' + 'n' + '@' + 'example.org'))
        self.assertNotIn('EMAIL', classify(source))
