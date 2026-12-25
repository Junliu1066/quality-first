from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1]/'skills/quality-first/scripts'), *sys.path]):
    from evolution import replay
    from risk_profile import LIBRARY, TASKS, document, shortlist


class Updates(unittest.TestCase):
    def test_no_family_assumptions_or_policy_changes(self):
        catalog = document(LIBRARY)
        self.assertEqual(set(catalog['risks']), {f'M{i:02}' for i in range(1, 21)})
        self.assertEqual({k for row in TASKS.values() for k in row}, set(catalog['risks']))
        generic = shortlist(catalog, 'migration')
        for model, host in [('gpt-6-astra', 'other'), ('gpt-6.1-astra', 'openai-internal')]:
            self.assertEqual(shortlist(catalog, 'migration', model, host), generic)
        exact = shortlist(catalog, 'migration', 'gpt-6-astra', 'openai-internal')
        self.assertEqual(exact['cards'], generic['cards'])
        self.assertEqual(exact['sources'][0]['level'], 'E1')
        catalog['profiles'].append(['synthetic', 'lab', 'migration', 'M13', 'E3', 'openai-monitor'])
        result = shortlist(catalog, 'migration', 'synthetic', 'lab')
        self.assertEqual(result['cards'][0]['id'], 'M13')
        self.assertFalse(result['authorized'])

    def setUp(self):
        self.current = dict(scope='localA', sources=dict(model='1'*64))
        self.events = [dict(action='propose', version='v2', reason='miss'),
                       dict(action='compare', before='v1', after='v2',
                            expected=dict(critical='critical', valid='normal', absent='unknown'),
                            old=dict(critical='clear', valid='clear', absent='gap'),
                            new=dict(critical='block', valid='clear', absent='gap'))]
        self.book = dict(scope='localA', rules={'R1': dict(base='v1', sources=dict(model='1'*64), events=self.events)})

    def state(self):
        return replay(self.book, self.current)['rules']['R1']

    def test_local_revision_approval_recheck_rollback_retirement(self):
        self.assertEqual(self.state()['state'], 'review')
        self.assertEqual(self.state()['selected'], 'v1')
        self.events.append(dict(action='activate', version='v2', approval='a'*64))
        self.assertEqual(self.state()['selected'], 'v2')
        self.events.append(dict(action='rollback', version='v2', approval='b'*64))
        self.assertEqual(self.state()['selected'], 'v1')
        self.current['sources']['model'] = '2'*64
        self.assertEqual(self.state()['state'], 'recheck')
        self.events.append(dict(action='retire', version='v1', approval='c'*64))
        self.assertIsNone(self.state()['selected'])
        self.current['scope'] = 'public'
        with self.assertRaises(ValueError):
            self.state()

    def test_cannot_buy_a_new_false_block_or_erase_a_case(self):
        for field, value in [('valid', 'block'), ('absent', 'clear'), ('critical', 'gap')]:
            changed = deepcopy(self.book)
            events = changed['rules']['R1']['events']
            events[1]['new'][field] = value
            self.assertEqual(replay(changed, self.current)['rules']['R1']['state'], 'recheck')
            events.append(dict(action='activate', version='v2', approval='a'*64))
            with self.assertRaises(ValueError):
                replay(changed, self.current)
        del self.events[1]['new']['valid']
        with self.assertRaises(ValueError):
            self.state()
