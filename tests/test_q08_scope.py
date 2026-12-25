"""Test the public scoped review with real, isolated synthetic behavior receipts."""
import hashlib
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import test_behavior as fixture

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'skills/quality-first' / d) for d in ('pr', 'scripts')]
import scope08  # noqa: E402


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Scope08Test(unittest.TestCase):
    setUp = fixture.Audit.setUp
    cli = fixture.Audit.cli
    prepare = fixture.Audit.prepare

    def pair(self, before, after):
        return {'before': {'app.py': before.encode()}, 'after': {'app.py': after.encode()},
                'base': 'a' * 40, 'tree': 'b' * 64, 'head': 'c' * 40}

    def test_inventory_splits_two_changed_functions(self):
        old = 'def deliver(item):\n    return item\n\ndef price(qty, rate):\n    return qty * rate\n'
        new = old.replace('qty * rate', 'qty + rate')
        rows = scope08.inventory(self.pair(old, new))
        self.assertEqual([row['symbol'] for row in rows], ['price'])
        self.assertEqual(rows[0]['path'], 'app.py')
        self.assertEqual(rows[0]['range'], [4, 5])
        self.assertEqual(len(rows[0]['siteId']), 64)

    def provision(self):
        self.prepare()
        preview = self.cli(*self.extra, '--sites', '--locations')
        self.sites = preview['sites']
        ids = [s['siteId'] for s in self.sites if s['symbol'] == 'render']
        self.assertEqual(len(ids), 1)
        data = {'id': 'display', 'sites': ids, 'rule': self.rule, 'schema': 1,
                'observer': digest(self.observer.read_bytes())}
        expected = digest(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode())
        record = dict(rule='S1', basis='event-32', expectedDigest=expected)
        self.item = dict(record, id='display', sites=ids)
        self.plan = self.home / 'scope.json'
        self.index = self.home / 'basis.json'
        self.index.write_text(json.dumps(dict(records=[record])))
        self.idx_pin = digest(self.index.read_bytes())
        self.tree = preview['tree']
        self.save_plan()
        self.args08 = [*self.extra, '--scope-plan', self.plan, '--basis-index', self.index]
        env = patch.dict(os.environ, QF_TRUSTED_BASIS_SHA256=self.idx_pin)
        env.start()
        self.addCleanup(env.stop)

    def save_plan(self):
        self.plan.write_text(json.dumps(dict(tree=self.tree, items=[self.item])))

    def check_live(self, code):
        pre = self.cli(*self.args08)
        self.assertEqual(pre['scopeAssessment']['verified'], [])
        return self.cli(*self.args08, '--expect', pre['subject'], '--exercise', code=code)

    def test_unassigned_behavior_stays_unresolved_even_with_verified_neighbor(self):
        for folder, sign in [(self.old, '*'), (self.new, '+')]:
            (folder / 'price.py').write_text(f'def price(qty, rate):\n    return qty {sign} rate\n')
        self.provision()
        result = self.check_live(2)['scopeAssessment']
        self.assertEqual(result['verified'], ['display'])
        self.assertEqual(result['unmappedSites'], [s['siteId'] for s in self.sites if s['symbol'] == 'price'])
        self.assertEqual(result['overall'], 'unresolved')

    def test_same_file_gap(self):
        for folder, sign in [(self.old, '*'), (self.new, '+')]:
            with (folder / 'panel.py').open('a') as stream:
                stream.write(f'\ndef price(qty, rate):\n    return qty {sign} rate\n')
        self.provision()
        out = self.check_live(2)
        self.assertEqual(out['assessment']['business'], 'unknown')
        self.assertEqual(out['scopeAssessment']['verified'], ['display'])
        price, = [s for s in self.sites if s['symbol'] == 'price']
        self.assertEqual(out['scopeAssessment']['unmappedSites'], [price['siteId']])
        self.assertNotIn('panel.py', str(out))
        self.item['sites'].append(price['siteId'])
        self.save_plan()
        self.assertFalse(self.check_live(2)['business']['executed'])

    def test_model_invented_basis_cannot_verify_behavior(self):
        self.provision()
        self.index.write_text('{"records":[]}')
        os.environ['QF_TRUSTED_BASIS_SHA256'] = digest(self.index.read_bytes())
        report = self.check_live(2)
        self.assertEqual(report['scopeAssessment']['unresolved'], ['display'])
        self.assertFalse(report['business']['executed'])

    def test_untrusted_basis(self):
        self.provision()
        del os.environ['QF_TRUSTED_BASIS_SHA256']
        self.assertFalse(self.check_live(2)['business']['executed'])
        os.environ['QF_TRUSTED_BASIS_SHA256'] = self.idx_pin
        self.rule['cases']['inspect']['steps'][0]['input']['last'] = 42
        self.prepare()
        self.assertFalse(self.check_live(2)['business']['executed'])

    def test_stale_tree_rejects_plan(self):
        self.provision()
        self.tree = 'f' * 64
        self.save_plan()
        self.assertEqual(self.cli(*self.args08, code=3)['status'], 'STALE')

    def test_observation_required(self):
        self.provision()
        self.assertEqual(self.cli(*self.args08)['scopeAssessment']['overall'], 'unresolved')
        out = self.check_live(0)
        self.assertEqual(out['scopeAssessment']['overall'], 'verified')
        self.assertEqual(out['scopeAssessment']['verified'], ['display'])
        self.assertEqual(len(out['business']['rules'][0]['rounds']), 3)
        self.index.write_text(self.index.read_text() + ' ')
        out = self.cli(*self.args08, '--expect', out['subject'], '--exercise', code=3)
        self.assertFalse(out['business']['executed'])
        self.assertEqual(out['scopeAssessment']['verified'], [])

    def test_actual_violation(self):
        (self.old / 'panel.py').write_text(fixture.GOOD)
        (self.new / 'panel.py').write_text(fixture.BASE)
        self.provision()
        out = self.check_live(1)
        self.assertEqual(out['scopeAssessment']['violated'], ['display'])
        self.assertEqual(out['scopeAssessment']['overall'], 'violated')

    def test_unsafe_inputs(self):
        self.provision()
        for raw in ['{}', 'null', '{"records":[],"records":[]}', '{"records":[null]}']:
            self.index.write_text(raw)
            self.assertIn('INVALID_SCOPE', [f['code'] for f in self.cli(*self.args08)['findings']])
        self.index.unlink()
        self.index.symlink_to(self.spec)
        self.assertIn('INVALID_SCOPE', [f['code'] for f in self.cli(*self.args08)['findings']])
        self.assertIn('INVALID_SCOPE', [f['code'] for f in self.cli(*self.args08[:-1], self.new / 'panel.py')['findings']])

    def test_deleted_fallback_and_module(self):
        pair = self.pair('X = 1\ndef old(): pass\n', 'X = 2\n')
        pair['after'].update({'page.js': b'let x = 1', 'bad.py': b'def ('})
        rows = scope08.inventory(pair)
        self.assertEqual(len(rows), 4)
        self.assertEqual(len({s['siteId'] for s in rows}), 4)
        self.assertEqual({s['kind'] for s in rows}, {'module', 'deleted', 'hunk'})
        self.assertTrue(all(s['kind'] == 'module' or s['unresolved'] for s in rows))

    def test_qualified_names_and_privacy(self):
        code = 'class A:\n    def get(self): return 1\nclass B:\n    def get(self): return 2\n'
        (self.old / 'panel.py').write_text(code)
        (self.new / 'panel.py').write_text(code.replace('return 1', 'return 3'))
        local = self.cli('--sites', '--locations')['sites']
        self.assertEqual([s['symbol'] for s in local], ['A.get'])
        self.assertNotIn('A.get', str(self.cli('--sites')))
        self.assertEqual(self.cli('--sites')['sites'][0]['siteId'], local[0]['siteId'])

    def test_reorder_alongside_edit(self):
        x, y = 'def x(): pass\n', 'def y(): pass\n'
        pair = self.pair(x + y + 'def z(): return 1\n', y + x + 'def z(): return 2\n')
        self.assertEqual({s['symbol'] for s in scope08.inventory(pair)}, {'x', 'y', 'z'})

    def test_nested_move_changes_default(self):
        start = 'def price():\n    rate = 3\n'
        calc = '    def calc(q=rate): return q * 5\n'
        rate = '    rate = 8\n'
        end = '    return calc()\n'
        for root, code in [(self.old, fixture.BASE + start + calc + rate + end),
                           (self.new, fixture.GOOD + start + rate + calc + end)]:
            (root / 'panel.py').write_text(code)
        self.provision()
        self.assertIn('price', [s['symbol'] for s in self.sites])
        self.assertEqual(self.check_live(2)['scopeAssessment']['overall'], 'unresolved')

    def test_invalid_code_is_not_a_definition(self):
        for text in ['# coding: ascii\ndef price(): return "é"\n', 'def x(): break\n']:
            with self.subTest(code=text):
                rows = scope08.inventory(self.pair('def price(): return 1\n', text))
                self.assertEqual({r['kind'] for r in rows}, {'hunk'})

    def test_basis_drift_during_observation(self):
        target = str(self.home / 'basis.json')
        self.observer.write_text(fixture.OBSERVER + f'\nwith open({target!r}, "a") as out: out.write(" ")\n')
        self.provision()
        out = self.check_live(3)
        self.assertTrue(out['business']['executed'])
        self.assertEqual(out['scopeAssessment']['verified'], [])
        self.assertEqual(out['scopeAssessment']['unresolved'], ['display'])
        self.assertEqual(out['assessment']['business'], 'unknown')
