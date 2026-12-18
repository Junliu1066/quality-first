import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'skills/quality-first/scripts/surface.py'
# A protocol fixture, never a device test. Observations are distinct from the plan.
DRIVER = '''import hashlib, json, sys
from pathlib import Path
req = json.load(sys.stdin)
side = req['side']
mode = Path('mode').read_text()
if mode == 'absent' and side == 'frontend': sys.exit(2)
values = {'active':1800, 'afterSwap':1800, 'afterSave':1800, 'intake':600,
          'return':1800, 'restart':1800, 'tomorrow':2100, 'unplanned':None}
if mode == 'broken' and side == 'frontend': values['restart'] = None
if mode == 'write' and side == 'backend': values['intake'] = 700
if mode == 'type': values['active'] = '1800'
if mode == 'missing': del values['tomorrow']
if mode == 'nan': values['tomorrow'] = float('nan')
if mode == 'skip': values['tomorrow'] = 'SKIPPED'
if mode == 'stale': req['run'] = 'previous'
if mode == 'edit': Path(req['files']['backend']).write_text('changed')
rows = {case:dict(values) for case in req['cases']}
if mode == 'omit': rows.pop(next(iter(rows)))
if mode == 'claim': rows = {key:'已检查' for key in rows}
identity = {'run':req['run'], 'side':side, 'versions':req['versions'],
            'environment':'host' if side == 'backend' or mode == 'host' else 'browser',
            'session':'fixture-01'}
if mode == 'device': identity['environment'] = 'emulator'
if mode == 'session' and side == 'integration': identity['session'] = 'another'
if mode == 'receipt_only':
    print(json.dumps(dict(identity, observations=rows)))
    sys.exit(0)
channels = {'backend':['storage','response'], 'frontend':['visible'],
            'integration':['visible','storage','response']}[side]
sources = {key:json.loads(json.dumps(rows)) for key in channels}
if side == 'integration':
    if mode == 'cross': sources['response']['coach']['active'] = 0
    if mode == 'omit_storage': del sources['storage']
    if mode == 'both': sources['visible']['home']['active'] = sources['visible']['coach']['active'] = 0
    if mode == 'mix': identity['run'] = 'stale'
    if mode == 'invented': sources['storage']['coach']['active'] = 1800
raw = json.dumps(dict(identity, sources=sources)).encode()
path = Path(req['capture'])
if mode == 'link': path.symlink_to('mode')
elif mode != 'missing_file': path.write_bytes(raw + (b' ' if mode == 'tamper' else b''))
print(json.dumps(dict(identity, sha256=hashlib.sha256(raw).hexdigest())))
'''

# Only tests the verifier protocol. The real browser test uses the HTTP server's journal
# and the browser process's own trace instead of these synthetic observations.
WITNESS = '''import json, sys
from pathlib import Path
req = json.load(sys.stdin)
mode = Path('mode').read_text()
side = req['side']
values = dict(active=1800, afterSwap=1800, afterSave=1800, intake=600, **{'return':1800},
              restart=1800, tomorrow=2100, unplanned=None)
if mode == 'broken' and side == 'frontend': values['restart'] = None
if mode == 'write' and side == 'backend': values['intake'] = 700
if mode == 'type': values['active'] = '1800'
sources = {key: {c:dict(values) for c in req['cases']} for key in req['channels']}
if side == 'integration':
    if mode == 'cross': sources['response']['coach']['active'] = 0
    if mode == 'both': sources['visible']['home']['active'] = sources['visible']['coach']['active'] = 0
    if mode == 'invented': sources['storage']['coach']['active'] = 0
print(json.dumps(dict(run=req['run'], versions=req['versions'], side=side,
    session='fixture-01', environment='host' if side == 'backend' else 'browser', sources=sources)))
'''


class SurfaceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.driver = self.base / 'driver.py'
        self.driver.write_text(DRIVER)
        self.witness = self.base / 'witness.py'
        self.witness.write_text(WITNESS)
        self.policy = self.base / 'plan.json'
        self.front, self.back = self.base / 'app', self.base / 'server'
        self.front.write_text('frontend v1')
        self.back.write_text('backend v2')
        self.plan = {'adapter': hashlib.sha256(DRIVER.encode()).hexdigest(),
                     'witness': hashlib.sha256(WITNESS.encode()).hexdigest(),
                     'platform': 'web', 'changed': ['card'],
                     'builds': {'frontend': hashlib.sha256(self.front.read_bytes()).hexdigest(),
                                'backend': hashlib.sha256(self.back.read_bytes()).hexdigest()},
                     'features': {'card': ['meal'], 'plan': ['meal', 'goal'],
                                  'home': ['goal'], 'coach': ['goal'], 'other': ['avatar']},
                     'checks': {'active': 1800, 'afterSwap': 1800, 'afterSave': 1800,
                                'intake': 600, 'return': 1800, 'restart': 1800,
                                'tomorrow': 2100, 'unplanned': None}}

    def test_cannot_trust_a_plan_that_pins_itself(self):
        (self.base / 'mode').write_text('normal')
        self.policy.write_text(json.dumps(self.plan))
        proc = subprocess.run([sys.executable, '-IB', SCRIPT, self.policy, self.driver,
                               self.front, self.back], capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(json.loads(proc.stdout)['status'], 'UNVERIFIED')

    def test_discovery_uses_same_transitive_scope(self):
        sys.path.insert(0, str(SCRIPT.parent))
        self.addCleanup(sys.path.pop, 0)
        from surface_plan import expand
        self.assertEqual(expand(self.plan['features'], ['card']), ['card', 'coach', 'home', 'plan'])

    def test_adapter_alone_cannot_supply_every_channel(self):
        self.assertEqual(self.invoke('normal', 2, witness=False)['reason'], 'INDEPENDENT_CAPTURE_REQUIRED')
        self.assertEqual(self.invoke('invented', 2)['layers']['integration']['status'], 'UNVERIFIED')
        self.witness.write_text(DRIVER)
        self.assertEqual(self.invoke('normal', 2)['status'], 'UNVERIFIED')

    def test_live_trace_refuses_conflicting_json(self):
        sys.path.insert(0, str(ROOT / 'examples/live'))
        self.addCleanup(sys.path.pop, 0)
        from witness import original
        with self.assertRaises(ValueError):
            original('{"target":0,"target":1800}')

    def invoke(self, mode, code, pin=None, witness=True):
        (self.base / 'mode').write_text(mode)
        self.policy.write_text(json.dumps(self.plan))
        pin = pin or hashlib.sha256(self.policy.read_bytes()).hexdigest()
        args = [sys.executable, '-IB', SCRIPT, self.policy, self.driver,
                self.front, self.back, '--plan-sha256', pin]
        if witness:
            args.extend(['--witness', self.witness])
        proc = subprocess.run(args, capture_output=True, timeout=15)
        self.assertTrue(proc.stdout, proc.stderr)
        self.assertEqual(proc.returncode, code, proc.stdout)
        result = json.loads(proc.stdout)
        self.assertIs(result['authorized'], False)
        return result

    def test_transitive_pages_and_three_layers(self):
        report = self.invoke('normal', 0)
        self.assertEqual(report['affected'], ['card', 'coach', 'home', 'plan'])
        self.assertEqual(set(report['layers']), {'frontend', 'backend', 'integration'})
        self.assertEqual(report['layers']['frontend']['environment'], 'browser')
        self.assertEqual(set(report['layers']['integration']['sources']), {'visible', 'response', 'storage'})
        self.assertEqual(report['layers']['frontend']['observations']['home']['tomorrow'], 2100)
        self.assertNotEqual(report['run'], self.invoke('normal', 0)['run'])

    def test_regressions_block_the_correct_side(self):
        for mode, side in [('broken', 'frontend'), ('write', 'backend')]:
            with self.subTest(mode=mode):
                report = self.invoke(mode, 1)
                self.assertEqual(report['status'], 'BLOCK')
                self.assertEqual([k for k, v in report['layers'].items() if v['failed']], [side])
        self.assertEqual(self.invoke('type', 1)['status'], 'BLOCK')

    def test_unknown_is_not_pass(self):
        for mode in ('absent', 'missing', 'claim', 'omit', 'host', 'stale', 'nan', 'skip'):
            with self.subTest(mode=mode):
                self.assertEqual(self.invoke(mode, 2)['status'], 'UNVERIFIED')

    def test_original_and_build_pin_are_mandatory(self):
        for mode in ('receipt_only', 'link', 'tamper', 'missing_file', 'session', 'mix', 'omit_storage'):
            with self.subTest(mode=mode):
                self.assertEqual(self.invoke(mode, 2)['status'], 'UNVERIFIED')
        self.assertEqual(self.invoke('normal', 2, 'a' * 64)['status'], 'UNVERIFIED')
        self.front.write_text('old build')
        self.assertEqual(self.invoke('normal', 3)['status'], 'STALE')

    def test_mobile_requires_device_observation(self):
        self.plan.update(platform='android', devicePlan='0' * 64)
        self.assertEqual(self.invoke('device', 2)['status'], 'UNVERIFIED')

    def test_integration_requires_separate_sources_and_independent_expectations(self):
        report = self.invoke('cross', 1)
        self.assertEqual(report['layers']['integration']['failed'], [dict(
            source='response', case='coach', check='active', expected=1800, actual=0)])
        self.assertEqual(report['layers']['frontend']['status'], 'MATCH')
        self.assertEqual(report['layers']['backend']['status'], 'MATCH')
        failed = self.invoke('both', 1)['layers']['integration']['failed']
        self.assertEqual([x['case'] for x in failed], ['coach', 'home'])

    def test_drift_and_wrong_adapter(self):
        self.assertEqual(self.invoke('edit', 3)['status'], 'STALE')
        self.back.write_text('backend v2')
        self.driver.write_text('raise RuntimeError()')
        self.assertEqual(self.invoke('normal', 2)['status'], 'UNVERIFIED')

    def test_scope_cannot_be_empty(self):
        for changed in ([], ['unknown']):
            self.plan['changed'] = changed
            self.assertEqual(self.invoke('normal', 2)['status'], 'UNVERIFIED')
