import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'quality-first' / 'pr'))
from interleave import generate_schedules  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'skills/quality-first/pr/interleave.py'


class InterleaveTests(unittest.TestCase):
    def test_generates_bounded_topological_schedules_without_duplicate_independent_actions(self):
        operations = [
            {'id': 'prepare', 'after': [], 'layout': 'shared'},
            {'id': 'write-a', 'after': ['prepare'], 'layout': 'shared'},
            {'id': 'write-b', 'after': ['prepare'], 'layout': 'shared'},
        ]
        result = generate_schedules(operations, limit=4)
        self.assertEqual(result['truncated'], False)
        self.assertEqual(result['gap'], None)
        schedules = result['schedules']
        self.assertEqual(len(schedules), 2)
        self.assertEqual({tuple(item) for item in schedules}, {
            ('prepare', 'write-a', 'write-b'), ('prepare', 'write-b', 'write-a')
        })

    def test_rejects_cycle_and_reports_bound(self):
        result = generate_schedules([
            {'id': 'a', 'after': ['b']}, {'id': 'b', 'after': ['a']}
        ], limit=3)
        self.assertEqual(result['schedules'], [])
        self.assertEqual(result['gap'], 'cycle')

    def test_exact_bound_and_independent_swaps(self):
        ops = [{'id': 'a', 'writes': ['stock']}, {'id': 'b', 'reads': ['stock']},
               {'id': 'c', 'writes': ['audit']}]
        result = generate_schedules(ops, 2)
        self.assertEqual(len(result['schedules']), 2)
        self.assertFalse(result['truncated'])
        self.assertEqual({plan.index('a') < plan.index('b') for plan in result['schedules']}, {True, False})
        self.assertTrue(generate_schedules(ops, 1)['truncated'])
        ops[0] = {'id': 'a', 'reads': ['stock']}
        self.assertEqual(len(generate_schedules(ops)['schedules']), 1)

    def test_rare_conflict_reached_after_independent_action(self):
        ops = [{'id': 'a', 'writes': ['x']}, {'id': 'b', 'writes': ['y']},
               {'id': 'c', 'after': ['b'], 'writes': ['x']}]
        plans = generate_schedules(ops)['schedules']
        self.assertIn(['b', 'c', 'a'], plans)
        self.assertEqual(len(plans), 2)
        self.assertTrue(all(p.index('b') < p.index('c') for p in plans))
        ops[2]['after'] = ['a', 'b']
        self.assertEqual(len(generate_schedules(ops)['schedules']), 1)

    def test_reject_invalid_metadata_and_unbounded_model(self):
        for ops in ([], [{'id': 'a', 'reads': 'stock'}], [{'id': 'a', 'cmd': 'shell'}],
                    [{'id': 'a', 'writes': [False]}], [{'id': str(n)} for n in range(33)]):
            with self.subTest(ops=ops), self.assertRaises(ValueError):
                generate_schedules(ops)
        self.assertEqual(generate_schedules([{'id': 'a', 'after': ['b']}])['gap'], 'missing-dependency')
        self.assertTrue(generate_schedules([{'id': str(n)} for n in range(24)], 3)['truncated'])

    def test_layout_changes_witnesses_but_not_shared_storage(self):
        model = {'schema': 1, 'limit': 5, 'operations': [
            {'id': 'a', 'actor': 'left', 'writes': ['local:state']},
            {'id': 'b', 'actor': 'right', 'reads': ['local:state']}],
            'layouts': {'together': {'left': 'one', 'right': 'one'}, 'apart': {'left': 'one', 'right': 'two'}}}
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / 'model.json'

            def invoke(code):
                path.write_text(json.dumps(model))
                p = subprocess.run([sys.executable, '-IB', CLI, path], capture_output=True, text=True, timeout=8)
                self.assertEqual((p.returncode, p.stderr), (code, ''))
                self.assertNotIn(home, p.stdout)
                return json.loads(p.stdout)
            row = invoke(0)
            self.assertFalse(row['executed'])
            self.assertEqual([len(r['schedules']) for r in row['layouts']], [2, 1])
            model['operations'][0]['writes'].append('storage')
            model['operations'][1]['reads'].append('storage')
            self.assertEqual([len(r['schedules']) for r in invoke(0)['layouts']], [2, 2])
            model['limit'] = 1
            self.assertTrue(invoke(2)['truncated'])
            model['operations'][0]['cmd'] = 'cannot-echo'
            self.assertNotIn('cannot-echo', str(invoke(2)))

    def test_cli_exports_replayable_json_without_execution_claim(self):
        completed = subprocess.run(
            [sys.executable, '-IB', ROOT / 'schedule_demo.py'],
            check=True, capture_output=True, text=True, timeout=40,
        )
        payload = json.loads(completed.stdout)
        self.assertIn('schedules', payload)
        self.assertIn('restarted', payload)
        self.assertFalse(payload['executed'])
        self.assertTrue(payload['restarted'])


if __name__ == '__main__':
    unittest.main()
