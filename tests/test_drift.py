import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts/drift.py'
POLICY = {'rules': [{'from': 'ui', 'to': 'db', 'via': 'service'}],
          'owners': {'balance': 'service'}, 'noCycles': True}


def facts(version, *routes, writers=()):
    return dict(subject=version * 40, complete=True, writes={'balance': ['service', *writers]},
                graph={'ui': ['service', *routes], 'service': ['db'], 'db': [],
                       'a': ['db'], 'b': ['db'], 'job': []})


class DriftTest(unittest.TestCase):
    def compare(self, before, after, code, *, history=None, **overrides):
        with tempfile.TemporaryDirectory() as folder:
            args = {'base': 'a' * 40, 'head': 'b' * 40}
            inputs = dict(policy=POLICY, before=before, after=after)
            if history is not None:
                inputs['history'] = history
                args['prior'] = 'c' * 40
            for name, obj in inputs.items():
                data = json.dumps(obj).encode()
                args[name] = Path(folder) / name
                args[name].write_bytes(data)
                args[name + '-sha256'] = hashlib.sha256(data).hexdigest()
            args.update(overrides)
            command = [sys.executable, '-IB', SCRIPT]
            for name, value in args.items():
                command.extend(['--' + name, value])
            proc = subprocess.run(command, capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, code, (proc.stdout, proc.stderr))
            self.assertFalse(proc.stderr, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertIs(report['authorized'], False)
            return report

    def test_equal_count_replacement(self):
        report = self.compare(facts('a', 'a', writers=['a']), facts('b', 'b', writers=['b']), 1)
        self.assertIn(['path', 1, 'ui', 'a'], report['removed'])
        self.assertIn(['path', 1, 'ui', 'b'], report['introduced'])
        self.assertIn(['writer', 'balance', 'a'], report['removed'])
        self.assertIn(['writer', 'balance', 'b'], report['introduced'])
        self.assertEqual(report['activated'], [['path', 1, 'b', 'db']])
        self.assertEqual(report['impact'], 'NEW_OR_WORSE')
        self.assertIsNone(report['recurred'])

    def test_ordinary_legacy_keeps_strict_rejection(self):
        old, new = facts('a', 'a', writers=['a']), facts('b', 'a', writers=['a'])
        new['graph']['job'] = ['service']
        report = self.compare(old, new, 1)
        self.assertEqual(report['status'], 'EXISTING_VIOLATION')
        self.assertEqual(report['impact'], 'LEGACY_ONLY')
        self.assertIn(['writer', 'balance', 'a'], report['remaining'])
        self.assertEqual(report['worsened'], [])
        self.assertEqual(report['introduced'], [])

    def test_new_entry_reaches_unchanged_writer(self):
        old, new = facts('a', writers=['a']), facts('b', writers=['a'])
        new['graph'].update(batch=['job'], job=['a'])
        report = self.compare(old, new, 1)
        self.assertEqual(report['introduced'], [])
        self.assertEqual(report['worsened'], [{'violation': ['writer', 'balance', 'a'],
                                               'callers': ['batch', 'job']}])
        self.assertEqual(report['impact'], 'NEW_OR_WORSE')

    def test_existing_caller_bypasses_writer_owner(self):
        old, new = facts('a', writers=['a']), facts('b', writers=['a'])
        for graph in (old['graph'], new['graph']):
            graph['service'].append('a')
            graph['job'] = ['service']
        new['graph']['job'].append('a')
        report = self.compare(old, new, 1)
        self.assertEqual(report['introduced'], [])
        self.assertEqual(report['worsened'], [{'violation': ['writer', 'balance', 'a'], 'callers': ['job']}])

    def test_parallel_bypass_and_real_removal(self):
        report = self.compare(facts('a'), facts('b', 'a'), 1)
        self.assertEqual(report['witnesses'][0]['path'], ['ui', 'a', 'db'])
        self.assertIn(['path', 1, 'a', 'db'], report['activated'])
        fixed = self.compare(facts('a', 'a'), facts('b'), 0)
        self.assertIn(['path', 1, 'a', 'db'], fixed['removed'])
        self.assertEqual(fixed['status'], 'NO_MATCH')

    def test_recurrence_needs_same_identity_and_intervening_absence(self):
        past = facts('c', 'a', writers=['a', 'b'])
        report = self.compare(facts('a', writers=['b']), facts('b', 'a', 'b', writers=['a', 'b']),
                              1, history=past)
        self.assertEqual(report['recurred'], [['path', 1, 'a', 'db'], ['path', 1, 'ui', 'a'],
                                              ['writer', 'balance', 'a']])

    def test_missing_or_shrunken_graph_never_clears_old_violation(self):
        old, new = facts('a', 'a'), facts('b')
        renamed = dict(new['graph'])
        renamed['renamed'] = renamed.pop('a')
        for patch in (dict(complete=False), dict(graph={}), dict(graph=renamed),
                      dict(graph=dict(new['graph'], ui=['missing'])),
                      dict(graph=dict(new['graph'], ui=[])),
                      dict(graph={key: [] for key in new['graph']}), dict(writes={'balance': []})):
            with self.subTest(patch=patch):
                report = self.compare(old, dict(new, **patch), 2)
                self.assertEqual(report['status'], 'UNVERIFIED')
                self.assertTrue(report['gaps'])
                self.assertFalse(report.get('removed'))
        empty = dict(old, graph={key: [] for key in old['graph']}, writes={'balance': ['a']})
        self.assertFalse(self.compare(empty, new, 2).get('removed'))

    def test_independent_pins_and_subjects(self):
        for name in ('policy-sha256', 'before-sha256', 'after-sha256', 'history-sha256', 'base', 'head', 'prior'):
            with self.subTest(name=name):
                report = self.compare(facts('a'), facts('b'), 2, history=facts('c'), **{name: 'd' * 64})
                self.assertEqual(report['status'], 'UNVERIFIED')
                self.assertFalse(report.get('removed'))
