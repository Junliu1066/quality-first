"""Public synthetic trials only; scorer and detector never share a label reader."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import assessment  # noqa: E402


POINT = dict(case='target', step=1, action='apply', channel='state', field='privateField')
ITEM = dict(id='trial', project='privateProject', industry='privateGroup', rule='privateRule',
            subject='a' * 64, source='supplemental', differences=[POINT])
REPORT = dict(ITEM, blocked=True, state='violated')


def document(*items):
    return dict(suite='privateRun', items=list(items))


class Assessment(unittest.TestCase):
    def test_exact_diagnosis(self):
        for change in [dict(rule='other'), dict(differences=[POINT, dict(POINT, step=2)]),
                       *(dict(differences=[dict(POINT, **{key: value})]) for key, value in
                         zip(POINT, ['neighbor', 2, 'undo', 'output', 'count'], strict=True))]:
            with self.subTest(change=change):
                row = assessment.score(document(ITEM), document(dict(REPORT, **change)))['overall']
                self.assertEqual((row['diagnosed'], row['missed'], row['unrelatedBlock']), (0, 1, 1))
                self.assertEqual(row['precision']['value'], 0)

    def test_sources_and_unknowns(self):
        sources = ['native', 'manual', 'ai', 'static', 'supplemental']
        labels = [dict(ITEM, source=name, id=name, project=name) for name in sources]
        reports = [dict(item, state='violated', blocked=True) for item in labels]
        reports[0].update(source='ai')
        reports[1].update(state='unverified', differences=[])
        reports[2].update(state='uncovered', differences=[], blocked=False)
        reports[3].update(state='verified', differences=[], blocked=False)
        result = assessment.score(document(*labels), document(*reversed(reports)))
        self.assertEqual(result['overall']['recall'], dict(numerator=1, denominator=5, value=0.2))
        self.assertEqual(result['overall']['missed'], 4)
        self.assertEqual(result['bySource']['native']['wrongAttribution'], 1)
        self.assertEqual(result['bySource']['manual']['unverified'], 1)
        self.assertEqual(result['bySource']['ai']['uncovered'], 1)
        self.assertEqual(result['bySource']['static']['missed'], 1)
        self.assertEqual(result['bySource']['supplemental']['diagnosed'], 1)
        self.assertIsNone(result['overall']['falsePositiveRate']['value'])
        self.assertEqual(len(result['byProject']), 5)
        self.assertEqual(len(result['byIndustry']), 1)
        self.assertNotIn('private', json.dumps(result))

    def test_integer_counts_for_single_and_empty_groups(self):
        result = assessment.score(document(ITEM), document(REPORT))
        for source in ['supplemental', 'native']:
            row = result['bySource'][source]
            self.assertIs(type(row['diagnosed']), int)
            self.assertIs(type(row['precision']['denominator']), int)
        self.assertEqual(result['bySource']['native']['total'], 0)

    def test_real_review_projection(self):
        import test_behavior
        fixture = test_behavior.Audit()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        metadata = dict(id='first', project='sample', industry='demo', rule=fixture.rule['id'])
        self.assertEqual(assessment.prediction(fixture.prepare(), **metadata)['state'], 'unverified')
        self.assertEqual(assessment.prediction(fixture.exercise(), **metadata)['state'], 'verified')
        (fixture.new / 'panel.py').write_text(test_behavior.GOOD.replace('return fresh', 'return fresh or snapshot'))
        observed = assessment.prediction(fixture.exercise(1), **metadata)
        self.assertEqual(observed['source'], 'supplemental')
        self.assertEqual(observed['differences'], [dict(case='inspect', step=1, action='inspect',
                                                        channel='output', field='value')])

    def test_negative_controls(self):
        labels = [dict(ITEM, id=str(i), differences=[]) for i in range(3)]
        reports = [dict(REPORT, id='0'), dict(labels[1], state='uncovered', blocked=True),
                   dict(labels[2], state='verified', blocked=False)]
        row = assessment.score(document(*labels), document(*reports))['overall']
        self.assertEqual((row['falsePositive'], row['correctNegative'], row['uncovered']), (1, 1, 1))
        self.assertEqual(row['falsePositiveRate']['denominator'], 3)
        self.assertIsNone(row['recall']['value'])

    def test_partial_observation_keeps_failure_but_cannot_score_as_exact(self):
        import test_behavior
        fixture = test_behavior.Audit()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.rule['cases']['inspect']['steps'].append(test_behavior.step(3, 3, 3))
        (fixture.new / 'panel.py').write_text(test_behavior.GOOD.replace('return fresh', 'return fresh or snapshot'))
        fixture.observer.write_text(test_behavior.OBSERVER.replace('events=events', 'events=events[:1]'))
        result = fixture.exercise(1)
        self.assertEqual(result['assessment']['business'], 'violated')
        item = assessment.prediction(result, id='partial', project='sample', industry='demo', rule=fixture.rule['id'])
        self.assertEqual((item['state'], item['differences']), ('unverified', []))

    def test_real_oversized_difference_set_is_not_scored(self):
        import test_behavior
        fixture = test_behavior.Audit()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        steps = fixture.rule['cases']['inspect']['steps']
        steps[0]['expect']['output'].update({f'x{i}': 1 for i in range(100)})
        steps *= 3
        fixture.observer.write_text(test_behavior.OBSERVER.replace("{'value':value}",
                                    "{'value':value, **({f'x{i}':0 for i in range(100)} if args['first']==9 else {})}"))
        result = fixture.exercise(1)
        row = result['business']['rules'][0]
        self.assertEqual((row['differenceCount'], len(row['differences'])), (600, 512))
        self.assertTrue(row['differencesTruncated'])
        item = assessment.prediction(result, id='large', project='sample', industry='demo', rule=fixture.rule['id'])
        self.assertEqual((item['state'], item['differences']), ('unverified', []))

    def test_strict_inventory(self):
        for bad in [document(), document(REPORT, REPORT), document(REPORT, dict(REPORT, id='extra')),
                    dict(document(REPORT), suite='other'), *[document(dict(REPORT, **change)) for change in
                    [dict(id='other'), dict(project='other'), dict(industry='other'), dict(subject='b' * 64),
                     dict(blocked=1), dict(source='unknown'), dict(rule=''), dict(differences=[]),
                     dict(differences=[POINT, POINT]), dict(differences=[dict(POINT, step=True)]),
                     dict(state='verified'), dict(extra='ignored')]]]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                assessment.score(document(ITEM), bad)
        with self.assertRaises(ValueError):
            assessment.score(document(ITEM, ITEM), document(REPORT))

    def test_review_mapping(self):
        identity = {k: ITEM[k] for k in ('id', 'project', 'industry', 'rule')}
        review = dict(status='BLOCK', subject=ITEM['subject'], assessment=dict(business='unknown', execution='failed'))
        self.assertEqual(assessment.prediction(review, **identity), dict(REPORT, state='uncovered', differences=[]))
        rule = dict(id=ITEM['rule'], state='violated', source='contract',
                    differences=[dict(POINT, phase=p) for p in ('candidate', 'repeat')])
        review.update(business=dict(subject=ITEM['subject'], executed=True, rules=[rule]))
        review['assessment']['business'] = 'violated'
        self.assertEqual(assessment.prediction(review, **identity), REPORT)
        rule.update(differences=[dict(POINT, phase='fault')])
        self.assertEqual(assessment.prediction(review, **identity)['state'], 'unverified')
        rule.update(state='verified', differences=[], sensitivity='distinguished', gaps=[])
        review['assessment']['business'] = 'verified'
        self.assertEqual(assessment.prediction(review, **identity)['state'], 'verified')
        review['business']['subject'] = 'b' * 64
        with self.assertRaises(ValueError):
            assessment.prediction(review, **identity)

    def test_truncated_coordinates_cannot_match(self):
        identity = {k: ITEM[k] for k in ('id', 'project', 'industry', 'rule')}
        rule = dict(id=ITEM['rule'], state='violated', source='contract', differencesTruncated=True,
                    differences=[dict(POINT, phase='candidate')])
        review = dict(status='BLOCK', subject=ITEM['subject'], assessment=dict(business='violated'),
                      business=dict(subject=ITEM['subject'], executed=True, rules=[rule]))
        observed = assessment.prediction(review, **identity)
        self.assertEqual(observed, dict(REPORT, state='unverified', differences=[]))
        self.assertEqual(assessment.score(document(ITEM), document(observed))['overall']['diagnosed'], 0)
        rule['differencesTruncated'] = False
        self.assertEqual(assessment.prediction(review, **identity), REPORT)

    def test_mapped_is_not_decidable_coverage(self):
        pending = dict(REPORT, state='unverified', differences=[])
        row = assessment.score(document(ITEM), document(pending))['overall']
        self.assertEqual(row['coverage'], dict(numerator=0, denominator=1, value=0))
        self.assertEqual(row['mapped'], dict(numerator=1, denominator=1, value=1))
        labels = document(ITEM, dict(ITEM, id='2'), dict(ITEM, id='3'), dict(ITEM, id='4'))
        reports = document(pending, dict(pending, id='2', state='uncovered'),
                           dict(pending, id='3', state='verified'), dict(REPORT, id='4'))
        result = assessment.score(labels, reports)
        for group in [result['overall'], result['bySource']['supplemental'],
                      result['byProject'][0], result['byIndustry'][0]]:
            self.assertEqual(group['coverage'], dict(numerator=2, denominator=4, value=0.5))
            self.assertEqual(group['mapped'], dict(numerator=3, denominator=4, value=0.75))
        self.assertIsNone(result['bySource']['native']['mapped']['value'])

    def test_pinned_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            args = []
            for name, item in [('labels', ITEM), ('reports', REPORT)]:
                path = Path(directory) / name
                data = json.dumps(document(item)).encode()
                path.write_bytes(data)
                args.extend(['--' + name, path, '--' + name + '-sha256', hashlib.sha256(data).hexdigest()])
            result = self.cli(args, 0)
            self.assertEqual(result['overall']['diagnosed'], 1)
            for index in [3, 7]:
                self.cli(args[:index] + ['0' * 64] + args[index + 1:], 2)
            data = data.replace(b'"step": 1', b'"step": 2, "step": 1')
            path.write_bytes(data)
            self.cli(args[:-1] + [hashlib.sha256(data).hexdigest()], 2)

    def cli(self, args, expected):
        p = subprocess.run([sys.executable, '-IB', ROOT / 'assessment.py', *args], capture_output=True,
                           text=True, timeout=10)
        self.assertEqual(p.returncode, expected, p.stderr)
        self.assertNotIn('private', p.stdout + p.stderr)
        result = json.loads(p.stdout)
        self.assertIs(result['authorized'], False)
        self.assertIs(result['complete'], False)
        return result

    def test_public_replay(self):
        result = self.cli(['--demo'], 0)
        self.assertTrue(result['demo'])
        for key in ['diagnosed', 'missed', 'falsePositive', 'correctNegative', 'wrongAttribution',
                    'unrelatedBlock', 'unverified', 'uncovered']:
            self.assertGreater(result['overall'][key], 0)
