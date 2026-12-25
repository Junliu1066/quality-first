"""Combine physical constraints without changing an individual oracle or its fault."""
import hashlib
import json
import unittest

import test_system
import system_demo as demo


def rule(name, *edges):
    result = dict(test_system.sample(), id=name)
    step = result['cases']['two']['steps'][0]
    step['input'].update(z='green', w='white')
    step['trace']['points'].update(z=test_system.point('z', 'green'), w=test_system.point('w', 'white'))
    step['trace']['before'] = [list(edge) for edge in edges]
    step['faultTrace'] = test_system.trace('red')
    return result


class RuleUnion(unittest.TestCase):
    cli = test_system.LiveTrace.cli
    setUp = test_system.LiveTrace.setUp

    def exercise(self, rules, code):
        (self.old / 'route.py').write_text(demo.DROP, encoding='utf-8')
        (self.new / 'route.py').write_text(demo.GOOD, encoding='utf-8')
        self.observer.write_text(demo.OBSERVER.replace("('x', 'y')", "('x', 'y', 'z', 'w')"), encoding='utf-8')
        plan = dict(schema=2, tree=self.cli()['tree'], rules=rules,
                    observer=hashlib.sha256(self.observer.read_bytes()).hexdigest())
        self.spec.write_text(json.dumps(plan), encoding='utf-8')
        options = ['--behavior', self.spec, '--observer', self.observer]
        preview = self.cli(*options)
        result = self.cli(*options, '--exercise', '--expect', preview['subject'], code=code)
        return result['business']['rules']

    def test_union_order(self):
        loose, strict = self.exercise([rule('loose'), rule('strict', 'xy')], 1)
        self.assertEqual((loose['state'], loose['sensitivity']), ('verified', 'distinguished'))
        self.assertEqual(strict['state'], 'violated')
        self.assertEqual([(d['channel'], d['field']) for d in strict['differences']], [('order', 'x>y')] * 2)

    def test_only_cycle_owners_pause(self):
        for edges in (('xy', 'yx'), ('xy', 'yz', 'zx')):
            with self.subTest(edges=edges):
                rules = [rule(edge, edge) for edge in edges]
                rows = self.exercise(rules + [rule('loose'), rule('incoming', 'wx')], 2)
                for row in rows[:-2]:
                    self.assertEqual((row['state'], row['gaps'], row['rounds']),
                                     ('unknown', ['CONFLICTING_EXPECTATIONS'], []))
                self.assertEqual([row['state'] for row in rows[-2:]], ['verified', 'verified'])

    def test_coordinates_not_labels_and_complete_windows(self):
        first, second = rule('first', 'xy'), rule('second', 'yz')
        target = second['cases']['two']['steps'][0]['trace']
        target['points']['alias'] = target['points'].pop('y')
        target['before'] = [['alias', 'z']]
        self.assertEqual(test_system.journey.conflicts([first, second]), set())
        target['before'] = [['alias', 'x']]
        self.assertEqual(test_system.journey.conflicts([first, second]), {'first', 'second'})
        target['before'] = []
        for field, value in [('count', 2), ('target', 'red'), ('attempt', 'retry'), ('stage', 'sent')]:
            with self.subTest(field=field):
                original = target['points']['alias'][field]
                target['points']['alias'][field] = value
                self.assertEqual(test_system.journey.conflicts([first, second]), {'first', 'second'})
                target['points']['alias'][field] = original
        target['layout']['reader'] = 'separate'
        self.assertEqual(test_system.journey.conflicts([first, second]), {'first', 'second'})
        target['layout']['reader'] = 'same'
        del target['points']['w']
        self.assertEqual(test_system.journey.conflicts([first, second]), {'first', 'second'})
