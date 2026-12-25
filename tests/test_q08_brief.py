import json
from pathlib import Path
import sys
import unittest

import test_behavior as fixture

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'skills/quality-first' / d) for d in ('pr', 'scripts')]


class Brief(unittest.TestCase):
    setUp = fixture.Audit.setUp
    cli = fixture.Audit.cli

    def test_pinned_detail(self):
        full = self.cli()
        short = self.cli('--brief')
        self.assertEqual(short['subject'], full['subject'])
        self.assertEqual(short['counts'], full['counts'])
        self.assertNotIn('obligations', short)
        key = short['groups'][0]['id']
        expanded = self.cli('--detail', key, '--expect', full['subject'])
        self.assertEqual(expanded['items'], full['findings'])
        (self.new / 'panel.py').write_text('x = 1')
        stale = self.cli('--detail', key, '--expect', full['subject'], code=3)
        self.assertNotIn('items', stale)
        self.assertEqual(stale['status'], 'STALE')

    def test_candidate_version_across_views(self):
        full = self.cli()
        brief = self.cli('--brief')
        detail = self.cli('--detail', brief['groups'][0]['id'], '--expect', full['subject'])
        for view in (full, brief, detail, self.cli('--sites'), self.cli('--exercise')):
            with self.subTest(fields=sorted(view)):
                self.assertEqual(view.get('version'), '0.8.0-rc.1')

    def test_invalid_requests(self):
        for options in [('--brief', '--managed'), ('--detail', 'abc'), ('--brief', '--detail', 'abc'),
                        ('--brief', '--study'), ('--brief', '--exercise')]:
            self.assertEqual(self.cli(*options)['findings'][0]['code'], 'INVALID_INPUT')
        pin = self.cli()['subject']
        self.assertEqual(self.cli('--detail', 'a' * 24, '--expect', pin)['error'], 'UNKNOWN_GROUP')

    def test_critical_groups(self):
        import brief
        import report
        rows = [dict(code='SQL_DYNAMIC', level='gap', line=i, path='hidden.py') for i in range(100)]
        rows.extend(dict(code='ISSUE_' + str(i), level='block', path='.env') for i in range(5))
        rows.append(dict(code='SUBJECT_CHANGED', level='stale'))
        result = dict(findings=rows, changed=[], affected=[], conflicts=[], peers=[], runs=[], complete=False)
        self.assertEqual(report.finish(result, False), 1)
        out = brief.summarize(result)
        self.assertEqual((out['counts'], out['omitted']), ({'block': 5, 'stale': 1, 'gap': 100}, 103))
        self.assertEqual(len(out['groups']), 7)
        self.assertEqual(sum('example' in g for g in out['groups']), 3)
        self.assertEqual(out['status'], 'BLOCK')
        self.assertNotIn('.env', json.dumps(out))
        rows.reverse()
        self.assertEqual(brief.summarize(result), out)

    def test_private_and_repeated(self):
        for n in range(6):
            (self.new / f'unit{n}.py').write_text('x = getattr(obj, key)')
        (self.new / '.env').write_text('x=1')
        short = self.cli('--brief', '--locations')
        self.assertNotIn('.env', str(short))
        for group in short['groups']:
            data = self.cli('--detail', group['id'], '--expect', short['subject'], '--locations')
            self.assertNotIn('.env', str(data))
            self.assertEqual(len(data['items']), group['count'])
        self.assertEqual([g['count'] for g in short['groups'] if g['code'] == 'DYNAMIC_ACCESS'], [6])

    def test_private_ancestors(self):
        import brief
        import report
        rows = [dict(code='DYNAMIC_ACCESS', level='gap', path=f'{folder}/client.py')
                for folder in ('.env.production', 'pkg/api_keys', 'pkg/public')]
        result = dict(subject='b' * 64, findings=rows, changed=[], affected=[], conflicts=[], peers=[], runs=[])
        report.finish(result, True)
        small = brief.summarize(result)
        details = brief.summarize(result, small['groups'][0]['id'])
        self.assertIn('pkg/public/client.py', str(details))
        for output in (small, details):
            self.assertNotIn('.env.production', str(output))
            self.assertNotIn('api_keys', str(output))
