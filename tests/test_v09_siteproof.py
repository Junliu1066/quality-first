"""Strict CLI: a matching receipt must not certify a different call or branch."""
import json
import os
import unittest
from unittest.mock import patch

import test_behavior as fixture
import test_081_review as strict
from test_q08_scope import digest


class StrictSite(unittest.TestCase):
    setUp = strict.StrictReview.setUp
    cli = strict.StrictReview.cli
    prepare = strict.StrictReview.prepare
    provision = strict.StrictReview.provision
    save_plan = strict.StrictReview.save_plan

    def check(self, code, before=fixture.BASE, after=fixture.GOOD, extra=''):
        (self.old / 'panel.py').write_text(before)
        (self.new / 'panel.py').write_text(after)
        self.observer.write_text(fixture.OBSERVER.replace("args['last'])", "args['last']" + extra + ')'))
        self.provision()
        args = [*self.args08, '--strict']
        pin = self.cli(*args)['subject']
        bundle = self.home / 'bundle'
        index = dict(subject=pin)
        docs = dict(plan=dict(subject=pin, source='contract', mode='each', expected={'display': [0]}),
                    trace=dict(subject=pin, source='observer', observed={'display': [0]}),
                    claims={'display': ['ok', 0, 'equal']})
        for name, data in docs.items():
            path = self.home / name
            path.write_text(json.dumps(data))
            index[name] = dict(path=name, sha256=digest(path.read_bytes()))
        bundle.write_text(json.dumps(index))
        with patch.dict(os.environ, QF_TRUSTED_RECONCILE_SHA256=digest(bundle.read_bytes())):
            result = self.cli(*args, '--exercise', '--expect', pin, '--reconcile', bundle, code=code)
        self.assertTrue(result['business']['executed'])
        row, = result['business']['rules']
        self.assertEqual([r['phase'] for r in row['rounds']], ['fault', 'candidate', 'repeat'])
        for r in row['rounds']:
            self.assertTrue(r['complete'])
            self.assertCountEqual([o['case'] for o in r['observations']], ['inspect', 'adjacent', 'decline'])
        codes = {f['code'] for f in result['findings']}
        if code == 2:
            self.assertIn('SITE_NOT_PROVEN', codes)
            self.assertEqual(result['scopeAssessment']['unresolved'], ['display'])
        elif code == 1:
            self.assertIn('RULE_VIOLATION', codes)
            self.assertEqual(row['differenceCount'], 2)
        else:
            self.assertEqual(result['assessment']['coverage'], 'scope-verified')

    def test_fixed(self):
        self.check(0)

    def variadic(self, declaration, extra, code):
        def signature(source):
            return source.replace('fresh):', 'fresh, ' + declaration + '):')
        self.check(code, signature(fixture.BASE),
                   signature(fixture.GOOD).replace('return fresh', 'return fresh if extras else snapshot'), extra)

    def test_extra_positional(self):
        self.variadic('*extras', ', 77', 2)

    def test_extra_keyword(self):
        self.variadic('**extras', ', flag=77', 2)

    def test_wrong_value_without_extras(self):
        self.variadic('**extras', '', 1)

    def test_empty_extensions(self):
        self.check(0, *(s.replace('fresh):', 'fresh, *args, **kwargs):') for s in (fixture.BASE, fixture.GOOD)))

    def test_cleared_keyword_extension(self):
        self.check(2, *(s.replace('fresh):', 'fresh, **kwargs):\n    kwargs.clear()')
                        for s in (fixture.BASE, fixture.GOOD)), extra=', tag=1')

    def guard(self, separator):
        self.check(2, *(s.replace('    if fresh', f'    if fresh == 55:{separator}return {v}\n    if fresh')
                        for s, v in [(fixture.BASE, 55), (fixture.GOOD, -1)]))

    def test_inline_miss(self):
        self.guard(' ')

    def test_multiline_miss(self):
        self.guard('\n        ')

    def test_ternary_miss(self):
        self.check(2, fixture.BASE.rstrip() + ' if fresh != 55 else 55\n',
                   fixture.GOOD.rstrip() + ' if fresh != 55 else -1\n')

    def test_short_circuit_miss(self):
        self.check(2, fixture.BASE.rstrip() + ' + (fresh == 55 and 9)\n',
                   fixture.GOOD.rstrip() + ' + (fresh == 55 and 42)\n')

    def deferred(self, expression):
        prefix = fixture.BASE.rsplit('return snapshot', 1)[0]
        self.check(2, prefix + f'return (snapshot, {expression.replace("N", "1")})[0]\n',
                   prefix + f'return (fresh, {expression.replace("N", "2")})[0]\n')

    def test_deferred_lambda(self):
        self.deferred('lambda: N')

    def test_deferred_generator(self):
        self.deferred('(N for i in (1,))')

    def test_deferred_comprehension(self):
        self.deferred('[N for i in ()]')

    def test_unreached_match_pattern(self):
        def insert(source, pattern):
            match = f'    match fresh:\n        case 0: pass\n        case {pattern}: return 55\n'
            return source.replace('    if fresh', match + '    if fresh')
        self.check(2, insert(fixture.BASE, 55), insert(fixture.GOOD, 56))

    def test_unreached_comparison_operator(self):
        self.check(2, fixture.BASE.rstrip() + ' + (fresh == 55 < 55)\n',
                   fixture.GOOD.rstrip() + ' + (fresh == 55 <= 55)\n')

    def test_wrong_value_with_extras(self):
        self.check(1, fixture.BASE.replace('fresh):', 'fresh, *args):'),
                   fixture.GOOD.replace('fresh):', 'fresh, *args):').replace('return fresh', 'return fresh or 3'),
                   extra=', 77')

    def test_inline_hit(self):
        self.rule['cases']['inspect']['steps'][0]['input']['last'] = 55
        self.check(0, *(s.replace('    if fresh', f'    if fresh == 55: return {v}\n    if fresh')
                        for s, v in [(fixture.GOOD, 9), (fixture.GOOD, 0)]))

    def test_ternary_hit(self):
        self.check(0, *(fixture.GOOD.rstrip() + f' if fresh != 0 else {v}\n' for v in (9, 0)))

    def test_short_circuit_hit(self):
        self.check(0, *(fixture.GOOD.rstrip() + f' or {v}\n' for v in (9, 0)))
