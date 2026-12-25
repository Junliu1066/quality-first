"""Review actual synthetic integrations, then cross-check behavior evidence and recovery."""
import json
import shutil
import subprocess
import sys
import unittest

import test_behavior as behavior
import test_pr_review as pr
import test_q08_scope as scope


class Integration(unittest.TestCase):
    git = pr.ReviewTest.git
    commit = pr.ReviewTest.commit
    run_cli = pr.ReviewTest.run_cli

    def setUp(self):
        pr.ReviewTest.setUp(self)
        self.git('checkout', '-qb', 'topic')
        self.head = self.commit({'producer.py': 'def days():\n    return "7"\n'})
        self.policy.write_text(json.dumps(dict(schema=1, checks=dict(runner='python', required=pr.CASES))))
        self.args = [self.root, '--base', 'refs/heads/stable', '--head', self.head, '--policy', self.policy]

    def test_merge_drift(self):
        pin = self.run_cli(2, *self.args)['subject']
        first = self.run_cli(0, *self.args, '--managed', '--expect', pin)
        self.git('checkout', '-q', 'stable')
        self.commit({'reader.py': pr.READER.replace('return int(value)', 'return value + 0')})
        expired = self.run_cli(3, *self.args, '--managed', '--expect', pin)
        self.assertNotEqual(expired['tree'], first['tree'])
        self.assertEqual(expired['head'], first['head'])
        self.assertEqual(expired['runs'], [])
        current = self.run_cli(1, *self.args, '--managed', '--expect', expired['subject'])
        self.assertEqual([r['status'] for r in current['runs']], ['MATCH', 'MATCH', 'BLOCK'])
        self.assertEqual(current['runs'][2]['failed'], ['test_public.Public.test_target'])
        self.assertEqual(current['runs'][2]['passed'], 2)
        self.assertIn('INTEGRATION_REGRESSION', [f['code'] for f in current['findings']])
        self.assertEqual(first['acceptance']['integration']['state'], 'inventory-matched')
        self.assertEqual(expired['acceptance']['integration']['state'], 'stale')
        self.assertEqual(current['acceptance']['integration'], dict(state='regression', tree=current['tree']))
        self.assertEqual(current['assessment']['execution'], 'failed')
        self.assertEqual(current['assessment']['business'], 'unknown')
        self.assertEqual(self.git('status', '--porcelain'), '')

    def test_pin_covers_policy_and_tool(self):
        pin = self.run_cli(2, *self.args)['subject']
        self.policy.write_text(self.policy.read_text() + '\n')
        stale = self.run_cli(3, *self.args, '--managed', '--expect', pin)
        self.assertEqual(stale['runs'], [])
        copy = self.folder / 'inspector'
        for name in ('pr', 'scripts'):
            shutil.copytree(pr.CLI.parents[1] / name, copy / name)
        with (copy / 'pr/report.py').open('a') as stream:
            stream.write('\n# synthetic inspector revision\n')
        proc = subprocess.run([sys.executable, '-IB', copy / 'pr/review.py', *self.args, '--managed',
                               '--expect', stale['subject'], '--json'], env=self.env, cwd=self.folder,
                              capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, 3, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data['runs'], [])
        self.assertEqual(data['acceptance']['integration']['state'], 'stale')

    def test_worktree_is_not_integration(self):
        (self.root / 'notes.md').write_text('uncommitted')
        local = self.run_cli(0, self.root, '--worktree')
        self.assertEqual(local['acceptance']['integration'], dict(state='not-applicable', tree=None))
        rejected = self.run_cli(2, self.root, '--worktree', '--managed', '--expect', local['subject'])
        self.assertEqual(rejected['runs'], [])
        brief = self.run_cli(0, self.root, '--worktree', '--brief')
        self.assertNotIn('acceptance', brief)
        self.assertFalse(brief['complete'])


