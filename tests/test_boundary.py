import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts/boundary.py'
spec = importlib.util.spec_from_file_location('boundary', SCRIPT)
boundary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(boundary)
OID = 'a' * 40


class WriterTest(unittest.TestCase):
    def run_sample(self, source, code, owner='apply_cancel'):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'order.py'
            path.write_text(source)
            result = subprocess.run([sys.executable, '-IB', SCRIPT.with_name('writers.py'),
                                     path, 'order.cancelled', owner], capture_output=True, timeout=5)
            self.assertEqual(result.returncode, code, result.stderr)
            return json.loads(result.stdout)

    def test_mixed_writers_and_delegated_neighbor(self):
        source = ('def ui_click(order): order.cancelled=True\n'
                  'def retry(order): return apply_cancel(order)\n'
                  'def apply_cancel(order): order.cancelled=True\n')
        mixed = self.run_sample(source, 1)
        self.assertEqual([(r['function'], r['line']) for r in mixed['locations']],
                         [('ui_click', 1), ('apply_cancel', 3)])
        fixed = self.run_sample(source.replace('order.cancelled=True', 'apply_cancel(order)', 1), 0)
        self.assertNotEqual(fixed['subject'], mixed['subject'])
        self.assertEqual(len(fixed['locations']), 1)

    def test_nested_async_writes_and_deletion(self):
        source = ('class Handler:\n    async def run(self, order):\n'
                  '        order.cancelled: bool\n        order.cancelled += 1\n'
                  '        del order.cancelled\n        setattr(order, "cancelled", False)\n')
        events = self.run_sample(source, 0, 'Handler.run')['locations']
        self.assertEqual([e['kind'] for e in events], ['store', 'delete', 'setattr'])

    def test_absent_dynamic_and_broken_are_not_success(self):
        for code in ('order.other = True', 'setattr(order, field, True)', 'def !!'):
            self.assertEqual(self.run_sample(code, 2)['status'], 'UNVERIFIED')

    def test_source_is_never_executed(self):
        self.run_sample('raise RuntimeError()\ndef apply_cancel(order): order.cancelled=True', 0)


class BoundaryTest(unittest.TestCase):
    def setUp(self):
        self.policy = {'rules': [{'from': 'ui', 'to': 'store', 'via': 'service'},
                                 {'from': 'domain', 'to': 'store', 'via': None}],
                       'owners': {'balance': 'service'}, 'noCycles': True}
        self.graph = {'ui': ['service'], 'service': ['store', 'domain'],
                      'domain': [], 'store': [], 'helper': ['store']}
        self.facts = {'subject': OID, 'complete': True, 'graph': self.graph,
                      'writes': {'balance': ['service']}}

    def review(self):
        return boundary.review(self.policy, self.facts, OID)

    def test_compliant_path_and_orphan_helper(self):
        self.assertEqual(self.review(), [])

    def test_parallel_bypass_is_not_hidden_by_valid_route(self):
        self.graph['ui'].append('helper')
        self.assertEqual(self.review()[0]['path'], ['ui', 'helper', 'store'])

    def test_domain_rule_survives_crossing_service(self):
        self.graph['domain'].append('helper')
        self.assertEqual(self.review()[0]['rule'], 2)

    def test_two_functions_write_one_state_without_import_edge(self):
        self.facts['writes']['balance'].append('ui')
        self.assertEqual(self.review(), [{'kind': 'foreignWriter', 'state': 'balance',
                                          'expected': 'service', 'actual': 'ui'}])

    def test_cycle_and_explicit_opt_out(self):
        self.graph['domain'] = ['ui']
        self.assertIn('cycle', [x['kind'] for x in self.review()])
        self.policy['noCycles'] = False
        self.assertNotIn('cycle', [x['kind'] for x in self.review()])

    def test_incomplete_or_wrong_objects_not_clean(self):
        for patch in [{'complete': False}, {'complete': 1}, {'subject': 'f'*40},
                      {'writes': {}}, {'writes': {'balance': []}}, {'graph': {}},
                      {'graph': dict(self.graph, ui=['ghost'])}, {'extra': 'unused'}]:
            with self.subTest(patch=patch), self.assertRaises(boundary.Incomplete):
                boundary.review(self.policy, dict(self.facts, **patch), OID)

    def test_no_silent_empty_policy(self):
        with self.assertRaises(boundary.Incomplete):
            boundary.review({'rules': [], 'owners': {}, 'noCycles': False},
                            dict(self.facts, writes={}), OID)

    def test_cli_only_reports_evidence_and_validates_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            policy, facts = Path(tmp)/'rules', Path(tmp)/'facts'
            policy.write_text(json.dumps(self.policy))
            for status, code in [('NO_MATCH', 0), ('VIOLATION', 1), ('UNVERIFIED', 2)]:
                facts.write_text(json.dumps(self.facts) if code != 2 else '{"x":1,"x":2}')
                proc = subprocess.run([sys.executable, '-IB', SCRIPT, policy, facts, OID],
                                      capture_output=True, timeout=5, check=False)
                self.assertEqual(proc.returncode, code)
                output = json.loads(proc.stdout)
                self.assertEqual(output['status'], status)
                self.assertNotIn('authorizedActions', output)
                self.graph['ui'] = ['store']
