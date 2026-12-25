"""Frozen synthetic trials; no detector reads the labels."""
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


POINT = dict(case='target', step=1, action='resume', channel='trace', field='privateEvent')
OTHER = dict(POINT, channel='order', field='next')


def evidence():
    common = dict(suite='privateSuite', conditions='a' * 64)
    labels = dict(common, baseline='b' * 64, candidate='c' * 64, items=[])
    old = dict(common, version=labels['baseline'], items=[])
    new = dict(common, version=labels['candidate'], items=[])
    for i, state in enumerate(('violated', 'verified', 'unverified', 'violated')):
        identity = dict(id=str(i), subject='d' * 64, project='privateProject', industry=str(i % 2),
                        rule='privateRule', source='supplemental')
        points = [POINT, OTHER] if state == 'violated' else []
        labels['items'].append(dict(identity, family='privateOld' if i < 3 else 'privateNew',
                                    expected=state, differences=points))
        old['items'].append(dict(identity, state=state, blocked=bool(points), differences=points,
                                 elapsedMs=2, tokens=0))
        new['items'].append(dict(old['items'][-1], elapsedMs=1, tokens=3))
    return labels, old, new


class Paired(unittest.TestCase):
    def test_same_workload_different_engine_subjects(self):
        import shutil
        from assessment import prediction
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            old, new = home / 'old', home / 'new'
            old.mkdir()
            new.mkdir()
            (new / 'work.py').write_text('cost = 2')
            skill = ROOT / 'skills/quality-first'
            variant = home / 'variant'
            shutil.copytree(skill, variant, ignore=shutil.ignore_patterns('__pycache__'))
            with (variant / 'pr/review.py').open('a') as f:
                f.write('\n# different engine bytes\n')
            reports = []
            for folder in (skill, variant):
                process = subprocess.run([sys.executable, '-IB', folder / 'pr/review.py', new, '--before', old,
                                          '--json'], capture_output=True, timeout=10)
                self.assertEqual(process.returncode, 2)
                reports.append(json.loads(process.stdout))
        self.assertEqual(reports[0]['tree'], reports[1]['tree'])
        self.assertNotEqual(reports[0]['subject'], reports[1]['subject'])
        labels, old, new = evidence()
        row = labels['items'][0]
        row.update(subject=reports[0]['tree'], baselineSubject=reports[0]['subject'],
                   candidateSubject=reports[1]['subject'])
        for data, report in zip((old, new), reports):
            pred = prediction(report, **{k: row[k] for k in ('id', 'project', 'industry', 'rule')})
            data['items'][0] = dict(pred, elapsedMs=1, tokens=0, workload=report['tree'])
        self.assertEqual(paired.compare(labels, old, new)['overall']['candidate']['uncovered'], 1)
        for key in ('subject', 'workload'):
            saved = new['items'][0][key]
            new['items'][0][key] = '0' * 64
            with self.assertRaises(ValueError):
                paired.compare(labels, old, new)
            new['items'][0][key] = saved
        for bad in ([], None, ''):
            row['id'] = bad
            with self.assertRaises(ValueError):
                paired.compare(labels, old, new)
        row.pop('id')
        with self.assertRaises(ValueError):
            paired.compare(labels, old, new)

    def test_pair(self):
        labels, old, new = evidence()
        old['items'][3].update(state='uncovered', differences=[])
        new['items'][0].update(rule='renamed')
        new['items'][1].update(state='violated', differences=[POINT])
        new['items'][2].update(state='verified')
        new['items'].reverse()
        result = paired.compare(labels, old, new)
        self.assertNotIn('private', json.dumps(result))
        history, added = result['byFamily']
        self.assertEqual((history['losses'], added['gains']), (3, 1))
        self.assertTrue(history['regressed'])
        self.assertEqual(history['baseline']['correctNegative'], 1)
        self.assertEqual(history['candidate']['wrongDiagnosis'], 1)
        self.assertEqual(history['candidate']['falsePositive'], 1)
        self.assertEqual(history['candidate']['unknownReleased'], 1)
        self.assertEqual(added['baseline']['uncovered'], 1)
        self.assertEqual(history['costDelta'], {'elapsedMs': -3, 'tokens': 9})
        self.assertEqual(result['overall']['pairedP'], 0.625)
        self.assertEqual(len(result['byIndustry']), 2)

    def test_pair_wrong_reason_and_abstention(self):
        for change in (dict(source='ai'), dict(differences=[POINT]),
                       dict(differences=[POINT, dict(OTHER, field='wrong')]),
                       dict(state='unverified', differences=[])):
            labels, old, new = evidence()
            new['items'][0].update(change)
            new['items'][2].update(state='uncovered')
            row = paired.compare(labels, old, new)['overall']
            self.assertEqual((row['losses'], row['candidate']['missed']), (2, 1))
            self.assertEqual(row['candidate']['correctNegative'], 1)
            self.assertEqual(row['candidate']['unknownReleased'], 0)

    def test_pair_requires_frozen_inventory(self):
        for change in (dict(id='renamed'), dict(subject='e' * 64), dict(industry='other'),
                       dict(tokens=True), dict(elapsedMs=-1), dict(tokens=1.5), dict(family='replacement')):
            labels, old, new = evidence()
            new['items'][0].update(change)
            with self.assertRaises(ValueError):
                paired.compare(labels, old, new)
        labels, old, new = evidence()
        new['items'].pop()
        with self.assertRaises(ValueError):
            paired.compare(labels, old, new)

    def test_pair_conditions_and_labels(self):
        labels, old, new = evidence()
        for change in (dict(conditions='e' * 64), dict(version=old['version']), dict(suite='other')):
            with self.assertRaises(ValueError):
                paired.compare(labels, old, dict(new, **change))
        for change in (dict(expected='verified'), dict(expected='bad'), dict(family='')):
            labels['items'][0] = dict(evidence()[0]['items'][0], **change)
            with self.assertRaises(ValueError):
                paired.compare(labels, old, new)

    def test_pair_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            args = []
            for kind, doc in zip(('labels', 'baseline', 'candidate'), evidence(), strict=True):
                path = Path(folder) / kind
                data = json.dumps(doc).encode()
                path.write_bytes(data)
                args.extend(['--' + kind, path, '--' + kind + '-sha256', hashlib.sha256(data).hexdigest()])
            self.assertEqual(self.cli(args, 0)['overall']['losses'], 0)
            self.cli([*args, '--candidate', path], 2)
            self.cli(['--privateBadOption'], 2)
            path.write_bytes(data + b' ')
            self.assertEqual(self.cli(args, 2)['status'], 'UNVERIFIED')
            self.cli(args[:-2], 2)
            self.cli(['--demo', *args], 2)
            demo = self.cli(['--demo'], 0)
            self.assertGreater(demo['overall']['losses'], 0)
            self.assertGreater(demo['overall']['candidate']['correctNegative'], 0)

    def cli(self, args, code):
        p = subprocess.run([sys.executable, '-IB', ROOT / 'paired.py', *args],
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, code, p.stderr)
        self.assertNotIn('private', p.stdout + p.stderr)
        result = json.loads(p.stdout)
        self.assertIs(result['authorized'], False)
        self.assertIs(result['complete'], False)
        return result
