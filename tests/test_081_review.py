"""Black-box regression tests for the real CLI; no installed skill or remote refs."""
import hashlib
import json
import os
import unittest
from unittest.mock import patch

import test_behavior as fixture
import test_pr_review as pr
import test_q08_isolation as local
import test_q08_scope as scope


class IndexReview(unittest.TestCase):
    setUp = pr.ReviewTest.setUp
    git = pr.ReviewTest.git
    commit = pr.ReviewTest.commit
    run_cli = pr.ReviewTest.run_cli

    def test_same_bytes_changed_index(self):
        for path in ('reader.py', 'producer.py'):
            with (self.root / path).open('a') as f:
                f.write('# added\n')
        args = [self.root, '--worktree']
        first = self.run_cli(2, *args, '--brief')
        detail = ['--detail', first['groups'][0]['id'], '--expect', first['subject']]
        self.assertTrue(self.run_cli(2, *args, *detail)['items'])
        self.git('add', 'reader.py')
        self.assertNotIn('items', self.run_cli(3, *args, *detail))
        second = self.run_cli(2, *args)
        self.git('reset', '-q', 'HEAD', '--', 'reader.py')
        self.git('add', 'producer.py')
        third = self.run_cli(2, *args)
        self.assertEqual(second['local'], third['local'])
        self.assertNotEqual(second['subject'], third['subject'])


class Eligibility(unittest.TestCase):
    setUp = fixture.Audit.setUp
    prepare = fixture.Audit.prepare
    exercise = fixture.Audit.exercise
    cli = fixture.Audit.cli

    def test_production_module_is_not_exempt(self):
        (self.new / 'testament.py').write_text('def price(a, b): return a + b\n')
        report = self.exercise(2)
        self.assertEqual(report['assessment']['business'], 'unknown')
        self.assertIn('UNMAPPED_BEHAVIOR', [f['code'] for f in report['findings']])

    def test_release_and_decision(self):
        for view in [self.cli(), self.cli('--brief'), self.cli('--sites')]:
            self.assertEqual(view['release'], '1.1.0-rc.1')
            self.assertRegex(view['build'], '^[a-f0-9]{64}$')
            self.assertEqual(view['assessment']['coverage'], 'unresolved')
        out = self.exercise()
        self.assertEqual(out['assessment']['coverage'], 'scenario-only')
        self.assertEqual(out['assessment']['claims'], 'not-checked')
        self.cli(*self.extra, '--exercise', '--expect', out['subject'], '--strict', code=3)
        pre = self.cli(*self.extra, '--strict')
        denied = self.cli(*self.extra, '--exercise', '--expect', pre['subject'], '--strict')
        self.assertIn('SCOPE_REQUIRED', [r['code'] for r in denied['findings']])
        self.assertFalse(denied.get('business', {}).get('executed'))

    def test_external_confirmation_and_conflict(self):
        path = self.home / 'bundle'
        (self.old / 'panel.py').write_text(fixture.GOOD)
        subject = self.cli(code=0)['subject']
        args = ['--reconcile', path, '--expect', subject]
        for value in (7, 0):
            index = {'subject': subject}
            docs = dict(plan=dict(subject=subject, source='contract', mode='each', expected={'A': [7]}),
                        trace=dict(subject=subject, source='observer', observed={'A': [value]}),
                        claims={'A': ['ok', 7, 'equal']})
            for k, doc in docs.items():
                p = self.home / k
                p.write_text(json.dumps(doc))
                index[k] = dict(path=k, sha256=hashlib.sha256(p.read_bytes()).hexdigest())
            path.write_text(json.dumps(index))
            self.assertEqual(self.cli(*args)['assessment']['claims'], 'unresolved')
            with patch.dict(os.environ, QF_TRUSTED_RECONCILE_SHA256=hashlib.sha256(path.read_bytes()).hexdigest()):
                out = self.cli(*args, code=0 if value else 1)
                self.assertEqual(out['reconciliation']['status'], 'MATCH' if value else 'BLOCK')
                self.assertEqual(out['assessment']['claims'], 'matched' if value else 'unresolved')
                if not value:
                    self.assertEqual(out['assessment']['business'], 'violated')
                self.assertFalse(out['authorized'])


