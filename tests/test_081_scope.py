"""Real CLI: pinned mappings are claims, not evidence of a discriminating invocation."""
import json
import os
import unittest
from unittest.mock import patch

import test_behavior as fixture
from test_q08_scope import digest


PRICE = 'def price(qty, rate):\n    return qty * rate\n'
BROKEN = PRICE.replace('*', '+')


class SiteProof(unittest.TestCase):
    setUp = fixture.Audit.setUp
    cli = fixture.Audit.cli
    prepare = fixture.Audit.prepare

    def evaluate(self, bindings, code):
        self.prepare(*(rule for _, rule, _ in bindings))
        preview = self.cli(*self.extra, '--sites', '--locations')
        sites = {s['symbol']: s['siteId'] for s in preview['sites']}
        records, items = [], []
        for name, rule, symbols in bindings:
            ids = sorted(sites[s] for s in symbols)
            claim = dict(id=name, sites=ids, rule=rule, schema=1, observer=digest(self.observer.read_bytes()))
            stamp = digest(json.dumps(claim, sort_keys=True, separators=(',', ':')).encode())
            record = dict(rule=rule['id'], basis=rule['basis'], expectedDigest=stamp)
            records.append(record)
            items.append(dict(record, id=name, sites=ids))
        plan, index = self.home / 'plan.json', self.home / 'basis.json'
        plan.write_text(json.dumps(dict(tree=preview['tree'], items=items)))
        index.write_text(json.dumps(dict(records=records)))
        options = [*self.extra, '--scope-plan', plan, '--basis-index', index]
        with patch.dict(os.environ, QF_TRUSTED_BASIS_SHA256=digest(index.read_bytes())):
            pre = self.cli(*options)
            self.assertFalse(pre['business']['executed'])
            return self.cli(*options, '--expect', pre['subject'], '--exercise', code=code)

    def panels(self, old=PRICE, new=BROKEN):
        (self.old / 'panel.py').write_text(fixture.BASE + old)
        (self.new / 'panel.py').write_text(fixture.GOOD + new)

    def test_repinned_unobserved_price_is_not_verified(self):
        self.panels()
        out = self.evaluate([('display', self.rule, ['render', 'price'])], 2)
        self.assertEqual(out['scopeAssessment']['unresolved'], ['display'])
        self.assertEqual(out['assessment']['business'], 'unknown')
        self.assertNotIn('price', str(out))

    def test_cloned_rule_warmup_does_not_prove_price(self):
        self.panels()
        self.observer.write_text(fixture.OBSERVER.replace('from panel import render',
                                 'from panel import render, price\nprice(3, 5)'))
        clone = dict(self.rule, id='S2', basis='event-33')
        out = self.evaluate([('display', self.rule, ['render']), ('cost', clone, ['price'])], 2)
        self.assertIn('cost', out['scopeAssessment']['unresolved'])
        self.assertNotIn('cost', out['scopeAssessment']['verified'])

    def test_source_dependent_receipt_without_invocation_is_not_proof(self):
        self.observer.write_text(fixture.OBSERVER.replace("render(args['first'], args['last'])",
            "args['last'] if args['last'] is not None and 'return fresh' in source.read_text() else args['first']"))
        out = self.evaluate([('display', self.rule, ['render'])], 2)
        self.assertEqual(out['scopeAssessment']['verified'], [])

    def test_control_in_unchanged_branch_cannot_prove_changed_return(self):
        (self.old / 'panel.py').write_text(fixture.GOOD.replace('return snapshot', 'return snapshot + 1'))
        self.rule['fault'] = dict(path='panel.py', op='return-argument', line=4, argument='snapshot')
        out = self.evaluate([('display', self.rule, ['render'])], 2)
        self.assertEqual(out['scopeAssessment']['verified'], [])

    def test_unrelated_return_with_matching_input_does_not_verify_price(self):
        self.panels()
        self.observer.write_text(fixture.OBSERVER.replace('from panel import render', 'from panel import render, price')
                                 .replace('value = render', 'price(3, 5)\n    value = render'))
        out = self.evaluate([('cost', self.rule, ['price'])], 2)
        self.assertEqual(out['scopeAssessment']['verified'], [])

    def test_approved_control_on_changed_line(self):
        self.rule['fault'] = dict(path='panel.py', op='return-argument', line=4, argument='snapshot')
        out = self.evaluate([('display', self.rule, ['render'])], 0)
        self.assertEqual(out['scopeAssessment']['verified'], ['display'])

    def test_two_independently_distinguished_functions(self):
        self.panels(BROKEN, PRICE)
        self.observer.write_text(fixture.OBSERVER.replace('from panel import render', 'from panel import render, price')
                                 .replace('value = render', "value = (price if step['action'] == 'quote' else render)"))
        cost = dict(self.rule, id='S2', basis='event-33', cases={
            'quote': dict(role='target', steps=[dict(fixture.step(3, 5, 15), action='quote',
                                                     fault={'output': {'value': 8}})]),
            'same': dict(role='neighbor', steps=[dict(fixture.step(2, 2, 4), action='quote')]),
            'zero': dict(role='negative', steps=[dict(fixture.step(0, 0, 0), action='quote')])})
        out = self.evaluate([('display', self.rule, ['render']), ('cost', cost, ['price'])], 0)
        self.assertEqual(out['scopeAssessment']['verified'], ['display', 'cost'])
        self.assertEqual(out['scopeAssessment']['overall'], 'verified')
        self.assertEqual(out['assessment']['business'], 'verified')

    def test_broken_price_is_a_real_violation(self):
        self.panels()
        self.observer.write_text(fixture.OBSERVER.replace('from panel import render', 'from panel import render, price')
                                 .replace('value = render', "value = (price if step['action'] == 'quote' else render)"))
        cost = dict(self.rule, id='S2', basis='event-33', cases={
            'quote': dict(role='target', steps=[dict(fixture.step(3, 5, 15), action='quote',
                                                     fault={'output': {'value': 8}})]),
            'same': dict(role='neighbor', steps=[dict(fixture.step(2, 2, 4), action='quote')]),
            'zero': dict(role='negative', steps=[dict(fixture.step(0, 0, 0), action='quote')])})
        out = self.evaluate([('display', self.rule, ['render']), ('cost', cost, ['price'])], 1)
        self.assertEqual(out['scopeAssessment']['verified'], ['display'])
        self.assertEqual(out['scopeAssessment']['violated'], ['cost'])
        self.assertEqual(out['assessment']['business'], 'violated')
        self.assertEqual(out['business']['rules'][1]['differenceCount'], 2)

    def test_swapped_parameters_are_not_the_same_invocation(self):
        for folder, src in [(self.old, fixture.GOOD), (self.new, fixture.BASE)]:
            (folder / 'panel.py').write_text(src.replace('snapshot', 'first').replace('fresh', 'last'))
        self.observer.write_text(fixture.OBSERVER.replace("value = render(args['first'], args['last'])",
            "value = render(args['last'], args['first']) if args['last'] is not None else render(args['first'], None)"))
        out = self.evaluate([('display', self.rule, ['render'])], 2)
        self.assertFalse(out['scopeAssessment']['verified'])

    def test_rejection_must_call_real_function(self):
        for folder, src in [(self.old, fixture.BASE), (self.new, fixture.GOOD)]:
            (folder / 'panel.py').write_text(src.replace('        return snapshot', '        return -1'))
        self.observer.write_text(fixture.OBSERVER.replace('value = render',
                                 "value = 7 if args['last'] is None else render"))
        out = self.evaluate([('display', self.rule, ['render'])], 2)
        self.assertFalse(out['scopeAssessment']['verified'])
