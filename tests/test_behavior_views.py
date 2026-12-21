"""Synthetic evidence protocol, not a browser or device test."""
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skills/quality-first'
sys.path[:0] = [str(SKILL / 'pr'), str(SKILL / 'scripts')]
SCRIPT = SKILL / 'scripts/surface.py'

DRIVER = '''import hashlib, json, sqlite3, sys
from pathlib import Path
req = json.load(sys.stdin)
assert set(req) == {'cases', 'side', 'run', 'versions', 'files', 'capture'}
side = req['side']
sources = {}
if side != 'backend':
    lines = Path(req['files']['frontend']).read_text().splitlines()
    sources['visible'] = {name: {'label': label} for name, label in (s.split(',') for s in lines)}
if side != 'frontend':
    db = sqlite3.connect(Path(req['files']['backend']).as_uri() + '?mode=ro', uri=True)
    sources['storage'] = {name: {'units': n} for name, n in db.execute('select name, units from bins')}
    sources['response'] = json.loads(Path('response.json').read_bytes())
if side == 'integration':
    mode = Path('mode').read_text()
    if mode == 'omit': del sources['storage']
    if mode == 'invent': sources['storage']['archive']['units'] = 7
identity = dict(side=side, run=req['run'], versions=req['versions'], session='local',
                environment='host' if side == 'backend' else 'browser')
raw = json.dumps(dict(identity, sources=sources)).encode()
Path(req['capture']).write_bytes(raw)
print(json.dumps(dict(identity, sha256=hashlib.sha256(raw).hexdigest())))
'''

WITNESS = '''import csv, json, sqlite3, sys
from pathlib import Path
query = json.load(sys.stdin)
assert set(query) == {'cases', 'side', 'run', 'versions', 'files', 'channels'}
sources = {}
for channel in query['channels']:
    if channel == 'visible':
        with open(query['files']['frontend']) as stream:
            labels = dict(csv.reader(stream))
        sources[channel] = {case: dict(label=labels[case]) for case in query['cases']}
    elif channel == 'storage':
        con = sqlite3.connect(Path(query['files']['backend']).as_uri() + '?mode=ro', uri=True)
        sources[channel] = {}
        for case in query['cases']:
            units, = con.execute('select units from bins where name=?', (case,)).fetchone()
            sources[channel][case] = dict(units=units)
    else:
        with open('response.json') as journal:
            sources[channel] = json.load(journal)
print(json.dumps(dict(side=query['side'], run=query['run'], versions=query['versions'],
    environment='browser' if query['side'] != 'backend' else 'host', session='local', sources=sources)))
'''


def pin(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ViewEvidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        tools = self.root / 'tools'
        tools.mkdir()
        self.driver = tools / 'driver.py'
        self.driver.write_text(DRIVER, encoding='utf-8')
        self.witness = tools / 'witness.py'
        self.witness.write_text(WITNESS, encoding='utf-8')
        self.front = self.root / 'labels.csv'
        self.front.write_text('current,7 pcs\narchive,1 pc\n', encoding='utf-8')
        self.back = self.root / 'data.db'
        db = sqlite3.connect(self.back)
        try:
            db.execute('create table bins(name text primary key, units integer)')
            db.executemany('insert into bins values (?, ?)', [('current', 7), ('archive', 1)])
            db.commit()
        finally:
            db.close()
        (tools / 'response.json').write_text(
            '{"archive":{"frozen":true},"current":{"editable":true}}', encoding='utf-8')
        self.views = {
            'archive': {'visible': {'label': '1 pc'}, 'response': {'frozen': True}, 'storage': {'units': 1}},
            'current': {'visible': {'label': '7 pcs'}, 'response': {'editable': True}, 'storage': {'units': 7}},
        }
        self.plan = dict(platform='web', adapter=pin(self.driver), witness=pin(self.witness),
                         builds=dict(frontend=pin(self.front), backend=pin(self.back)),
                         changed=['current'], features=dict(current=['bins'], archive=['bins'], other=['menu']),
                         expectations=self.views)

    def invoke(self, code, mode='normal', raw=None):
        (self.driver.parent / 'mode').write_text(mode, encoding='utf-8')
        plan = self.root / 'plan.json'
        plan.write_text(raw or json.dumps(self.plan), encoding='utf-8')
        proc = subprocess.run([sys.executable, '-IB', SCRIPT, plan, self.driver, self.front, self.back,
                               '--witness', self.witness, '--plan-sha256', pin(plan)],
                              capture_output=True, timeout=15, env={'HOME': str(self.root)})
        report = json.loads(proc.stdout)
        self.assertEqual(proc.returncode, code, report.get('status'))
        self.assertIs(report['authorized'], False)
        self.assertIs(report['complete'], False)
        return report

    def test_views_bind_each_channel_to_its_affected_entry(self):
        report = self.invoke(0)
        self.assertEqual(report['status'], 'OBSERVATIONS_MATCH')
        self.assertEqual(report['affected'], ['archive', 'current'])
        self.assertEqual(report['expected'], self.views)
        self.assertEqual(report['layers']['integration']['sources']['storage']['archive'], {'units': 1})
        for layer in report['layers'].values():
            self.assertIn('independentSha256', layer)

    def test_views_reject_swapped_and_wrong_typed_values(self):
        self.views['archive']['visible']['label'] = '7 pcs'
        self.views['current']['visible']['label'] = '1 pc'
        self.views['archive']['storage']['units'] = True
        layers = self.invoke(1)['layers']
        self.assertEqual(layers['backend']['failed'], [dict(source='storage', case='archive',
                         check='units', expected=True, actual=1)])
        self.assertIs(type(layers['backend']['failed'][0]['actual']), int)
        self.assertCountEqual(layers['frontend']['failed'], [
            dict(source='visible', case='archive', check='label', expected='7 pcs', actual='1 pc'),
            dict(source='visible', case='current', check='label', expected='1 pc', actual='7 pcs')])
        self.assertEqual(len(layers['integration']['failed']), 3)

    def test_views_missing_or_unconfirmed_observations_are_not_violations(self):
        for mode in ('omit', 'invent'):
            with self.subTest(mode=mode):
                report = self.invoke(2, mode)
                self.assertEqual(report['layers']['integration']['status'], 'UNVERIFIED')
                self.assertEqual(report['layers']['backend']['status'], 'MATCH')

    def test_views_reject_invalid_plan_before_collection(self):
        archive = self.views['archive']
        invalid = [dict(self.plan, checks={'units': 1}), dict(self.plan, expectations={}),
                   dict(self.plan, expectations={'current': self.views['current']}),
                   dict(self.plan, expectations=dict(self.views, other=archive))]
        for view in ({'visible': {'label': '1 pc'}}, dict(archive, storage={}),
                     dict(archive, response={'frozen': []}), dict(archive, unknown={'key': 1})):
            invalid.append(dict(self.plan, expectations=dict(self.views, archive=view)))
        duplicate = json.dumps(self.plan).replace('"units": 1', '"units": 0, "units": 1')
        for raw in [duplicate, *map(json.dumps, invalid)]:
            with self.subTest(raw=raw):
                self.assertNotIn('layers', self.invoke(2, raw=raw))
