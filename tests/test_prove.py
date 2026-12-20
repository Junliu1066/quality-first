"""A green test suite and a discriminating business check are different claims."""
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import proof_demo  # noqa: E402

SCRIPT = ROOT / 'skills/quality-first/scripts/prove.py'
OBSERVER = '''import hashlib, json, sys
from pathlib import Path
request = json.load(sys.stdin)
if set(request) != {'run', 'inputs', 'artifact'} or Path('dirty').exists():
    sys.exit(7)
Path('dirty').touch()
payload = Path(request['artifact']).read_bytes()
digest = hashlib.sha256(payload).hexdigest()
rows = {}
for key, values in request['inputs'].items():
    if set(values) != {'kind'}:
        sys.exit(8)
    allowed = values['kind'] != 'guest'
    count = int(allowed)
    if values['kind'] == 'retry':
        count = json.loads(payload)['copies']
    rows[key] = {'writes':count, 'charged':allowed}
report = dict(run=request['run'], subject=digest, observed=rows)
print(json.dumps(report))
'''


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ProofTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name) / '反证和相邻对照'
        self.root.mkdir()
        self.observer = self.root / 'observe.py'
        self.observer.write_text(OBSERVER)
        self.fault, self.current = self.root / 'old', self.root / 'new'
        self.fault.write_bytes(b'{"copies":2}')
        self.current.write_bytes(b'{"copies":1}')
        self.cases = {
            'retry': dict(role='target', input={'kind': 'retry'},
                          expect={'writes': 1, 'charged': True}, fault={'writes': 2}),
            'other': dict(role='neighbor', input={'kind': 'fresh'}, expect={'writes': 1, 'charged': True}),
            'denied': dict(role='negative', input={'kind': 'guest'}, expect={'writes': 0, 'charged': False}),
        }
        self.plan = dict(rule='ORDER-1', observer=sha(self.observer), fault=sha(self.fault),
                         candidate=sha(self.current), cases=self.cases)

    def invoke(self, code, *, managed=True, pin=True, raw=None):
        plan_file = self.root / 'plan.json'
        plan_file.write_text(raw or json.dumps(self.plan))
        args = [sys.executable, '-IB', SCRIPT, plan_file, self.observer, self.fault, self.current]
        if managed:
            args.append('--managed')
        if pin:
            args.extend(['--plan-sha256', sha(plan_file)])
        proc = subprocess.run(args, capture_output=True, timeout=12, cwd=self.root)
        self.assertEqual(proc.returncode, code, (proc.stderr, proc.stdout[:400]))
        answer = json.loads(proc.stdout)
        self.assertEqual(answer['status'], ['DISCRIMINATES', 'BLOCK', 'UNVERIFIED', 'STALE'][code])
        self.assertIs(answer['authorized'], False)
        return answer

    def observer_code(self, text):
        self.observer.write_text(OBSERVER.replace('print(json.dumps(report))', text))
        self.plan['observer'] = sha(self.observer)

    def test_exact_fault_and_two_clean_runs_in_separate_directories(self):
        report = self.invoke(0)
        runs = report['runs']
        self.assertEqual(report['rule'], 'ORDER-1')
        self.assertEqual([r['phase'] for r in runs], ['fault', 'candidate', 'repeat'])
        self.assertEqual(len({r['run'] for r in runs}), 3)
        self.assertEqual(runs[0]['differences'], [{'case': 'retry', 'field': 'writes', 'expected': 1, 'actual': 2}])
        for row in runs:
            data = base64.b64decode(row['raw'], validate=True)
            self.assertEqual(hashlib.sha256(data).hexdigest(), row['sha256'])
            record = json.loads(data)
            self.assertEqual(record['run'], row['run'])
            self.assertEqual(record['subject'], sha(self.fault if row['phase'] == 'fault' else self.current))
            self.assertEqual(record['observed']['denied'], dict(writes=0, charged=False))
        self.assertEqual([r['differences'] for r in runs[1:]], [[], []])
        self.assertFalse((self.root / 'dirty').exists())

    def test_unrelated_red_or_surviving_fault_is_not_a_proof(self):
        for copies in (1, 0, 3, True):
            with self.subTest(copies=copies):
                self.fault.write_text(json.dumps({'copies': copies, 'version': 'old'}))
                self.plan['fault'] = sha(self.fault)
                self.assertEqual(self.invoke(2)['reason'], 'WRONG_FAULT')

    def test_fault_must_not_break_a_neighbor(self):
        self.observer_code("if b':2' in payload: rows['other']['writes'] = 3\nprint(json.dumps(report))")
        self.assertEqual(self.invoke(2)['reason'], 'WRONG_FAULT')

    def test_candidate_failure_has_priority_and_type_is_observable(self):
        self.current.write_text('{"copies":true}')
        self.plan['candidate'] = sha(self.current)
        self.fault.write_text('{"copies":3}')
        self.plan['fault'] = sha(self.fault)
        result = self.invoke(1)
        self.assertIs(result['runs'][1]['differences'][0]['actual'], True)
        self.assertFalse(result['faultMatched'])

    def test_repeat_regression_cannot_be_rerun_to_green(self):
        path = self.root / 'counter'
        self.observer_code(f"file = Path({str(path)!r})\n"
                           "if file.exists() and file.read_text() == 'xx': rows['denied']['writes'] = 1\n"
                           "with file.open('a') as f: f.write('x')\nprint(json.dumps(report))")
        result = self.invoke(1)
        self.assertEqual(result['runs'][2]['differences'][0]['case'], 'denied')
        self.assertEqual(path.read_text(), 'xxx')

    def test_first_failure_is_retained_after_clean_or_incomplete_repeat(self):
        for terminal in ('pass', 'sys.exit(7)'):
            with self.subTest(terminal=terminal):
                path = self.root / terminal
                self.observer_code(f"file = Path({str(path)!r})\n"
                                   "if file.exists():\n"
                                   f"    {terminal}\n"
                                   "elif b':1' in payload:\n"
                                   "    rows['denied']['writes'] = 1\n"
                                   "    file.touch()\nprint(json.dumps(report))")
                report = self.invoke(1)
                self.assertEqual(report['runs'][1]['differences'][0]['case'], 'denied')
                self.assertEqual([row['phase'] for row in report['runs']], ['fault', 'candidate', 'repeat'])
                self.assertEqual(report['runs'][2]['exitCode'], 0 if terminal == 'pass' else 7)

    def test_observer_failure_malformed_or_replayed_is_not_red(self):
        for snippet in ('sys.exit(3)', 'print("{}")', 'del rows["denied"]', 'rows["extra"] = rows["retry"]',
                        'del rows["retry"]["writes"]', 'report["run"] = "last"', 'report["subject"] = "old"',
                        'rows["other"]["writes"] = float("nan")', 'print("x" * 1_048_577)',
                        'print(json.dumps(report).replace(\'{"run":\', \'{"run":"x","run":\')) ; sys.exit(0)'):
            with self.subTest(snippet=snippet):
                self.observer_code(snippet + '\nprint(json.dumps(report))')
                self.invoke(2)

    def test_no_execution_when_unmanaged_unpinned_or_wrong_build(self):
        flag = self.root / 'ran'
        self.observer_code(f'Path({str(flag)!r}).touch()')
        self.invoke(2, managed=False)
        self.invoke(2, pin=False)
        self.current.write_bytes(b'another build')
        self.invoke(3)
        self.assertFalse(flag.exists())

    def test_stale_observer_in_place_or_mid_execution(self):
        self.observer.write_text(OBSERVER + '\n')
        self.invoke(3)
        self.observer_code(f"Path({str(self.current)!r}).write_bytes(b'changed')\nprint(json.dumps(report))")
        self.invoke(3)

    def test_missing_or_replaced_input_mid_run_is_stale(self):
        self.observer_code("Path(request['artifact']).unlink()\nprint(json.dumps(report))")
        self.assertEqual(self.invoke(3)['input'], 'artifact')
        self.observer_code(f'Path({str(self.current)!r}).unlink()\nprint(json.dumps(report))')
        self.assertEqual(self.invoke(3)['input'], 'candidate')

    def test_invalid_controls_duplicate_inputs_and_unobservable_fault(self):
        original = json.dumps(self.plan)
        self.invoke(2, raw=original.replace('{"rule":', '{"rule":"same","rule":'))
        for key in self.cases:
            shortened = json.loads(original)
            del shortened['cases'][key]
            self.invoke(2, raw=json.dumps(shortened))
        for change in [dict(role='unknown'), dict(fault={}), dict(fault={'writes': 1}),
                       dict(input={'kind': 'fresh'}), dict(fault={'missing': 2}),
                       dict(expect={'status': 'pass'}, fault={'status': 'fail'}), dict(input={})]:
            with self.subTest(change=change):
                altered = json.loads(original)
                altered['cases']['retry'].update(change)
                self.invoke(2, raw=json.dumps(altered))

    def test_same_revision_and_linked_artifact_are_not_separate_evidence(self):
        self.fault.write_bytes(self.current.read_bytes())
        self.plan['fault'] = sha(self.fault)
        self.invoke(2)
        self.fault = self.root / 'link'
        self.fault.symlink_to(self.current)
        self.invoke(2)

    def test_real_sqlite_demo_distinguishes_business_defects_from_bad_evidence(self):
        proc = subprocess.run([sys.executable, '-IB', ROOT / 'proof_demo.py'], cwd=self.root,
                              capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.decode().splitlines(), [
            'retry        DISCRIMINATES  amountCents: 300 -> 600',
            'wrong-role   BLOCK          denied.rows: 0 -> 1',
            'cross-tenant BLOCK          neighbor.rows: 1 -> 0',
            'unrelated    UNVERIFIED     WRONG_FAULT',
            'equivalent   UNVERIFIED     WRONG_FAULT',
        ])

    def test_nonempty_but_meaningless_fault_not_accepted(self):
        for name in ('ok', 'verified', 'passed', 'matched', 'success', 'approved', 'testPassed'):
            with self.subTest(field=name):
                self.cases['retry'].update(expect={name: True}, fault={name: False})
                self.assertEqual(self.invoke(2)['runs'], [])

    def test_zero_attempt_or_malformed_order_does_not_count_as_denial(self):
        for invalid in [dict(attempts=0), dict(attempts=False), dict(attempts=-1), dict(member=0)]:
            with self.subTest(invalid=invalid), patch.dict(proof_demo.CASES['denied']['input'], invalid):
                code, _ = proof_demo.run(self.root, proof_demo.INSERT, proof_demo.ONCE.replace(':member = 1', '1 = 1'))
                self.assertEqual(code, 2)

    def test_denied_order_cannot_write_to_a_different_key(self):
        sql = proof_demo.ONCE + ' UNION ALL SELECT :tenant, NULL, :cents WHERE :member=0'
        code, report = proof_demo.run(self.root, proof_demo.INSERT, sql)
        self.assertEqual(code, 1)
        self.assertIn(dict(case='denied', field='foreignWrites', expected=0, actual=1),
                      report['runs'][1]['differences'])
