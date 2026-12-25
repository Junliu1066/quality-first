"""Exercise baseline test integrity through the exported-directory review command."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / 'skills/quality-first/pr/review.py'
GO = '''package writer
import "testing"
var rows = []struct { input string }{{"a"}}
func TestWrite(t *testing.T) {
    for _, row := range rows {
        if write(row.input) != "a" { t.Fatal("wrong") }
    }
}
'''


class FixGuard(unittest.TestCase):
    def review(self, before, after):
        with tempfile.TemporaryDirectory() as directory:
            base, head = Path(directory) / 'base', Path(directory) / 'head'
            for root, files in ((base, before), (head, after)):
                for name, contents in files.items():
                    file = root / name
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_text(contents, encoding='utf-8')
            proc = subprocess.run([sys.executable, '-IB', CLI, head, '--before', base,
                                   '--json', '--locations'], capture_output=True, timeout=30)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            result = json.loads(proc.stdout)
            self.assertEqual(result['status'], 'UNVERIFIED')
            return {(item.get('path'), item['code']): item for item in result['findings']}

    def test_original_table_and_execution_are_not_just_new_cases(self):
        path = 'writer_test.go'
        updated = GO.replace('input string', 'input string; comment rune').replace(
            '{{"a"}}', '{{"a", 0}, {"#", 35}}').replace('if write', 'configure(row.comment)\n        if write')
        rows = self.review({path: GO}, {path: updated, 'other/writer_test.go': GO})
        self.assertEqual(rows[path, 'TEST_ANALYSIS_LIMITED']['level'], 'gap')
        self.assertIn((path, 'TEST_BEHAVIOR_CHANGED'), rows)
        self.assertEqual(rows[path, 'TEST_BEHAVIOR_CHANGED']['level'], 'gap')
        self.assertNotIn((path, 'ASSERTION_REMOVED'), rows)
        self.assertNotIn(('other/writer_test.go', 'TEST_BEHAVIOR_CHANGED'), rows)

    def test_go_failure_call_moved_to_another_case(self):
        path = 'writer_test.go'
        replacement = GO.replace('t.Fatal("wrong")', 'return') + (
            'func TestOther(t *testing.T) { t.Fatal("wrong") }\n')
        rows = self.review({path: GO}, {path: replacement})
        self.assertIn((path, 'ASSERTION_REMOVED'), rows)
        self.assertEqual(rows[path, 'ASSERTION_REMOVED']['level'], 'gap')

    def test_go_new_file_and_similar_non_test_names(self):
        old = {'pkg/contest.go': GO, 'pkg/provider.go': GO}
        rows = self.review(old, {**dict.fromkeys(old, GO + '// note'), 'writer_test.go': GO})
        self.assertIn(('writer_test.go', 'TEST_ANALYSIS_LIMITED'), rows)
        self.assertFalse({path for path, code in rows if code == 'TEST_BEHAVIOR_CHANGED'})

    def test_early_return_belongs_to_existing_python_case_only(self):
        path = 'testflow.py'
        old = ('class A:\n    def test_value(self):\n        value = work()\n        assert value == 2\n'
               'class B:\n    def test_value(self):\n        assert other()\n')
        updated = old.replace('assert value', 'if value:\n            return\n        assert value').replace(
            'assert other()', 'def helper(): return 3\n        assert other()')
        rows = self.review({path: old}, {path: updated})
        self.assertIn((path, 'TEST_BEHAVIOR_CHANGED'), rows)
        self.assertIn((path, 'TEST_EARLY_RETURN'), rows)
        self.assertEqual(rows[path, 'TEST_EARLY_RETURN']['line'], 5)
        self.assertNotIn((path, 'ASSERTION_CHANGED'), rows)

    def test_shared_helpers_and_common_discovery_paths(self):
        old = {'lib/item-test.js': 'run(1)', 'pkg/testdata/records.csv': '1',
               'src/androidTest/java/app/Setup.kt': 'work(1)', 'spec/support/setup.rb': 'work(1)',
               'pkg/fixtures/records.csv': '1', 'src/contest.js': 'run(1)'}
        rows = self.review(old, {name: body.replace('1', '2') for name, body in old.items()})
        # The report intentionally masks CSV paths even with --locations.
        paths = {path for path, code in rows if code == 'TEST_BEHAVIOR_CHANGED'}
        self.assertEqual({path for path in paths if not path.startswith('file-')},
                         {'lib/item-test.js', 'src/androidTest/java/app/Setup.kt', 'spec/support/setup.rb'})
        self.assertEqual(len(paths), 4)

    def test_repeated_assertion_after_return_is_still_bypassed(self):
        old = 'def test_repeat():\n    assert work()\n    assert work()\n'
        new = 'def test_repeat():\n    assert work()\n    return\n    assert work()\n'
        rows = self.review({'test_a.py': old}, {'test_a.py': new})
        self.assertIn(('test_a.py', 'TEST_EARLY_RETURN'), rows)

    def test_shared_test_helpers_and_inputs_not_unrelated_namesakes(self):
        old = {'conftest.py': 'def data(): return 3', 'tests/helpers.ts': 'export const input = 3;',
               'src/helpers.ts': 'export const input = 3;', 'tests/fixtures/row.json': '{"x":3}',
               'src/row.json': '{"x":3}', 'src/list.spec.ts': 'it("row", () => expect(x).toBe(3));'}
        rows = self.review(old, {name: body.replace('3', '4') for name, body in old.items()})
        self.assertEqual({path for path, code in rows if code == 'TEST_BEHAVIOR_CHANGED'},
                         {'conftest.py', 'tests/helpers.ts', 'tests/fixtures/row.json', 'src/list.spec.ts'})

    def test_new_python_case_and_nested_return_do_not_exit_old_test(self):
        old = 'def test_value():\n    assert value()\n'
        updated = old.replace('assert', 'def helper(): return 1\n    assert')
        rows = self.review({'test_a.py': old, 'test_b.py': old},
                           {'test_a.py': updated, 'test_b.py': old + 'def test_extra(): assert extra()\n'})
        self.assertIn(('test_a.py', 'TEST_BEHAVIOR_CHANGED'), rows)
        self.assertNotIn(('test_a.py', 'TEST_EARLY_RETURN'), rows)
        self.assertNotIn(('test_b.py', 'TEST_BEHAVIOR_CHANGED'), rows)

    def test_new_definition_can_change_old_inputs(self):
        old = 'rows = [1]\nclass Cases:\n    def test_old(self):\n        for x in rows: assert x == 1\n'
        for addition in ['def test_new(self, x=rows.clear()): assert x is None',
                         '@register(rows)\n    def test_new(self): assert work()']:
            rows = self.review({'test_a.py': old}, {'test_a.py': old + '    ' + addition + '\n'})
            self.assertIn(('test_a.py', 'TEST_BEHAVIOR_CHANGED'), rows)

    def test_existing_empty_fixture_is_not_a_new_file(self):
        name = 'tests/fixtures/rows.txt'
        other = 'tests/fixtures/new.txt'
        rows = self.review({name: ''}, {name: '1', other: '1'})
        self.assertIn((name, 'TEST_BEHAVIOR_CHANGED'), rows)
        self.assertNotIn((other, 'TEST_BEHAVIOR_CHANGED'), rows)