class StaleObserver(unittest.TestCase):
    setUp = local.IsolationTest.setUp
    cli = local.IsolationTest.cli
    prepare = local.IsolationTest.prepare
    provision = local.IsolationTest.provision
    save_plan = local.IsolationTest.save_plan
    setup_exports = local.IsolationTest.setup_exports
    pin = local.IsolationTest.pin
    pin_exports = local.IsolationTest.pin_exports

    def test_stale_observer_retains_only_trusted_names(self):
        self.setup_exports()
        pin = self.cli(*self.options)['subject']
        self.observer.write_text('# changed')
        result = self.cli(*self.options, '--expect', pin, '--exercise', code=3)
        self.assertFalse(self.marker.exists())
        self.assertEqual(result['isolated'][0]['blockedBy'], ['BEHAVIOR_STALE'])
        item, = result['acceptance']['behaviors']
        self.assertEqual((item['behaviorId'], item['state']), ('display', 'unresolved'))
        self.assertIn('BEHAVIOR_STALE', item['gaps'])
        self.item['id'] = 'forged'
        self.save_plan()
        self.assertNotIn('forged', str(self.cli(*self.options, code=3)))


class StrictReview(unittest.TestCase):
    setUp = fixture.Audit.setUp
    cli = fixture.Audit.cli
    prepare = fixture.Audit.prepare
    provision = scope.Scope08Test.provision
    save_plan = scope.Scope08Test.save_plan

    def test_strict_requires_expected_targets_not_a_coincidental_match(self):
        self.provision()
        args = [*self.args08, '--strict']
        pin = self.cli(*args)['subject']
        run = [*args, '--exercise', '--expect', pin]
        no_claims = self.cli(*run)
        self.assertFalse(no_claims['business']['executed'])
        self.verify_bundle(pin, run, [('other', 0, 2), ('display', 7, 2), ('display', 0, 0)])

    def test_incomplete_scope_stops_before_execution(self):
        with (self.new / 'panel.py').open('a') as file:
            file.write('def cost(x): return x + 1\n')
        self.provision()
        args = [*self.args08, '--strict']
        pin = self.cli(*args)['subject']
        self.verify_bundle(pin, [*args, '--exercise', '--expect', pin], [('display', 0, 2)], incomplete=True)

    def verify_bundle(self, pin, run, cases, incomplete=False):
        path = self.home / 'bundle'
        for key, value, code in cases:
            index = dict(subject=pin)
            docs = dict(plan=dict(subject=pin, source='contract', mode='each', expected={key: [value]}),
                        trace=dict(subject=pin, source='observer', observed={key: [value]}),
                        claims={key: ['ok', value, 'equal']})
            for k, doc in docs.items():
                p = self.home / ('check-' + k)
                p.write_text(json.dumps(doc))
                index[k] = dict(path=p.name, sha256=hashlib.sha256(p.read_bytes()).hexdigest())
            path.write_text(json.dumps(index))
            anchor = hashlib.sha256(path.read_bytes()).hexdigest()
            with patch.dict(os.environ, QF_TRUSTED_RECONCILE_SHA256=anchor):
                data = self.cli(*run, '--reconcile', path, code=code)
                self.assertEqual(data['version'], data['release'])
                self.assertEqual(data['business']['executed'], code == 0)
                self.assertEqual(data['assessment']['claims'], 'matched' if not code or incomplete else 'unresolved')
                if not code:
                    self.assertEqual(data['assessment']['coverage'], 'scope-verified')
                    self.assertFalse(data['authorized'])
