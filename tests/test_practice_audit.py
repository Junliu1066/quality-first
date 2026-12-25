"""Check the standalone reader and the distinction between locating and proving a practice."""
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts'
with patch.object(sys, 'path', [str(SCRIPTS), *sys.path]):
    from practice_audit import audit, usage
    from practice_catalog import load_catalog


class PracticeAudit(unittest.TestCase):
    def query(self, *args, status='CANDIDATES'):
        run = subprocess.run([sys.executable, '-IB', SCRIPTS / 'experience.py', *args],
                             capture_output=True, text=True, timeout=10)
        self.assertEqual(run.stderr, '')
        self.assertNotIn('PrivateFixture97', run.stdout)
        self.assertEqual(run.returncode, 0 if status in ('AUDITED', 'CANDIDATES') else 2)
        result = json.loads(run.stdout)
        self.assertEqual(result['schema'], 'qf-experience/1')
        self.assertEqual(result['status'], status)
        self.assertIs(result['authorized'], False)
        self.assertIs(result['advisory'], True)
        self.assertLessEqual(len(result['references']), 3)
        return result

    def test_audit_counts_upstream_once_and_separates_comparisons(self):
        result = self.query('--audit', status='AUDITED')
        self.assertEqual(result['references'], [])
        report = result['audit']
        actual = report['upstream']
        self.assertEqual((actual['projects'], actual['cards'], actual['pinned'], actual['withTest']),
                         (108, 318, 59, 47))
        self.assertEqual(sum(actual['levels'].values()), 318)
        self.assertEqual(report['comparisons'], dict(cards=199, fromGuides=72, fromUpstream=127))
        self.assertEqual(report['gaps']['movingRef']['count'], 259)
        self.assertEqual(report['gaps']['missingTest']['count'], 271)
        for gap in report['gaps'].values():
            self.assertLessEqual(len(gap['examples']), 3)
        groups = report['differentBoundaries']
        self.assertEqual(groups['count'], 3)
        self.assertEqual({g['topic'] for g in groups['examples']}, {'cancel', 'order-refund', 'queue'})
        self.assertEqual(report['duplicates']['count'], 0)
        self.assertEqual(report['potentialConflicts']['count'], 0)

    def test_same_topic_is_not_a_duplicate_or_a_conflict(self):
        day = date(2026, 12, 22)
        first, second = (c for c in load_catalog(today=day) if c['topic'] == 'queue')
        duplicate = first | dict(id='sample/copy:queue')
        changed = first | dict(id='sample/different:queue', probe='立即关闭后，确认没有取出等待中的任务。')
        report = audit([first, second, duplicate, changed], [], today=day)
        self.assertEqual(report['duplicates']['examples'], [[first['id'], duplicate['id']]])
        self.assertEqual(report['potentialConflicts']['examples'], [[first['id'], changed['id']]])
        boundaries, = report['differentBoundaries']['examples']
        self.assertEqual({c['avoid'] for c in boundaries['cards']}, {first['avoid'], second['avoid']})

    def test_expiry_and_future_date_affect_use_without_rewriting_evidence(self):
        checked = date(2026, 12, 22)
        for offset, gap in ((365, None), (366, 'expired'), (-1, 'futureCheck')):
            with self.subTest(offset=offset):
                today = checked + timedelta(days=offset)
                cards = load_catalog(today=today)
                report = audit(cards, [], today=today)
                card = next(c for c in cards if c['id'] == 'golang/go:export')
                use = usage(card | dict(crossStack=False), today=today)
                if gap:
                    self.assertEqual(report['gaps'][gap]['count'], 318)
                    self.assertEqual(report['upstream']['levels']['navigation'], 318)
                    self.assertEqual(use['mode'], 'verify-first')
                    self.assertIn(gap, use['gaps'])
                else:
                    self.assertEqual(report['upstream']['levels'], dict(navigation=274, verified=42, practice=2))
                    self.assertEqual(use['mode'], 'reference-position')

    def test_position_cross_stack_and_synthetic_are_distinct(self):
        result = self.query('--stack', 'go', '--task', 'PrivateFixture97 CSV 导出最后一行丢失')
        for field in ('ask', 'probe', 'avoid', 'source', 'test'):
            self.assertIn(field, result['howToUse'])
        same = result['references'][0]
        other = self.query('--stack', 'swift', '--topic', 'export')['references'][0]
        self.assertEqual(same['id'], 'golang/go:export')
        self.assertEqual((same['id'], same['level']), (other['id'], other['level']))
        self.assertEqual(same['usage']['mode'], 'verify-first' if same['level'] == 'navigation' else 'reference-position')
        self.assertTrue(other['crossStack'])
        self.assertEqual(other['usage']['mode'], 'counterexample-only')
        comparison = self.query('--topic', 'rotation-state-owner')['references'][0]
        self.assertEqual(comparison['kind'], 'synthetic-comparison')
        self.assertEqual(comparison['level'], 'navigation')
        self.assertEqual(comparison['usage']['mode'], 'counterexample-only')
        self.assertNotIn('test', comparison)

    def test_moving_ref_with_test_and_missing_test_both_need_verification(self):
        moving = self.query('--topic', 'webhook-delivery')['references'][0]
        self.assertIn('test', moving)
        self.assertIn('movingRef', moving['usage']['gaps'])
        self.assertNotIn('missingTest', moving['usage']['gaps'])
        unpaired = self.query('--topic', 'exception-wrapper')['references'][0]
        self.assertNotIn('test', unpaired)
        self.assertIn('missingTest', unpaired['usage']['gaps'])
        for card in (moving, unpaired):
            self.assertEqual(card['usage']['mode'], 'verify-first')
            self.assertEqual(card['level'], 'navigation')

    def test_local_pin_does_not_certify_missing_empty_or_linked_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            project = home / 'PrivateFixture97'
            project.mkdir()
            record = dict(topic='queue', stack='python', source='job.py', test='check.py', avoid='合成对照')
            pairs = home / 'pairs.json'
            pairs.write_text(json.dumps([record]), encoding='utf-8')
            args = ['--project', project, '--stack', 'python', '--topic', 'queue', '--local', pairs,
                    '--local-sha256', hashlib.sha256(pairs.read_bytes()).hexdigest()]
            source = project / 'job.py'
            test = project / 'check.py'
            source.touch()
            card = self.query(*args)['references'][0]
            self.assertEqual((card['level'], card['source'], card['test']), ('local', 'job.py', 'check.py'))
            self.assertEqual(card['usage']['files'], dict(source='empty', test='missing'))
            self.assertEqual(card['usage']['mode'], 'counterexample-only')
            source.write_text('raise RuntimeError("PrivateFixture97")')
            test.symlink_to(source)
            linked = self.query(*args)['references'][0]
            self.assertEqual(linked['usage']['files']['test'], 'unavailable')
            self.assertEqual(linked['usage']['mode'], 'counterexample-only')
            test.unlink()
            test.write_text('raise RuntimeError("PrivateFixture97")')
            present = self.query(*args)['references'][0]
            self.assertEqual(present['usage']['files'], dict(source='nonempty', test='nonempty'))
            self.assertEqual(present['usage']['mode'], 'verify-first')

    def test_audit_rejects_private_query_options_without_echo(self):
        for option in ('--project', '--local', '--task'):
            with self.subTest(option=option):
                data = self.query('--audit', option, 'PrivateFixture97', status='UNVERIFIED')
                self.assertNotIn('audit', data)
                self.assertEqual(data['references'], [])
