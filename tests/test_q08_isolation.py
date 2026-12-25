"""Exercise the reviewer-owned isolation boundary through the public export CLI."""
import json
import os
import shutil
import unittest
from unittest.mock import patch

import test_behavior as fixture
import test_q08_scope as scoped
from test_q08_scope import digest


class IsolationTest(unittest.TestCase):
    cli = fixture.Audit.cli
    prepare = fixture.Audit.prepare
    provision = scoped.Scope08Test.provision
    save_plan = scoped.Scope08Test.save_plan

    def setUp(self):
        fixture.Audit.setUp(self)
        for root in (self.old, self.new):
            (root / 'api').mkdir()
            (root / 'panel.py').rename(root / 'api/panel.py')
            (root / 'api/__init__.py').write_text('')
            (root / 'web').mkdir()
        (self.new / 'web/view.js').write_text('import "./missing.js";')
        entry = 'api/panel.py'
        self.rule.update(entry=entry, covers=[entry], fault=dict(path=entry, op='baseline'))
        self.marker = self.home / 'started'
        self.observer.write_text(fixture.OBSERVER.replace('from panel import', 'from api.panel import').replace(
            'source = Path', f'Path({str(self.marker)!r}).touch()\nassert not Path(request["root"], "web").exists()\nsource = Path'))
        self.left, self.right = self.home / 'left', self.home / 'right'
        self.manifest = self.home / 'isolation.json'
        env = patch.dict(os.environ, QF_ISOLATION_ENVIRONMENT='offline-11')
        env.start()
        self.addCleanup(env.stop)

    def setup_exports(self, package='api'):
        self.provision()
        for parent, child in [(self.old, self.left), (self.new, self.right)]:
            shutil.copytree(parent / package, child / package)
        self.options = [*self.args08, '--isolation-plan', self.manifest,
                        '--scope-before', self.left, '--scope-after', self.right]
        self.parent = self.cli()
        graph = {f'{package}/panel.py': [], f'{package}/__init__.py': []}
        self.data = dict(package=package, parentBase=self.parent['base'], parentTree=self.parent['tree'],
                         basis=self.idx_pin, policy=None, environment='offline-11',
                         conditions=dict(offline=True, synthetic=True, credentialFree=True, bounded=True),
                         dependencies=dict(before=graph, after=graph.copy(), shared=[]))
        self.pin_exports()

    def pin_exports(self):
        self.args = [self.right, '--before', self.left]
        scope = self.cli()
        self.args = [self.new, '--before', self.old]
        self.data.update(scopeBase=scope['base'], scopeTree=scope['tree'])
        self.pin()

    def pin(self):
        self.manifest.write_text(json.dumps(self.data))
        os.environ['QF_TRUSTED_ISOLATION_SHA256'] = digest(self.manifest.read_bytes())

    def test_isolated_scope(self):
        self.setup_exports()
        whole = self.cli(*self.args08)
        self.assertFalse(self.cli(*self.args08, '--expect', whole['subject'], '--exercise')['business']['executed'])
        self.assertFalse(self.marker.exists())
        pre = self.cli(*self.options)
        self.assertIn('isolated', pre)
        self.assertFalse(self.marker.exists())
        self.assertNotEqual(pre['subject'], whole['subject'])
        result = self.cli(*self.options, '--expect', pre['subject'], '--exercise')
        self.assertTrue(self.marker.exists())
        self.assertEqual(result['isolated'], [dict(behaviorId='display', parentTree=self.parent['tree'],
                         scopeTree=self.data['scopeTree'], state='verified', blockedBy=[])])
        self.assertEqual(result['assessment']['business'], 'unknown')
        self.assertEqual(result['scopeAssessment']['overall'], 'unresolved')
        self.assertEqual(result['status'], 'UNVERIFIED')
        self.assertIn('UNRESOLVED_IMPORT', {f['code'] for f in result['findings']})
        self.assertEqual(len(result['business']['rules'][0]['rounds']), 3)
        self.assertNotIn('panel.py', str(result))

    def blocked(self, reason, code=2, pin=None):
        result = self.cli(*self.options, '--exercise', '--expect', pin or '1' * 64, code=code)
        self.assertFalse(self.marker.exists())
        self.assertIn(reason, {f['code'] for f in result['findings']})
        self.assertIn(reason, result['isolated'][0]['blockedBy'])
        self.assertEqual(result['isolated'][0]['state'], 'unresolved')

    def test_dependency_and_environment_must_be_proven(self):
        self.setup_exports()
        good = self.cli(*self.options)['subject']
        del os.environ['QF_TRUSTED_ISOLATION_SHA256']
        self.blocked('ISOLATION_UNTRUSTED', pin=good)
        self.pin()
        del os.environ['QF_ISOLATION_ENVIRONMENT']
        self.blocked('ISOLATION_ENVIRONMENT', pin=good)
        os.environ['QF_ISOLATION_ENVIRONMENT'] = 'offline-11'
        self.data['conditions']['offline'] = 1
        self.pin()
        self.blocked('ISOLATION_ENVIRONMENT')
        self.data['conditions']['offline'] = True
        self.data['dependencies']['shared'] = ['unknown']
        self.pin()
        self.blocked('ISOLATION_DEPENDENCY')
        self.data['dependencies']['shared'] = []
        del self.data['dependencies']['before']['api/__init__.py']
        self.pin()
        self.blocked('ISOLATION_DEPENDENCY')

    def test_even_repinned_subset_or_mode_change_is_not_the_package(self):
        self.setup_exports()
        (self.left / 'api/__init__.py').unlink()
        del self.data['dependencies']['before']['api/__init__.py']
        self.pin_exports()
        self.blocked('ISOLATION_BOUNDARY')
        (self.left / 'api/__init__.py').write_text('')
        self.data['dependencies']['before']['api/__init__.py'] = []
        (self.right / 'api/__init__.py').chmod(0o755)
        self.pin_exports()
        self.blocked('ISOLATION_BOUNDARY')

    def test_old_only_shared_import_is_not_independent(self):
        (self.old / 'shared.py').write_text('rate = 1')
        (self.old / 'api/__init__.py').write_text('import shared')
        self.setup_exports()
        self.blocked('ISOLATION_DEPENDENCY')

    def test_unchanged_parent_private_path_prevents_launch(self):
        for root in (self.old, self.new):
            (root / 'web/.env').write_text('synthetic')
        self.setup_exports()
        self.blocked('UNSAFE_SNAPSHOT', code=1)

    def test_old_only_parent_binary_prevents_launch(self):
        (self.old / 'web/old.bin').write_bytes(b'\x00')
        self.setup_exports()
        self.blocked('UNSAFE_SNAPSHOT', code=1)

    def test_preflight_drift(self):
        self.setup_exports()
        pin = self.cli(*self.options)['subject']
        (self.right / 'api/panel.py').write_text(fixture.BASE)
        self.blocked('ISOLATION_STALE', code=3, pin=pin)

    def test_drift_inside_observation_retires_local_result(self):
        path = str(self.left / 'api/__init__.py')
        with self.observer.open('a') as source:
            source.write(f'\nPath({path!r}).write_text("# changed")\n')
        self.setup_exports()
        pre = self.cli(*self.options)
        out = self.cli(*self.options, '--exercise', '--expect', pre['subject'], code=3)
        self.assertTrue(self.marker.exists())
        self.assertEqual(out['isolated'][0]['state'], 'unresolved')
        self.assertIn('ISOLATION_STALE', out['isolated'][0]['blockedBy'])
        self.assertEqual(out['scopeAssessment']['verified'], [])
        self.assertEqual(out['business']['rules'][0]['state'], 'unknown')

    def test_local_violation_still_blocks(self):
        (self.old / 'api/panel.py').write_text(fixture.GOOD)
        (self.new / 'api/panel.py').write_text(fixture.BASE)
        self.setup_exports()
        pre = self.cli(*self.options)
        out = self.cli(*self.options, '--exercise', '--expect', pre['subject'], code=1)
        self.assertEqual(out['isolated'][0]['state'], 'violated')
        self.assertEqual(out['assessment']['business'], 'violated')
        self.assertEqual(out['status'], 'BLOCK')

    def test_missing_baseline_dependency_in_fault_mix_is_rejected_before_launch(self):
        (self.old / 'api/helper.py').write_text('rate = 3')
        (self.old / 'api/panel.py').write_text('from .helper import rate\n' + fixture.BASE)
        self.setup_exports()
        self.data['dependencies']['before'].update({'api/helper.py': [], 'api/panel.py': ['api/helper.py']})
        self.pin()
        self.blocked('ISOLATION_DEPENDENCY')

    def test_shared_contract_is_not_independent(self):
        self.setup_exports()
        policy = self.home / 'policy.json'
        policy.write_text(json.dumps(dict(schema=1, contracts={'shared': dict(
            providers=['api/panel.py'], consumers=['web/view.js'])})))
        self.options.extend(['--policy', policy])
        self.data['policy'] = digest(policy.read_bytes())
        self.pin()
        self.blocked('ISOLATION_DEPENDENCY')

    def test_valid_scope_without_other_gaps_still_not_full_validation(self):
        for root in (self.old, self.new):
            (root / 'web/view.js').write_text('const next = 1;')
        self.setup_exports()
        pre = self.cli(*self.options)
        out = self.cli(*self.options, '--exercise', '--expect', pre['subject'])
        self.assertEqual(out['isolated'][0]['state'], 'verified')
        self.assertEqual(out['assessment']['business'], 'unknown')
        self.assertEqual(out['scopeAssessment']['overall'], 'unresolved')
        self.assertEqual([f['code'] for f in out['findings'] if f['level'] == 'gap'], ['ISOLATED_ONLY'])

    def test_manifest_changed_during_observation_invalidates_evidence(self):
        with self.observer.open('a') as source:
            source.write(f'\nwith open({str(self.manifest)!r}, "a") as f: f.write(" ")\n')
        self.setup_exports()
        pre = self.cli(*self.options)
        out = self.cli(*self.options, '--exercise', '--expect', pre['subject'], code=3)
        self.assertTrue(self.marker.exists())
        self.assertEqual(out['isolated'][0]['state'], 'unresolved')
        self.assertIn('ISOLATION_STALE', out['isolated'][0]['blockedBy'])
        self.assertEqual(out['scopeAssessment']['verified'], [])

    def test_rejection_keeps_behavior_id_and_never_echoes_internal_fields(self):
        self.setup_exports()
        self.manifest.write_text('{"package":"api","package":"web"}')
        out = self.cli(*self.options)
        self.assertNotIn('_behaviorIds', out)
        self.assertEqual(out['isolated'][0]['blockedBy'], ['INVALID_ISOLATION'])
        self.assertEqual(out['acceptance']['behaviors'][0]['behaviorId'], 'display')

    def test_parent_file_read_fallback_must_not_run(self):
        for root in (self.old, self.new):
            (root / 'web/rate.txt').write_text('9')
        (self.new / 'api/panel.py').write_text(fixture.GOOD.replace('    return fresh', '''    try:
        return int(open(__file__.rsplit('/', 2)[0] + '/web/rate.txt').read())
    except FileNotFoundError:
        return fresh'''))
        self.setup_exports()
        pre = self.cli(*self.options)
        self.blocked('ISOLATION_DEPENDENCY', pin=pre.get('subject'))

    def test_missing_relative_import_is_not_proved_by_package_init(self):
        for root in (self.old, self.new):
            with (root / 'api/panel.py').open('a') as source:
                source.write('\ntry:\n    from . import missing\nexcept ImportError:\n    pass\n')
        self.setup_exports()
        for version in ('before', 'after'):
            self.data['dependencies'][version]['api/panel.py'] = ['api/__init__.py']
        self.pin()
        pre = self.cli(*self.options)
        self.blocked('ISOLATION_DEPENDENCY', pin=pre.get('subject'))

    def test_stdlib_package_name_denied_even_without_imports(self):
        for root in (self.old, self.new):
            (root / 'api').rename(root / 'os')
        self.rule.update(entry='os/panel.py', covers=['os/panel.py'], fault=dict(path='os/panel.py', op='baseline'))
        self.setup_exports(package='os')
        pre = self.cli(*self.options)
        self.blocked('ISOLATION_DEPENDENCY', pin=pre.get('subject'))

    def test_namespace_package_without_initializer_denied(self):
        for root in (self.old, self.new):
            (root / 'api/__init__.py').unlink()
        self.setup_exports()
        for version in ('before', 'after'):
            del self.data['dependencies'][version]['api/__init__.py']
        self.pin()
        pre = self.cli(*self.options)
        self.blocked('ISOLATION_DEPENDENCY', pin=pre.get('subject'))
