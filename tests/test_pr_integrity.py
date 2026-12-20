"""Compare real base and candidate file contents without running either tree."""
from pathlib import Path
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1] / 'skills' / 'quality-first'
sys.path[:0] = [str(SKILL / 'pr'), str(SKILL / 'scripts')]

import integrity  # noqa: E402


TEST = 'tests/test_records.py'
BASE = b'def test_save():\n    assert save() == 1\n'


def compare(old, new, **policy):
    def snapshot(root, files):
        for name, data in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return {p.relative_to(root).as_posix(): p.read_bytes()
                for p in root.rglob('*') if p.is_file()}

    with tempfile.TemporaryDirectory() as directory:
        before = snapshot(Path(directory) / 'base', old)
        after = snapshot(Path(directory) / 'candidate', new)
        changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
        return integrity.analyze(before, after, changed, policy)


def codes(result):
    return {row['code']: row['level'] for row in result['findings']}


class IntegrityTest(unittest.TestCase):
    def test_removed_case(self):
        result = compare({TEST: BASE, 'cases.txt': b'save\nload\n'}, {'cases.txt': b'load\n'})
        self.assertEqual(result['removedCases'], ['save'])
        self.assertEqual(result['touchedTests'], [TEST])
        self.assertEqual(codes(result)['CASE_REMOVED'], 'block')
        self.assertIn('TEST_REMOVED', codes(result))

    def test_add_only(self):
        result = compare({TEST: BASE, 'plan': b'save\n'},
                         {TEST: BASE + b'def test_load(): assert load() == 1\n',
                          'plan': b'save\nload\n'}, cases='plan')
        self.assertEqual(result['addedCases'], ['load'])
        self.assertEqual(result['findings'], [])

    def test_same_name(self):
        for body in (b'pass', b'return', b'assert True', b'assert 1 == 1', b'...'):
            with self.subTest(body=body):
                result = compare({TEST: BASE}, {TEST: b'def test_save(): ' + body})
                self.assertEqual(codes(result)['TEST_EMPTY'], 'block')

    def test_replacement_or_weakening(self):
        result = compare({TEST: BASE}, {TEST: b'def test_other(): assert save() == 1'})
        self.assertEqual(codes(result)['TEST_REMOVED'], 'gap')
        source = b'class Audit:\n    def test_save(self): self.assertEqual(save(), 1)'
        for replacement in (b'self.assertTrue(save())', b'self.assertEqual(True, True)',
                            b'check_other()'):
            candidate = source.replace(b'self.assertEqual(save(), 1)', replacement)
            result = compare({TEST: source}, {TEST: candidate})
            self.assertIn('ASSERTION_CHANGED', codes(result))

    def test_skip_delta(self):
        old = b'@pytest.mark.skip\ndef test_old(): pass\n' + BASE
        self.assertEqual(compare({TEST: old}, {TEST: old + b'# comment'})['findings'], [])
        self.assertEqual(compare({'cases.txt': b''}, {'cases.txt': b'', TEST: BASE})['findings'], [])
        for marker in (b'@unittest.skip("reason")\n', b'@pytest.mark.xfail\n'):
            result = compare({TEST: old}, {TEST: old.replace(BASE, marker + BASE)})
            self.assertIn('TEST_SKIPPED', codes(result))

    def test_configuration(self):
        workflow = '.github/workflows/ci.yml'
        old = {workflow: b'run: pytest', 'verify.py': b'check()', 'custom/policy': b'a'}
        new = {workflow: b'run: pytest || true', 'verify.py': b'sys.exit(0)',
               'custom/policy': b'b', 'pkg/go.mod': b'module example', 'pytest.ini': b''}
        result = compare(old, new, protected=['custom/*'])
        paths = {row['path'] for row in result['findings'] if row['level'] == 'gap'}
        self.assertEqual(paths, {workflow, 'verify.py', 'custom/policy', 'pytest.ini'})
        self.assertEqual(codes(result)['DEPENDENCY_CHANGED'], 'warn')
        self.assertIn('EXIT_MASKED', codes(result))

    def test_js_and_other_languages(self):
        path = 'src/table.spec.ts'
        source = b"test('list', () => expect(rows()).toEqual([1]))"
        result = compare({path: source}, {path: source.replace(b'test(', b'test.skip(')})
        self.assertEqual(codes(result)['TEST_SKIPPED'], 'gap')
        self.assertIn('TEST_ANALYSIS_LIMITED', codes(result))
        self.assertIn('TEST_ANALYSIS_LIMITED', codes(compare({}, {'pkg/query_test.go': b'package db'})))
        self.assertEqual(compare({}, {'src/index.ts': b'export const data = 1'})['findings'], [])

    def test_unreadable_or_duplicate(self):
        result = compare({TEST: BASE, 'cases.txt': b'public\n'},
                         {TEST: b'def hidden_value(', 'cases.txt': b'public\npublic\n'})
        self.assertEqual(codes(result)['TEST_PARSE_FAILED'], 'gap')
        self.assertIn('CASE_LIST_INVALID', codes(result))
        self.assertNotIn('hidden_value', repr(result))
        result = compare({'cases.txt': b'public\n'}, {'cases.txt': b'\xff'})
        self.assertEqual(codes(result)['CASE_LIST_INVALID'], 'gap')

    def test_truncated_manifest(self):
        for data in (b'', b'other\nother\n'):
            result = compare({'cases.txt': b'save\n'}, {'cases.txt': data})
            self.assertEqual(result['removedCases'], ['save'])
            self.assertEqual(codes(result)['CASE_REMOVED'], 'block')

    def test_unittest_constant_check(self):
        template = b'class TestLog:\n    def test_save(self): self.assertTrue(True)'
        result = compare({}, {TEST: template})
        self.assertEqual(codes(result)['TEST_EMPTY'], 'block')
        self.assertEqual(compare({}, {TEST: template.replace(b'(True)', b'(saved())')})['findings'], [])
        result = compare({}, {TEST: b'def test_work():\n    save()\n    assert True'})
        self.assertEqual(codes(result)['ASSERTION_TRIVIAL'], 'gap')

    def test_script_and_pytest_config(self):
        old = {'package.json': b'{"scripts":{"test":"jest"}}', 'pyproject.toml': b'[tool.pytest.ini_options]\n'}
        new = {'package.json': b'{"scripts":{"test":"echo ok"}}', 'pyproject.toml': b''}
        changes = compare(old, new)['findings']
        self.assertEqual({row['path'] for row in changes if row['code'] == 'CONTROL_CHANGED'}, set(old))
        result = compare({}, {'package.json': b'{"name":"example"}'})
        self.assertEqual(codes(result), {'DEPENDENCY_CHANGED': 'warn'})

    def test_js_skip_moved(self):
        path = 'table.test.js'
        old = b"it.skip('a', run); it('b', run)"
        new = b"it('a', run); it.skip('b', run)"
        self.assertEqual(codes(compare({path: old}, {path: new}))['TEST_SKIPPED'], 'gap')

    def test_preserved_assertion_must_still_execute(self):
        old = b'def test_run():\n    v = work()\n    assert v == 2\n'
        for change in (b'return\n    assert', b'if False:\n        assert', b'v = 2\n    assert'):
            with self.subTest(change=change):
                updated = old.replace(b'assert', change)
                issues = codes(compare({'testflow.py': old}, {'testflow.py': updated}))
                self.assertEqual(issues.get('TEST_BEHAVIOR_CHANGED'), 'gap')
        self.assertEqual(codes(compare({'testflow.py': old}, {'testflow.py': b'def test_run(): pass'}))['TEST_EMPTY'], 'block')

    def test_modified_fixture_cannot_redefine_a_baseline_check(self):
        body = b'def lookup(): return read()\n\ndef test_balance(): assert lookup() == 3'
        issues = compare({TEST: body}, {TEST: body.replace(b'read()', b'3')})
        self.assertIn('TEST_BEHAVIOR_CHANGED', codes(issues))
        self.assertFalse(compare({TEST: body}, {TEST: b'# comment\n' + body})['findings'])
