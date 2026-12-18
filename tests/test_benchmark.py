import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/quality-first/scripts'))
import benchmark as b  # noqa: E402


class ReferenceTest(unittest.TestCase):
    def setUp(self):
        self.proof = {}
        self.cards = b.catalog()
        self.ref = self.cards[0]
        self.entry = b.template(self.ref, argparse.Namespace(
            target=self.ref['source'], goal='限速', preserve='拒绝不扣减', decision='v1'))
        self.policy = {'rules': [{'from': 'ui', 'to': 'db', 'via': 'app'}],
                       'owners': {'state': 'app'}, 'noCycles': True}

    def compare(self):
        return b.compare(self.ref, self.entry, b.PINNED, 'v1', **self.proof)

    def prepare_proof(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.originals = self.root / 'records'
        self.originals.mkdir()
        self.template = self.entry
        scope = {k: v for k, v in self.entry.items() if k != 'axes'}
        for key, label in b.AXES.items():
            record = dict(scope, axis=key, criterion=label, revision=self.ref['sha'],
                          run='run-15', case='quota.' + key, input='quota=0 ' + key,
                          expected={'remaining': 0}, observed={'remaining': 0})
            (self.originals / f'{key}.json').write_text(json.dumps(record), encoding='utf-8')
        report = b.build_index(self.template, self.originals)
        self.entry = report['comparison']
        self.proof = dict(evidence_dir=self.originals, index_sha256=report['indexSha256'])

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

    def test_vague_evidence_does_not_reach_review(self):
        for key in self.entry['axes']:
            self.entry['axes'][key] = {'status': 'match', 'evidence': '已检查'}
        self.assertEqual(self.compare()[1]['status'], 'NEEDS_EVIDENCE')

    def test_fabricated_artifacts_are_not_evidence(self):
        for key in self.entry['axes']:
            evidence = dict(case=key, revision=self.ref['sha'], result='observed', artifact='a' * 64)
            self.entry['axes'][key] = {'status': 'match', 'evidence': evidence}
        self.assertEqual(self.compare()[1]['status'], 'NEEDS_EVIDENCE')

    def test_no_self_approval(self):
        self.prepare_proof()
        self.assertEqual(self.compare()[1]['status'], 'READY_FOR_REVIEW')
        self.entry['axes']['fit']['evidence']['revision'] = '0' * 40
        self.assertEqual(self.compare()[0], 2)
        self.entry['axes']['fit']['evidence']['revision'] = self.ref['sha']
        self.ref = dict(self.ref, license='NOASSERTION')
        self.assertEqual(self.compare()[0], 2)
        self.entry['approved'] = True
        with self.assertRaises(ValueError):
            self.compare()

    def test_external_pin_and_originals_required(self):
        self.entry['target'] = self.entry['target'].replace('google/guava', 'blob/guava')
        self.prepare_proof()
        for options in ({}, {'index_sha256': self.proof['index_sha256']},
                        {'evidence_dir': self.originals}, dict(self.proof, index_sha256='0' * 64)):
            with self.subTest(options=options):
                result = b.compare(self.ref, self.entry, b.PINNED, 'v1', **options)
                self.assertEqual(result[1]['status'], 'NEEDS_EVIDENCE')
        path = self.originals / 'fit.json'
        data = path.read_bytes()
        evidence = self.entry['axes']['fit']['evidence']
        self.assertEqual(evidence['artifact'], hashlib.sha256(data).hexdigest())
        evidence['artifact'] = 'a' * 64
        self.assertEqual(self.compare()[0], 2)
        path.write_bytes(data + b' ')
        evidence['artifact'] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertEqual(self.compare()[0], 2)
        path.unlink()
        self.assertEqual(self.compare()[0], 2)

    def test_reject_invalid_originals_before_indexing(self):
        self.prepare_proof()
        with self.assertRaises(ValueError):
            b.build_index(self.entry, self.originals)
        path = self.originals / 'fit.json'
        raw = path.read_text(encoding='utf-8')
        record = json.loads(raw)
        for field, value in [('run', 'previous'), ('case', 'quota.origin'), ('revision', '0' * 40),
                             ('criterion', 'other'), ('axis', 'risk'), ('id', 'other'),
                             ('decision', 'v0'), ('goal', 'other'), ('input', ' '),
                             ('input', 'quota=0 origin'),
                             ('observed', {'remaining': -1}), ('observed', {'remaining': False}),
                             ('approved', True)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                path.write_text(json.dumps(dict(record, **{field: value})), encoding='utf-8')
                b.build_index(self.template, self.originals)
        for text in ['', '{"run":"run-15",' + raw[1:], '{"passed":true}',
                     json.dumps(dict(record, expected={'value': 'PASS'}, observed={'value': 'PASS'})),
                     json.dumps(dict(record, expected='PASS', observed='PASS'))]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                path.write_text(text, encoding='utf-8')
                b.build_index(self.template, self.originals)

    def test_no_symlinked_evidence(self):
        self.prepare_proof()
        link = self.root / 'alias'
        link.symlink_to(self.originals, target_is_directory=True)
        self.proof['evidence_dir'] = link
        self.assertEqual(self.compare()[0], 2)
        self.proof['evidence_dir'] = self.originals
        path = self.originals / 'risk.json'
        actual = self.root / 'actual.json'
        path.rename(actual)
        path.symlink_to(actual)
        self.assertEqual(self.compare()[0], 2)

    def test_cli_index_then_compare(self):
        self.prepare_proof()
        review = self.root / 'review.json'
        args = [self.ref['id'], str(review), '--target', self.entry['target'], '--decision', 'v1',
                '--evidence-dir', str(self.originals)]

        def invoke(action, *extra):
            proc = subprocess.run([sys.executable, '-IB', b.__file__, action, *args, *extra],
                                  capture_output=True, check=True, timeout=10)
            report = json.loads(proc.stdout)
            self.assertIs(report['authorized'], False)
            return report

        review.write_text(json.dumps(self.template), encoding='utf-8')
        index = invoke('index')
        review.write_text(json.dumps(index['comparison']), encoding='utf-8')
        self.assertEqual(invoke('compare', '--index-sha256', index['indexSha256'])['status'],
                         'READY_FOR_REVIEW')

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
