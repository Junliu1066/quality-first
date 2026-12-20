"""Exercise the examples shipped to readers, including the failure a clean install misses."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skills/quality-first'
GUIDE = SKILL / 'references/acceptance.md'
DEMO = SKILL / 'examples/rollback.py'


class AcceptanceTest(unittest.TestCase):
    def test_each_entry_routes_to_an_action_a_control_and_a_recovery(self):
        guide = GUIDE.read_text(encoding='utf-8')
        parts = re.split(r'^## 验收-(\d\d)：', guide, flags=re.M)
        self.assertEqual(parts[1::2], ['01', '02', '03', '04', '05', '06'])
        for number, card in zip(parts[1::2], parts[2::2], strict=True):
            with self.subTest(number=number):
                section = card.split('\n## ', 1)[0]
                self.assertIn(f'(#case-{number})', parts[0])
                self.assertEqual(guide.count(f'<a id="case-{number}"></a>'), 1)
                for label in ('适用', '常见错误', '最小反例', '相邻与拒绝', '验收证据', '停止与回滚', '不照搬'):
                    self.assertRegex(section, rf'(?m)^- \*\*{label}\*\*：\S.+')
                self.assertRegex(section, r'\]\(https://[^)]+\)')
                self.assertRegex(section, r'\]\([a-z]+\.md(?:#[^)]+)?\)')
                self.assertRegex(section, r'`test_\w+\.\w+\.test_\w+`')

    def test_case_references_are_real_protected_regressions(self):
        guide = GUIDE.read_text(encoding='utf-8')
        ids = re.findall(r'`(test_\w+\.\w+\.test_\w+)`', guide)
        self.assertGreaterEqual(len(set(ids)), 6)
        registered = (ROOT / 'cases.txt').read_text().splitlines()
        for case in ids:
            with self.subTest(case=case):
                self.assertEqual(registered.count(case), 1)
                module, _, method = case.split('.')
                self.assertIn(f'def {method}(self)', (ROOT / 'tests' / f'{module}.py').read_text())

    def test_rollout_example_separates_zero_traffic_and_diluted_failures(self):
        guide = GUIDE.read_text(encoding='utf-8')
        rows = re.findall(r'^\|(无流量|被稀释|恰好触线|相邻正常)\|(\d+)/(\d+)\|(\d+)/(\d+)\|([^|]+)\|',
                          guide, re.M)
        self.assertEqual([row[0] for row in rows], ['无流量', '被稀释', '恰好触线', '相邻正常'])
        for label, errors, requests, old_errors, old_requests, decision in rows:
            with self.subTest(case=label):
                count, total = int(errors), int(requests)
                self.assertLessEqual(count, total)
                self.assertGreater(int(old_requests), 0)
                self.assertEqual(int(old_errors), 0)
                if label == '无流量':
                    self.assertEqual((count, total, decision), (0, 0, '待核实'))
                elif label == '被稀释':
                    self.assertEqual((count, total, int(old_requests)), (5, 100, 9900))
                    self.assertLess(count * 100, 2 * (total + int(old_requests)))
                    self.assertGreater(count * 100, 2 * total)
                    self.assertEqual(decision, '停止扩大')
                elif label == '恰好触线':
                    self.assertEqual((count, total, decision), (2, 100, '停止扩大'))
                else:
                    self.assertEqual((count, total, decision), (1, 100, '继续观察'))

    def test_mixed_format_rollback_reopens_real_rows_and_refuses_unknown_data(self):
        self.assertTrue(DEMO.is_file(), 'Standalone rollback exercise is missing')
        with tempfile.TemporaryDirectory() as home:
            path = Path(home).resolve()
            env = dict(HOME=str(path), TMPDIR=str(path), PATH=os.defpath)
            proc = subprocess.run([sys.executable, '-ISB', DEMO], cwd=path, env=env,
                                  capture_output=True, timeout=10)
            self.assertEqual((proc.returncode, proc.stderr), (0, b''))
            self.assertEqual(list(path.iterdir()), [])
            self.assertNotIn(os.fsencode(path), proc.stdout)
            data = json.loads(proc.stdout)
            self.assertIs(data['authorized'], False)
            self.assertEqual(data['scope'], 'synthetic_only')
            self.assertEqual(data['beforeSwitch'], [['A', 300]])
            self.assertEqual(data['afterSwitch'], [['A', 300], ['B', 400]])
            self.assertEqual(data['oldReader'], 'INCOMPATIBLE')
            self.assertEqual(data['afterFallback'], [['A', 300], ['B', 400], ['C', 0]])
            for _, cents in data['afterFallback']:
                self.assertIs(type(cents), int)
            self.assertEqual(data['formats'], [1, 2, 1])
            self.assertEqual(data['unknownFormat'], 'REFUSED')
            self.assertIs(data['unchangedAfterRefusal'], True)

    def observe_exercise(self, trigger=None):
        # Keep real SQLite connections. An extra connection checks committed rows, not the receipt.
        exercise = runpy.run_path(str(DEMO))['exercise']
        connect = sqlite3.connect
        path = None
        self.commits = []

        def observed_connect(database, **options):
            nonlocal path
            if not options.get('uri'):
                self.assertIsNone(path)
                path = database
            else:
                self.assertEqual(database, path.as_uri() + '?mode=ro')
                with closing(connect(path)) as observer:
                    if not self.commits and trigger:
                        observer.execute(trigger)
                    rows = observer.execute('SELECT id, version, body FROM exports ORDER BY id').fetchall()
                    if not self.commits or rows != self.commits[-1]:
                        self.commits.append(rows)
            return connect(database, **options)

        with patch.object(sqlite3, 'connect', observed_connect):
            exercise()

    def test_committed_rows_are_visible_independently_of_the_receipt(self):
        self.observe_exercise()
        expected = [('A', 1, '300'), ('B', 2, '{"cents": 400}'), ('C', 1, '0'), ('D', 3, 'unknown')]
        self.assertEqual(self.commits, [expected[:size] for size in range(1, 5)])

    def test_storage_faults_must_not_pass_as_the_expected_refusal(self):
        for key, change, reason in [
            ('B', '''UPDATE exports SET body='{"cents": 401}' WHERE id='B' ''', 'Wrong value'),
            ('B', '''UPDATE exports SET body='{"cents": false}' WHERE id='B' ''', 'Expected integer'),
            ('D', "DELETE FROM exports WHERE id='A'", 'Wrong value'),
            ('D', "UPDATE exports SET body='1' WHERE id='C'", 'Wrong value'),
        ]:
            with self.subTest(change=change):
                trigger = f"CREATE TRIGGER fault AFTER INSERT ON exports WHEN NEW.id='{key}' BEGIN {change}; END"
                with self.assertRaisesRegex(ValueError, reason):
                    self.observe_exercise(trigger)
                self.assertEqual(self.commits[-1][-1][0], key)

    def test_exercise_does_not_read_or_echo_an_external_database_argument(self):
        self.assertTrue(DEMO.is_file(), 'Standalone rollback exercise is missing')
        with tempfile.TemporaryDirectory() as home:
            sentinel = Path(home, 'external-fixture.sqlite')
            sentinel.write_bytes(b'not a database')
            proc = subprocess.run([sys.executable, '-ISB', DEMO, sentinel], cwd=home,
                                  capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, 2)
            self.assertNotIn(os.fsencode(sentinel), proc.stdout + proc.stderr)
            self.assertEqual(json.loads(proc.stdout), {'authorized': False, 'status': 'NO_ARGUMENTS_EXPECTED'})
            self.assertEqual(sentinel.read_bytes(), b'not a database')
