"""Keep broad test discovery separate from business scope and execution safety."""
from pathlib import Path, PurePosixPath
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / 'skills' / 'quality-first'
sys.path[:0] = [str(SKILL / 'pr'), str(SKILL / 'scripts')]

import integrity  # noqa: E402


def findings(path, old, new):
    before = {} if old is None else {path: old}
    rows = integrity.analyze(before, {path: new}, {path}, {})['findings']
    return {row['code']: row for row in rows}


class Guard081(unittest.TestCase):
    def test_test_prefix_is_not_a_business_exemption(self):
        for name in ('testament.py', 'src/testing.py', 'test_utils.py', 'tests/engine.py'):
            self.assertFalse(integrity.business_exempt(PurePosixPath(name), b'def save(): return 1'))
        self.assertFalse(integrity.business_exempt(PurePosixPath('testament.py'), b'def testament(): return 1'))
        old = b'def test_save(): assert save()\n'
        self.assertTrue(integrity.business_exempt(PurePosixPath('testflow.py'), old))
        self.assertFalse(integrity.business_exempt(PurePosixPath('testflow.py'), old + b'def save(): return 1'))
        self.assertIn('TEST_EMPTY', findings('testflow.py', old, b'def test_save(): pass'))

    def test_added_definition_can_shadow_the_old_guard(self):
        for binding in (b'test_disabled = False', b'from flags import disabled as test_disabled',
                        b'import test_disabled'):
            old = binding + b'\ndef test_old():\n    if not test_disabled: assert False\n'
            new = old + b'def test_disabled(): assert work()\n'
            with self.subTest(binding=binding):
                self.assertEqual(findings('test_save.py', old, new)['TEST_BEHAVIOR_CHANGED']['level'], 'gap')
        old = b'class Cases:\n    test_disabled = False\n    def test_old(self):\n        if not self.test_disabled: assert False\n'
        new = old + b'    def test_disabled(self): assert work()\n'
        self.assertIn('TEST_BEHAVIOR_CHANGED', findings('test_save.py', old, new))
        self.assertFalse(findings('test_save.py', old, old + b'    def test_more(self): assert more()\n'))

    def test_new_case_returns_before_its_only_check(self):
        extra = b'def test_dead():\n    value = work()\n    return\n    assert False\n'
        for old in (None, b'def test_old(): assert work()\n'):
            rows = findings('test_save.py', old, (old or b'') + extra)
            self.assertEqual(rows['TEST_EARLY_RETURN']['line'], 4 if old else 3)
        self.assertFalse(findings('test_save.py', None, b'def test_live():\n    def f(): return 1\n    assert f()\n'))

    def test_only_clear_comment_and_append_get_specific_review_hints(self):
        for path, old, extra in (
                ('x_test.go', b'package x\nfunc TestOld(t *testing.T) { t.Fatal("old") }\n',
                 b'func TestNew(t *testing.T) { t.Fatal("new") }\n'),
                ('x.test.js', b'test("old", () => assert(false));\n', b'test("new", () => assert(true));\n')):
            with self.subTest(path=path):
                for new, code in ((b'// note\n' + old, 'TEST_COMMENT_REVIEW'),
                                  (old + extra, 'TEST_ADDITION_REVIEW')):
                    rows = findings(path, old, new)
                    self.assertEqual(rows[code]['level'], 'gap')
                    self.assertNotIn('TEST_BEHAVIOR_CHANGED', rows)
                    self.assertIn('TEST_ANALYSIS_LIMITED', rows)
                for new in (old + old, old + extra + b'run()\n', old.replace(b'old', b'changed')):
                    self.assertIn('TEST_BEHAVIOR_CHANGED', findings(path, old, new))

    def test_registration_side_effect_is_not_an_independent_addition(self):
        old = b'test("old", () => assert(false));\n'
        extra = b'test("new", clear(), () => assert(true));\n'
        self.assertIn('TEST_BEHAVIOR_CHANGED', findings('x.test.js', old, old + extra))

    def test_directives_and_string_content_are_not_comment_edits(self):
        for directive in (b'//go:build ignore\n\n', b'// +build ignore\n\n'):
            old = b'package x\n'
            self.assertIn('TEST_BEHAVIOR_CHANGED', findings('x_test.go', old, directive + old))
        old = b'const input = `\n// original\n`;\n'
        self.assertIn('TEST_BEHAVIOR_CHANGED', findings('x.test.js', old, old.replace(b'original', b'new')))
