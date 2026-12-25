import json
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class LifecycleDemoTests(unittest.TestCase):
    def run_demo(self):
        result = subprocess.run(
            [sys.executable, '-IB', 'schedule_demo.py'],
            cwd=ROOT, check=True, capture_output=True, text=True, timeout=45,
        )
        return json.loads(result.stdout)

    def test_reports_schedule_and_process_sqlite_evidence(self):
        payload = self.run_demo()
        self.assertFalse(payload['executed'])
        self.assertTrue(payload['syntheticExecuted'])
        self.assertTrue(payload['restarted'])
        self.assertEqual(payload['schedules'], [
            ['start', 'a', 'b'], ['start', 'b', 'a'],
        ])
        sqlite = payload['observations']['sqlite']
        self.assertEqual(sqlite['read_after_write'], 'new')
        self.assertEqual(sqlite['read_after_fault'], 'new')
        self.assertEqual(sqlite['transaction_fault'], 'RuntimeError')
        self.assertEqual(sqlite['initial'], 'old')
        self.assertEqual(sqlite['after_crash'], 'new')
        self.assertEqual(sqlite['other'], 'intact')

    def test_async_interleavings_cover_stale_guard_and_neighbors(self):
        first, second = self.run_demo()['rounds']
        self.assertEqual(first, second)
        observations = {(r['layout'], r['mode'], r['newFailed'], r['order']): r['value'] for r in first}
        self.assertEqual(len(observations), 24)
        self.assertEqual(observations['shared', 'guarded', False, 'ba'], 'new')
        self.assertEqual(observations['shared', 'last-return', False, 'ba'], 'old')
        self.assertEqual(observations['split', 'last-return', False, 'ba'], 'new')
        self.assertEqual(observations['shared', 'last-start', True, 'ab'], 'no-value')
        self.assertEqual(observations['shared', 'guarded', True, 'ab'], 'old')
        self.assertEqual(observations['split', 'last-start', True, 'ab'], 'old')

    def test_first_failure_and_overcorrection_are_live_in_both_rounds(self):
        rounds = self.run_demo()['rounds']
        self.assertEqual(len(rounds), 2)
        for trial in rounds:
            self.assertEqual(len(trial), 24)
            for row in trial:
                self.assertEqual(row['order'], row['observedOrder'])
                self.assertEqual(row['distinct'], row['layout'] == 'split')
                self.assertEqual(row['neighbor'], 'unrelated-entity-unchanged')
                expected = 'old' if row['newFailed'] else 'new'
                fault = row['layout'] == 'shared' and (
                    (row['mode'] == 'last-return' and row['order'] == 'ba' and not row['newFailed']) or
                    (row['mode'] == 'last-start' and row['newFailed']))
                self.assertEqual(row['value'] != expected, fault, row)
                self.assertEqual(row['value'], ('old' if not row['newFailed'] else 'no-value') if fault else expected)


if __name__ == '__main__':
    unittest.main()
