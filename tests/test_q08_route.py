"""Offline routing contracts; not a substitute for independent conversational trials."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
sys.path[:0] = [str(SKILL / folder) for folder in ('pr', 'scripts')]

import advisor  # noqa: E402
import benchmark_match  # noqa: E402
import brief  # noqa: E402
import report  # noqa: E402


class Route(unittest.TestCase):
    def test_light_entry(self):
        entry = (SKILL / 'SKILL.md').read_text()
        self.assertLess(len(entry.encode()), 8000)
        self.assertIn('(references/route.md)', entry)
        route = (SKILL / 'references/route.md').read_text()
        self.assertIn('目标与不变项｜参照实现和测试｜拟修改边界｜最小反例｜还缺什么', route)
        for guide in ('business', 'architecture', 'learning', 'challenge'):
            self.assertIn(f'({guide}.md)', route)
            self.assertIn('(route.md)', (SKILL / 'references' / f'{guide}.md').read_text())

    def test_prefer_one_local_pair_without_a_diff(self):
        first = dict(stack='python', topic='queue', source='jobs.py', test='test_jobs.py', avoid='仅限单进程')
        local = [first | {'test': ''}, first | {'topic': 'cache'}, first, first | {'source': 'other.py'}]
        self.assertEqual(benchmark_match.select(advisor.catalog(), ['python'], 'queue', local=local), [first])

    def test_topic_shortlist(self):
        one = dict(id='a', stack='python', topic='queue', source='a.py', test='test_a.py', avoid='无重试')
        two = one | dict(id='b', source='b.py', test='test_b.py')
        cards = [one, one | {'id': 'alias'}, one | {'source': 'other.py'}, two,
                 one | dict(id='c', source='c.py', test='test_c.py')]
        self.assertEqual(benchmark_match.select(cards, ['python'], 'queue'), [one, two])
        self.assertEqual(benchmark_match.select(cards, ['python'], 'refund'), [])
        self.assertEqual(benchmark_match.select(cards, ['python']), cards)

    def test_group_guides_leave_tasks_and_private_sites_out(self):
        rows = [dict(level='gap', code=code) for code in ('BEHAVIOR_SCOPE_UNRESOLVED', 'NO_EXECUTION',
                'SENSITIVE_PATH', 'FORBIDDEN_DEPENDENCY', 'DYNAMIC_ACCESS', 'UNSUPPORTED_SOURCE')]
        full = dict(subject='a' * 64, findings=rows, changed=[], affected=[], conflicts=[], peers=[], runs=[],
                    coverage=[dict(stack='python')], scopeAssessment=dict(unmappedSites=['private-site']))
        full['reviewTasks'] = advisor.agenda(full)
        self.assertEqual(report.finish(full, False), 2)
        original = deepcopy(full)
        short = brief.summarize(full)
        self.assertEqual(full, original)
        self.assertNotIn('private-site', str(short))
        self.assertNotIn('reviewTasks', short)
        guides = {group['code']: group.get('guide') for group in short['groups']}
        self.assertEqual(guides, {'BEHAVIOR_SCOPE_UNRESOLVED': 'references/behavior.md',
                                  'NO_EXECUTION': 'references/native.md', 'SENSITIVE_PATH': 'references/privacy.md',
                                  'FORBIDDEN_DEPENDENCY': 'references/architecture.md', 'DYNAMIC_ACCESS': None,
                                  'UNSUPPORTED_SOURCE': 'references/native.md'})
        for guide in filter(None, guides.values()):
            self.assertTrue((SKILL / guide).is_file())
