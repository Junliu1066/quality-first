import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/quality-first/pr'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts'))
from assertions import other_delta
from native_run import collect


def delta(before, after):
    rows = other_delta(before.encode(), after.encode(), True)
    return {row['code']: row.get('line') for row in rows if row['level'] == 'gap'}


class NodeChecks(unittest.TestCase):
    def test_early_return(self):
        baseline = "test('sum', () => {\n  const n = sum();\n  assert.equal(n, 7);\n});"
        for early in ('return;', 'if (!n) { return; }', 'return false;', 'return 0', 'return'):
            candidate = baseline.replace('  assert', '  ' + early + '\n  assert')
            self.assertEqual(delta(baseline, candidate).get('TEST_EARLY_RETURN'), 3)
        for change in ('const f = () => { return 3; };', "const note = 'return;';",
                       '/* return; */', 'return', 'const values = [n].map(function(x) { return x; });'):
            candidate = baseline.replace('  assert', '  ' + change + ' assert')
            self.assertEqual(delta(baseline, candidate), {'TEST_ANALYSIS_LIMITED': None})

    def test_removed_check_not_hidden_by_another_case(self):
        before = "it('x', function () { assert.ok(x); expect(x).toBe(1); });"
        after = before.replace('assert.ok(x);', '// assert.ok(x);\n') + "it('y', () => assert(y));"
        self.assertIn('ASSERTION_REMOVED', delta(before, after))
        self.assertIn('ASSERTION_REMOVED', delta(before, before.replace('expect(x).toBe(1);', '')))
        self.assertIn('TEST_SKIPPED', delta(before, before.replace('it(', 'it.skip(')))
        replacement = "it(\"x\", () => { assert(x); assert.strictEqual(x, 1); });"
        self.assertEqual(delta(before, replacement), {'TEST_ANALYSIS_LIMITED': None})


class NodeReach(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.args = SimpleNamespace(managed=True, project=self.root, runner='node',
                                    require=['sum.test.cjs::sum'])
        (self.root / 'math file.cjs').write_text(
            "// 🍏\r\nexports.sum = function sum(x) {\r\n"
            "  if (x < 0) {\r\n    return 0;\r\n  }\r\n  return x + 1;\r\n};\r\n"
            "exports.unused = () => 9;\r\n", encoding='utf-8')
        self.test_file = self.root / 'sum.test.cjs'
        self.test_file.write_text("const math = require('./math file.cjs');\n"
                                  "const assert = require('node:assert/strict');\n"
                                  "require('node:test')('sum', () => assert.equal(math.sum(2), 3));\n")

    def test_called_not_imported(self):
        execution = dict(state='unavailable', cases={})
        report = {}
        self.assertEqual(collect(self.args, report, execution=execution), 'MATCH')
        self.assertEqual(report['before'], report['after'])
        self.assertEqual(execution['state'], 'observed')
        self.assertEqual(set(execution['cases']), {'suite'})
        files = execution['cases']['suite']
        self.assertEqual(set(files), {'math file.cjs'})
        self.assertIn(6, files['math file.cjs'])
        self.assertFalse({1, 4, 8}.intersection(files['math file.cjs']))
        self.test_file.write_text(self.test_file.read_text().replace('math.sum(2)', '3'))
        self.assertEqual(collect(self.args, {}, execution=execution), 'MATCH')
        self.assertEqual(execution, {'state': 'observed', 'cases': {'suite': {}}})

    def test_coverage_limit_and_inventory(self):
        execution = {}
        with patch('node_reach.MAX_BYTES', 32), self.assertRaises(ValueError) as rejected:
            collect(self.args, {}, execution=execution)
        self.assertNotIn(str(self.root), str(rejected.exception))
        self.assertNotEqual(execution.get('state'), 'observed')
        self.assertEqual(collect(self.args, {}), 'MATCH')
        self.args.require = ['sum.test.cjs::missing']
        with self.assertRaises(ValueError):
            collect(self.args, {}, execution=execution)
        self.assertNotEqual(execution.get('state'), 'observed')

    def test_invalid_profile(self):
        from node_reach import observe
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for payload in ({'result': []}, {'result': [{'url': self.test_file.as_uri(), 'functions': []}]}):
                (folder / 'coverage-1-1-0.json').write_text(json.dumps(payload))
                with self.assertRaises(ValueError):
                    observe(folder, self.root, {'sum.test.cjs'})

    def test_called_second_function_on_same_line(self):
        (self.root / 'math file.cjs').write_text('exports.no = () => 0; exports.sum = (x) => x + 1;\n')
        execution = {}
        self.assertEqual(collect(self.args, {}, execution=execution), 'MATCH')
        self.assertEqual(execution['cases']['suite'], {'math file.cjs': [1]})
        self.test_file.write_text(self.test_file.read_text().replace('math.sum(2)', '3'))
        self.assertEqual(collect(self.args, {}, execution=execution), 'MATCH')
        self.assertEqual(execution['cases']['suite'], {})
