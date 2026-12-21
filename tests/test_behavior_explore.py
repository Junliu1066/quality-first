"""Exercise the offline draft CLI with isolated synthetic models."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PR = Path(__file__).resolve().parents[1] / 'skills' / 'quality-first' / 'pr'


def edge(start, action, end, **annotations):
    return {'from': start, 'to': end, 'action': action, 'input': {'n': 1},
            'expect': {'storage': {'count': 1}}, 'effects': [], **annotations}


def model(*edges, **options):
    return dict(schema=1, initial='start', states=['start', 'ready', 'end'], transitions=[
        edge('start', 'peek', 'end', role='neighbor'),
        edge('start', 'deny', 'end', role='negative'),
        *edges,
    ], **options)


def target(start='ready', end='end'):
    return edge(start, 'add', end, fault={'storage': {'count': 2}})


class ExploreTests(unittest.TestCase):
    def draft(self, data, code=0):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / 'model.json'
            path.write_text(json.dumps(data), encoding='utf-8')
            result = subprocess.run([sys.executable, '-IB', PR / 'explore.py', path], cwd=home,
                                    capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertEqual(result.stderr, '')
        draft = json.loads(result.stdout)
        self.assertEqual(set(draft), {'cases', 'gaps', 'truncated'})
        self.assertEqual(bool(draft['gaps']), bool(code))
        return draft

    def test_order_repetition_and_shortest_legal_witness(self):
        setup = edge('start', 'open', 'ready')
        data = model(setup, setup, edge('ready', 'a', 'ready'), edge('ready', 'b', 'ready'),
                     target(), maxDepth=4)
        draft = self.draft(data)
        self.assertTrue(draft['truncated'])
        cases = list(draft['cases'].values())
        self.assertEqual({c['role'] for c in cases}, {'target', 'neighbor', 'negative'})
        paths = []
        for case in cases:
            for step in case['steps']:
                self.assertEqual(set(step) - {'fault'}, {'action', 'input', 'expect', 'effects'})
            if case['role'] == 'target':
                paths.append(tuple(s['action'] for s in case['steps']))
                self.assertEqual(case['steps'][-1]['fault'], {'storage': {'count': 2}})
        self.assertEqual(paths[0], ('open', 'add'))
        self.assertEqual(len(paths), 7)
        self.assertIn(('open', 'a', 'b', 'add'), paths)
        self.assertIn(('open', 'b', 'a', 'add'), paths)
        self.assertIn(('open', 'b', 'b', 'add'), paths)
        self.assertEqual(self.draft(data), draft)

    def test_missing_precondition_and_no_negative_control(self):
        data = model(target())
        del data['transitions'][1]
        draft = self.draft(data, 2)
        self.assertIn('MISSING_TARGET', draft['gaps'])
        self.assertIn('MISSING_NEGATIVE', draft['gaps'])
        self.assertFalse(draft['truncated'])

    def test_identical_fault_not_a_witness_but_type_change_is(self):
        change = target('start')
        change['fault']['storage']['count'] = 1
        self.assertFalse(self.draft(model(change), 2)['cases'])
        change['fault']['storage']['count'] = True
        draft = self.draft(model(change, distinguish={'channel': 'storage', 'field': 'count'}))
        self.assertFalse(draft['truncated'])
        self.assertTrue(any(c['role'] == 'target' for c in draft['cases'].values()))

    def test_effect_order_and_specific_difference(self):
        change = edge('start', 'move', 'end', effects=['a', 'b'], faultEffects=['b', 'a'])
        data = model(change, distinguish={'channel': 'effects', 'field': 'sequence'})
        draft = self.draft(data)
        case = next(c for c in draft['cases'].values() if c['role'] == 'target')
        self.assertEqual(case['steps'][0]['faultEffects'], ['b', 'a'])
        data['distinguish'] = {'channel': 'storage', 'field': 'count'}
        self.assertIn('MISSING_TARGET', self.draft(data, 2)['gaps'])

    def test_controls_cannot_be_reached_only_through_fault(self):
        data = model(target('start', 'ready'))
        data['transitions'][0]['from'] = 'ready'
        self.assertIn('MISSING_NEIGHBOR', self.draft(data, 2)['gaps'])

    def test_invalid_models_do_not_echo_data(self):
        for data in (model(target('start'), command='untrusted'), model(target('start'), maxDepth=True),
                     model(target('start'), maxDepth=13), model(target('start'), edge('start', 'add', 'ready')),
                     model(target('start') | {'input': {'expect': 'untrusted'}}),
                     model(target('start') | {'input': {'email': 'synthetic' + '@' + 'example.invalid'}}),
                     model(target('start') | {'observed': 'untrusted'}), model(target('unknown'))):
            with self.subTest(index=len(data['transitions'])):
                self.assertEqual(self.draft(data, 2), dict(cases={}, gaps=['INVALID_MODEL'], truncated=False))

    def test_branch_explosion_preserves_rare_control_and_case_limit(self):
        loops = [edge('start', f'repeat{i}', 'start', faultEffects=['extra']) for i in range(50)]
        data = model(*loops, maxDepth=12)
        data['transitions'].reverse()
        draft = self.draft(data)
        self.assertTrue(draft['truncated'])
        self.assertEqual(len(draft['cases']), 16)
        self.assertEqual({case['role'] for case in draft['cases'].values()}, {'target', 'neighbor', 'negative'})
