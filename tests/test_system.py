"""Exercise the physical receipt contract, including deliberately bad witnesses."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

import test_behavior

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for directory in ('pr', 'scripts'):
    sys.path.insert(0, str(ROOT / 'skills/quality-first' / directory))
import journey  # noqa: E402
import outcomes  # noqa: E402
import behavior  # noqa: E402


def point(obj, target, stage='receive', count=1):
    return dict(object=obj, attempt='first', stage=stage, target=target, count=count)


def trace(*targets):
    points = {obj: point(obj, dest) for obj, dest in zip('xyz', targets)}
    return dict(probe='dock', layout={'writer': 'same', 'reader': 'same'}, points=points, before=[])


def observation(*points):
    events = [dict(id=f'e{i}', seq=i, **{k: v for k, v in p.items() if k != 'count'})
              for i, p in enumerate(points, 1)]
    return dict(probe='dock', layout={'writer': 'a', 'reader': 'a'}, invocation='ticket',
                start=0, stop=len(points), events=events)


def work(expected, **opts):
    args = {'x': 'red', 'allowed': bool(expected['points'])}
    if len(expected['points']) != 1:
        args['y'] = 'blue'
    return dict(action='run', input=args, expect={'output': {'done': True}},
                effects=[], trace=expected, **opts)


def sample():
    return dict(id='routing', basis='spec', source='contract', entry='route.py', covers=['route.py'],
                fault=dict(path='route.py', op='baseline'), cases={
                    'two': dict(role='target', steps=[work(trace('red', 'blue'), faultTrace=trace('blue', 'red'))]),
                    'one': dict(role='neighbor', steps=[work(trace('red'))]),
                    'none': dict(role='negative', steps=[work(trace())])})


def compare(steps, *windows):
    inputs = [dict(action='run', ticket='ticket', input=s['input']) for s in steps]
    receipts = [dict(ticket='ticket', action='run', entry='digest', effects=[],
                     observed={'output': {'done': True}}, trace=w) for w in windows]
    return journey.compare(dict(run='run', steps=inputs), dict(run='run', events=receipts),
                           dict(steps=steps), 'digest')


class TraceTest(unittest.TestCase):
    def setUp(self):
        self.step = sample()['cases']['two']['steps'][0]
        self.x, self.y = point('x', 'red'), point('y', 'blue')

    def test_swapped(self):
        swapped = observation(point('x', 'blue'), point('y', 'red'))
        delta, exact, steps = compare([self.step], swapped)
        self.assertEqual((exact, steps), (True, 1))
        self.assertEqual([(d['channel'], d['field']) for d in delta], [('trace', 'x'), ('trace', 'y')])
        self.assertNotIn('blue', str(delta))
        self.assertEqual(compare([self.step], observation(self.y, self.x)), ([], False, 1))

    def test_edge_order_is_partial_and_cycles_are_invalid(self):
        rule = sample()
        step = rule['cases']['two']['steps'][0]
        step['trace']['before'] = [['x', 'y']]
        step['faultTrace'] = dict(trace('red', 'blue'), before=[['y', 'x']])
        plan = dict(schema=2, tree='a' * 40, observer='b' * 64, rules=[rule])
        journey.validate(plan)
        delta, exact, _ = compare([step], observation(self.y, self.x))
        self.assertTrue(exact)
        self.assertEqual([(d['channel'], d['field']) for d in delta], [('order', 'x>y')])
        for edges in ([['x', 'x']], [['x', 'y'], ['y', 'x']], [['x', 'z']], [['x', 'y'], ['x', 'y']]):
            step['trace']['before'] = edges
            with self.subTest(edges=edges), self.assertRaises(ValueError):
                journey.validate(plan)

    def test_replayed_receipt_is_not_duplicate_delivery(self):
        repeated = observation(self.x, self.x, self.y)
        delta, exact, n = compare([self.step], repeated)
        self.assertEqual((n, exact, len(delta)), (1, False, 1))
        self.assertEqual((delta[0]['field'], delta[0]['actualCount']), ('x', 2))
        repeated['events'][1]['id'] = 'e1'
        self.assertEqual(compare([self.step], repeated), ([], False, 0))

    def test_no_window_or_no_invocation_does_not_prove_zero(self):
        zero = work(trace())
        self.assertEqual(compare([zero], observation()), ([], True, 1))
        for bad in ({'invocation': 'expired'}, {'stop': 1}, {'stop': False}, {'probe': 'other'},
                    {'layout': {'writer': 'a', 'reader': 'b'}}, {'events': None}):
            with self.subTest(bad=bad):
                self.assertEqual(compare([zero], observation() | bad), ([], False, 0))
        delta, exact, n = compare([zero], observation(point('untrusted', 'unknown')))
        self.assertEqual((n, exact, delta[0]['channel']), (1, False, 'unexpected'))
        self.assertNotIn('untrusted', str(delta))

    def test_reused_ids_layout_drift_or_unobserved_tail_preserve_first_failure(self):
        first = observation(point('x', 'blue'), self.y)
        for tail in (observation(self.x), dict(observation(), layout={'reader': 'b', 'writer': 'b'}),
                     dict(observation(self.x), stop=0)):
            delta, exact, n = compare([self.step, work(trace('red'))], first, tail)
            self.assertEqual((delta[0]['field'], n, exact), ('x', 1, False))

    def test_wrong_attempt_and_extra_object_never_get_exact_credit(self):
        extra = observation(dict(self.x, attempt='retry'), self.y)
        delta, exact, n = compare([self.step], extra)
        self.assertEqual((n, exact), (1, False))
        self.assertEqual({d['channel'] for d in delta}, {'trace', 'unexpected'})
        extra['events'][0]['seq'] = True
        self.assertEqual(compare([self.step], extra), ([], False, 0))

    def test_schema_requires_a_live_neighbor_and_a_disjoint_fault(self):
        for change in ('no-neighbor', 'no-control', 'same', 'counts', 'layout', 'overlap', 'downgrade'):
            rule = sample()
            step = rule['cases']['two']['steps'][0]
            fault = step['faultTrace']
            if change == 'no-neighbor':
                rule['cases']['one']['steps'][0]['trace'] = trace()
            if change == 'no-control':
                del step['faultTrace']
                step['fault'] = {'output': {'done': False}}
            if change == 'same':
                step['faultTrace'] = trace('red', 'blue')
            if change == 'counts':
                fault['points']['x']['count'] = True
            if change == 'layout':
                fault['layout']['reader'] = 'other'
            if change == 'overlap':
                step['faultTrace'] = dict(trace('red', 'blue'), before=[['x', 'y']])
            with self.subTest(change=change), self.assertRaises(ValueError):
                journey.validate(dict(schema=1 if change == 'downgrade' else 2, rules=[rule],
                                      tree='a' * 40, observer='b' * 64))

    def test_control_requires_matching_physical_stage_not_just_same_probe(self):
        rule = sample()
        rule['cases']['one']['steps'][0]['trace']['points']['x']['stage'] = 'enqueue'
        with self.assertRaises(ValueError):
            journey.validate(dict(schema=2, rules=[rule], tree='a' * 40, observer='b' * 64))

    def test_corresponding_layout_required_for_each_control(self):
        for name in ('one', 'none'):
            rule = sample()
            layout = rule['cases'][name]['steps'][0]['trace']['layout']
            layout['reader'] = 'separate'
            with self.assertRaises(ValueError):
                journey.validate(dict(schema=2, rules=[rule], tree='a' * 40, observer='b' * 64))
            layout['writer'] = 'separate'
            journey.validate(dict(schema=2, rules=[rule], tree='a' * 40, observer='b' * 64))

    def test_rejection_control_must_include_a_forbidden_effect_window(self):
        rule = sample()
        rule['cases']['none']['steps'][0]['trace'] = trace('red')
        with self.assertRaises(ValueError):
            journey.validate(dict(schema=2, rules=[rule], tree='a' * 40, observer='b' * 64))

    def test_conflicting_assignments_not_dictionary_order(self):
        a = sample()
        b = dict(copy.deepcopy(a), id='second')
        other = b['cases']['two']['steps'][0]['trace']
        other['points'] = dict(reversed(list(other['points'].items())))
        self.assertEqual(journey.conflicts([a, b]), set())
        other['points']['x']['target'] = 'green'
        self.assertEqual(journey.conflicts([a, b]), {'routing', 'second'})

    def test_suite_is_not_a_named_case(self):
        runs = [dict(phase=p, execution=dict(state='observed', cases={'suite': {'a.mjs': [2]}}))
                for p in ('merged', 'repeat')]
        state, hits, _ = outcomes._reach('a.mjs', runs, [])
        self.assertEqual(state, 'suite-observed')
        self.assertEqual({hit['test'] for hit in hits}, {'suite'})
        self.assertEqual(outcomes._reach('b.mjs', runs, [1])[0], 'not-observed')

    def test_node_suite_can_survive_real_intervention_without_claiming_test_credit(self):
        old = b'exports.next = (n) => n;\n'
        new = b'exports.next = (n) => 2 * n;\n'
        test = (b"const fn = require('./units.cjs');\nconst test = require('node:test');\n"
                b"const assert = require('node:assert/strict');\n"
                b"test('units', () => { assert.equal(fn.next(0), 0); });\n")
        spec = dict(runner='node', required=['units.test.cjs::units'])
        pair = dict(before={'units.cjs': old}, after={'units.cjs': new, 'units.test.cjs': test},
                    executables={'merged': set()})
        rule = dict(fault=dict(path='units.cjs', op='baseline'))
        self.assertEqual(behavior._challenge(rule, pair, spec)['state'], 'suite-survived')
        pair['after']['units.test.cjs'] = test.replace(b'next(0), 0', b'next(2), 4')
        self.assertEqual(behavior._challenge(rule, pair, spec)['state'], 'suite-failed-on-variant')
        pair['after']['units.test.cjs'] = test.replace(b'fn.next(0)', b'0')
        self.assertEqual(behavior._challenge(rule, pair, spec)['state'], 'not-observed')


class LiveTrace(unittest.TestCase):
    cli = test_behavior.Audit.cli

    def setUp(self):
        test_behavior.Audit.setUp(self)
        for root in (self.old, self.new):
            (root / 'panel.py').unlink()

    def audit(self, variant, candidate, observer, code):
        (self.old / 'route.py').write_text(variant)
        (self.new / 'route.py').write_text(candidate)
        self.observer.write_text(observer)
        self.spec.write_text(json.dumps(dict(schema=2, tree=self.cli()['tree'], rules=[sample()],
                                            observer=hashlib.sha256(self.observer.read_bytes()).hexdigest())))
        options = ['--behavior', self.spec, '--observer', self.observer]
        preview = self.cli(*options)
        self.assertIn('subject', preview, preview['findings'])
        return self.cli(*options, '--exercise', '--expect', preview['subject'], code=code)['business']['rules'][0]

    def test_real_receivers_and_outside_observer(self):
        import system_demo as demo
        good = self.audit(demo.SWAP, demo.GOOD, demo.OBSERVER, 0)
        self.assertEqual((good['state'], good['scope'], good['sensitivity']),
                         ('verified', 'physical-trace', 'distinguished'))
        bad = self.audit(demo.GOOD, demo.SWAP, demo.OBSERVER, 1)
        self.assertEqual(bad['state'], 'violated')
        self.assertEqual([d['field'] for d in bad['differences']], ['x', 'y', 'x', 'y'])
        self.assertNotIn('blue', str(bad))
        self.assertNotIn('route.py', str(bad))

    def test_surviving_or_unrelated_control_cannot_pass(self):
        import system_demo as demo
        row = self.audit(demo.DROP, demo.GOOD, demo.OBSERVER, 2)
        self.assertEqual((row['state'], row['sensitivity']), ('unknown', 'wrong-fault'))

    def test_missing_external_capture_is_not_a_business_failure(self):
        import system_demo as demo
        row = self.audit(demo.SWAP, demo.GOOD, demo.OBSERVER.replace('stop=len(events)', 'stop=99'), 2)
        self.assertEqual((row['state'], row['differences']), ('unknown', []))
        self.assertIn('OBSERVER_INCOMPLETE', row['gaps'])

    def test_runtime_link_is_actionable_and_private(self):
        for root in (self.old, self.new):
            (root / 'open.mjs').write_text("const data = new URL('./only.bin', import.meta.url);")
        (self.old / 'only.bin').write_text('seed')
        report = self.cli()
        self.assertNotIn('only.bin', str(report))
        self.assertNotIn('open.mjs', str(report))
        self.assertEqual(len(report['runtimeLinks']), 2)
        self.assertIn('minimal-package', report['reviewTasks'][0]['requires'])
        self.assertEqual([(r['role'], r['linkBasis']) for r in report['obligations']],
                         [('change', 'change'), ('consumer', 'runtime')])
        self.assertEqual(report['runtimeLinks'][0]['consumer'], report['obligations'][1]['path'])
        self.assertEqual(report['runtimeLinks'][0]['source'], report['obligations'][0]['path'])

    def test_real_entry_prioritizes_unobserved_ownership_over_a_total(self):
        for root, value in ((self.old, 'old'), (self.new, 'new')):
            (root / 'edit.py').write_text(f'async def flush(sink):\n    return await sink("{value}")\n')
        result = self.cli()
        self.assertIn('shared-and-separate', result['obligations'][0]['probes'])
        self.assertIn('object-trace', result['reviewTasks'][0]['requires'])
        self.assertEqual(result['assessment']['business'], 'unknown')
