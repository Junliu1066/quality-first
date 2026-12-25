"""Local reading pointers cannot grant permissions or change study targets."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'


with patch.object(sys, 'path', [str(SKILL / 'pr'), str(SKILL / 'scripts'), *sys.path]):
    import advisor
    import brief
    import navigation
    import report


def review(*codes):
    result = dict(subject='a' * 64, changed=[], affected=[], conflicts=[], peers=[], runs=[],
                  coverage=[dict(stack='python'), dict(stack='dart')],
                  findings=[dict(level='warn', code=code, path='private.py') for code in codes])
    result['reviewTasks'] = advisor.agenda(result)
    exit_code = report.finish(result, False)
    return exit_code, result


class Navigation(unittest.TestCase):
    def test_only_observed_codes_no_paths_or_rescan(self):
        status, result = review('DUPLICATE_DECISION', 'MULTIPLE_WRITERS', 'DECISION_DIVERGENCE',
                                'ASSERTION_REMOVED', 'ASSERTION_REMOVED')
        self.assertEqual(status, 0)
        original = deepcopy(result)
        expected = [dict(code='DECISION_DIVERGENCE', guide='references/architecture.md'),
                    dict(code='ASSERTION_REMOVED', guide='references/challenge.md')]
        with patch.object(advisor, 'timing', side_effect=AssertionError), patch.object(advisor, '_read', side_effect=AssertionError):
            self.assertEqual(navigation.summarize(result), expected)
        self.assertEqual(result, original)
        self.assertEqual(navigation.summarize(dict(findings=[dict(code='DYNAMIC_ACCESS')])), [])
        result['quality'] = [row | dict(site='private-site') for row in expected]
        short = brief.summarize(result)
        self.assertEqual(short['quality'], expected)
        self.assertNotIn('private', str(short))
        self.assertNotIn('reviewTasks', short)
        self.assertFalse(short['authorized'] or short['complete'])
        result['counts']['stale'] = 1
        self.assertEqual(brief.summarize(result, short['groups'][0]['id'])['error'], 'DETAIL_UNAVAILABLE')

    def test_index_changes_only_pointers(self):
        baseline = review('DYNAMIC_ACCESS')
        self.assertIn('references/stacks.md', baseline[1]['reviewTasks'][-1]['probe'])
        with tempfile.TemporaryDirectory() as name, patch.object(navigation, 'ROOT', Path(name)):
            root = Path(name)
            (root / 'engineering.md').touch()
            (root / 'navigation.json').write_text(json.dumps(dict(codes={'DYNAMIC_ACCESS': 'engineering'},
                                                                  stacks={'dart': 'engineering'})))
            changed = review('DYNAMIC_ACCESS')
            self.assertEqual(navigation.summarize(changed[1]), [dict(code='DYNAMIC_ACCESS', guide='references/engineering.md')])
            self.assertEqual(advisor.guide_for('engineering', 'DYNAMIC_ACCESS'), 'references/engineering.md')
            self.assertIn('references/engineering.md', changed[1]['reviewTasks'][1]['probe'])
            self.assertIn('upstream', changed[1]['reviewTasks'][1]['requires'])
            for pair in (baseline, changed):
                for task in pair[1]['reviewTasks']:
                    task.pop('probe')
            self.assertEqual(changed[1].pop('quality'), [dict(code='DYNAMIC_ACCESS', guide='references/engineering.md')])
            self.assertEqual(changed, baseline)
            with patch.object(advisor, '_read', return_value=None) as fetch:
                advisor.study(changed[1])
            self.assertEqual(changed[1]['study'], [dict(id='python-ast', status='unavailable')])
            fetch.assert_called_once_with('python/cpython', advisor.PAIRS['python-ast'][1], 'Lib/ast.py')

    def test_missing_malformed_or_redirected_index_is_optional(self):
        with tempfile.TemporaryDirectory() as name, patch.object(navigation, 'ROOT', Path(name)):
            root = Path(name)
            index = root / 'navigation.json'
            (root / 'escape.md').symlink_to(SKILL / 'references/learning.md')
            for data in (None, b'{', b'[]', b'{"codes":1}', b'{"codes":{"MULTIPLE_WRITERS":"../bad"}}',
                         b'{"codes":{"MULTIPLE_WRITERS":"escape"}}', b'{"codes":{"MULTIPLE_WRITERS":"absent"}}'):
                if data is not None:
                    index.write_bytes(data)
                status, result = review('MULTIPLE_WRITERS')
                self.assertEqual((status, result['authorized'], result['counts']), (0, False, {'warn': 1}))
                self.assertEqual(navigation.summarize(result), [])
                self.assertNotIn('guide', brief.summarize(result)['groups'][0])