class BehaviorAcceptance(unittest.TestCase):
    setUp = behavior.Audit.setUp
    cli = behavior.Audit.cli
    prepare = behavior.Audit.prepare
    configure_project = behavior.Audit.configure_project
    provision = scope.Scope08Test.provision
    save_plan = scope.Scope08Test.save_plan
    check_live = scope.Scope08Test.check_live

    def test_drift_during_observation_invalidates_four_matches(self):
        self.configure_project('from panel import render; self.assertEqual(render(1, 0), 0)', behavior.GOOD + '\n')
        self.rule['fault'] = dict(path='panel.py', op='return-argument', line=4, argument='snapshot')
        policy = str(self.args[-1])
        self.observer.write_text(behavior.OBSERVER + f'\nwith open({policy!r}, "a") as out: out.write(" ")\n')
        first = self.prepare()
        result = self.cli(*self.extra, '--managed', '--exercise', '--expect', first['subject'], code=3)
        self.assertEqual([run['status'] for run in result['runs']], ['MATCH'] * 4)
        self.assertEqual(result['assessment']['execution'], 'unknown')
        self.assertEqual(result['acceptance']['integration']['state'], 'stale')
        item, = result['acceptance']['behaviors']
        self.assertEqual(item['state'], 'unresolved')
        self.assertEqual(item['projectChallenge'], 'stale')
        self.assertEqual(item['observedRounds'], [])
        self.assertIn('指纹', item['next'])

    def test_project_blind_spot_is_not_supplemental_failure(self):
        self.configure_project('from panel import render; self.assertEqual(render(1, 1), 1)', behavior.GOOD + '\n')
        self.rule['fault'] = dict(path='panel.py', op='return-argument', line=4, argument='snapshot')
        first = self.prepare()
        result = self.cli(*self.extra, '--managed', '--exercise', '--expect', first['subject'], code=0)
        item, = result['acceptance']['behaviors']
        self.assertEqual((item['rule'], item['basis'], item['source']), ('S1', 'event-32', 'contract'))
        self.assertEqual(item['projectChallenge'], 'survived')
        self.assertEqual(item['supplemental'], 'verified')
        self.assertEqual(item['observedRounds'], ['fault', 'candidate', 'repeat'])
        self.assertEqual(item['state'], 'scenario-only')
        self.assertIn('PROJECT_BLIND_SPOT', item['gaps'])
        self.assertIn('断言', item['next'])
        self.assertNotIn('panel.py', str(item))
        self.assertEqual(result['assessment']['execution'], 'inventory-matched')

    def test_unresolved_basis_recovers_only_after_execution(self):
        self.provision()
        first = self.cli(*self.args08)
        pending, = first['acceptance']['behaviors']
        self.assertEqual((pending['behaviorId'], pending['state']), ('display', 'unresolved'))
        self.assertIn('OBSERVATION_REQUIRED', pending['gaps'])
        self.assertIn('观测', pending['next'])
        current = self.check_live(0)
        self.assertNotIn('_behaviorIds', current)
        row, = current['acceptance']['behaviors']
        self.assertEqual((row['behaviorId'], row['state']), ('display', 'verified'))
        self.assertEqual(row['projectChallenge'], 'not-run')
        self.assertEqual(current['acceptance']['integration']['state'], 'not-applicable')
        self.index.write_text('{"records":[]}')
        expired = self.cli(*self.args08, '--expect', current['subject'], '--exercise', code=3)
        stale, = expired['acceptance']['behaviors']
        self.assertEqual(stale['state'], 'unresolved')
        self.assertIn('STALE', stale['gaps'])
        self.assertIn('指纹', stale['next'])
        missing, = self.check_live(2)['acceptance']['behaviors']
        self.assertIn('BASIS_UNVERIFIED', missing['gaps'])
        self.assertIn('依据', missing['next'])

    def test_violation_preserves_missing_evidence(self):
        # Truncating a one-step receipt would leave it complete. Drop a real second observation.
        self.rule['cases']['inspect']['steps'].append(behavior.step(3, 3, 3))
        (self.new / 'panel.py').write_text(behavior.GOOD.replace('return fresh', 'return fresh or snapshot'))
        self.observer.write_text(behavior.OBSERVER.replace('events=events', 'events=events[:1]'))
        first = self.prepare()
        out = self.cli(*self.extra, '--expect', first['subject'], '--exercise', code=1)
        item, = out['acceptance']['behaviors']
        self.assertEqual(item['state'], 'violated')
        self.assertIn('OBSERVER_INCOMPLETE', item['gaps'])
        self.assertIn('修复', item['next'])
        self.assertNotIn('candidate', item['observedRounds'])
        self.assertGreater(item['differenceCount'], 0)

    def test_stale_report_preserves_historical_violation_separately(self):
        (self.old / 'panel.py').write_text(behavior.GOOD)
        (self.new / 'panel.py').write_text(behavior.BASE)
        self.observer.write_text(behavior.OBSERVER + f'\nwith open({str(self.spec)!r}, "a") as f: f.write(" ")\n')
        first = self.prepare()
        out = self.cli(*self.extra, '--expect', first['subject'], '--exercise', code=1)
        self.assertTrue({'RULE_VIOLATION', 'SUBJECT_CHANGED'} <= {f['code'] for f in out['findings']})
        item, = out['acceptance']['behaviors']
        self.assertEqual(item['state'], 'unresolved')
        self.assertEqual(item['historicalState'], 'violated')
        self.assertIn('STALE', item['gaps'])
        self.assertEqual(item['supplemental'], 'unknown')
        stale = self.cli(*self.extra, '--expect', out['subject'], '--exercise', code=3)
        self.assertIsNone(stale['acceptance']['behaviors'][0]['historicalState'])

    def test_text_keeps_axes_and_next_step(self):
        self.prepare()
        proc = subprocess.run([sys.executable, '-IB', behavior.CLI, *self.args, *self.extra],
                              cwd=self.home, text=True, capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        for label in ('工程：', '业务：', '项目测试：', '源码隐私：', '原测试', '补测', '下一步', 'event-32'):
            self.assertIn(label, proc.stdout)
        self.assertNotIn('panel.py', proc.stdout)
