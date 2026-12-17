import argparse
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/quality-first/scripts'))
import benchmark as b  # noqa: E402


class ReferenceTest(unittest.TestCase):
    def setUp(self):
        self.cards = b.catalog()
        self.ref = self.cards[0]
        self.entry = b.template(self.ref, argparse.Namespace(
            target=self.ref['source'], goal='限速', preserve='拒绝不扣减', decision='v1'))
        self.policy = {'rules': [{'from': 'ui', 'to': 'db', 'via': 'app'}],
                       'owners': {'state': 'app'}, 'noCycles': True}

    def compare(self):
        return b.compare(self.ref, self.entry, b.PINNED, 'v1')

    def test_sources(self):
        self.assertEqual(len({c['repo'] for c in self.cards}), 15)
        for c in self.cards:
            prefix = 'https://github.com/' + c['repo']
            for field in ('source', 'test'):
                self.assertTrue(c[field].startswith(prefix + '/blob/' + c['sha'] + '/'))
                self.assertRegex(c[field], r'#L[1-9][0-9]*$')
            self.assertRegex(c['change'], r'/commit/[0-9a-f]{40}$')
            self.assertNotEqual(c['source'], c['test'])

    def test_catalog_drift(self):
        with tempfile.TemporaryDirectory() as base:
            path = Path(base) / 'changed.json'
            path.write_bytes(b.CATALOG.read_bytes() + b' ')
            with self.assertRaises(ValueError):
                b.catalog(path)

    def test_brand_does_not_override_conflict(self):
        self.assertEqual(self.compare()[0], 2)
        self.entry['axes']['boundary'] = {'status': 'conflict', 'evidence': 'UI writes storage'}
        self.assertEqual(self.compare()[1]['status'], 'REJECT')

    def test_no_self_approval(self):
        for key in self.entry['axes']:
            self.entry['axes'][key] = {'status': 'match', 'evidence': 'review note: ' + key}
        self.assertEqual(self.compare()[1]['status'], 'READY_FOR_REVIEW')
        self.ref = dict(self.ref, license='NOASSERTION')
        self.assertEqual(self.compare()[0], 2)
        self.entry['approved'] = True
        with self.assertRaises(ValueError):
            self.compare()

    def test_stale_scope(self):
        for field in ('decision', 'baseline', 'topic', 'stack', 'target', 'id'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                b.compare(self.ref, dict(self.entry, **{field: 'changed'}), b.PINNED, 'v1')

    def facts(self, subject, paths, writers=('app',)):
        return dict(subject=subject * 40, complete=True, writes={'state': list(writers)},
                    graph={'ui': ['app', *paths], 'app': ['db'], 'db': [], 'a': ['db'], 'b': ['db']})

    def diff(self, before, after):
        return b.delta(self.policy, before, after, 'a' * 40, 'b' * 40)

    def test_equal_count_cannot_mask_new_edge(self):
        code, report = self.diff(self.facts('a', ['a']), self.facts('b', ['b']))
        self.assertEqual(code, 1)
        self.assertIn(('path', 1, 'ui', 'b'), report['introduced'])
        self.assertIn(('path', 1, 'ui', 'a'), report['removed'])

    def test_second_path_and_writer(self):
        _, report = self.diff(self.facts('a', ['a']), self.facts('b', ['a', 'b'], ['app', 'ui']))
        self.assertIn(('path', 1, 'ui', 'b'), report['introduced'])
        self.assertIn(('writer', 'state', 'ui'), report['introduced'])

    def test_existing_cycle_and_fix(self):
        old, new = self.facts('a', []), self.facts('b', [])
        old['graph']['db'] = ['app']
        new['graph']['db'] = ['app']
        self.assertEqual(self.diff(old, new)[1]['status'], 'EXISTING_VIOLATION')
        new['graph']['db'] = []
        self.assertEqual(self.diff(old, new)[0], 0)
        with self.assertRaises(ValueError):
            self.diff(old, dict(new, complete=False))
