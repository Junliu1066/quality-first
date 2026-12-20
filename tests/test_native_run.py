import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts'))
from native_results import go_cases, node_cases

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts'
SCRIPT = SCRIPTS / 'native_run.py'
CASE = 'test_demo.Case.test_ok'


class NativeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / 'test_demo.py'

    def run_case(self, body, code, *ids, managed=True):
        self.source.write_text('import unittest\nclass Case(unittest.TestCase):\n'
                               '    def test_ok(self):\n        ' + body + '\n')
        args = [sys.executable, '-IB', str(SCRIPT), 'python', str(self.root)]
        if managed:
            args.append('--managed')
        for name in ids:
            args.extend(['--require', name])
        proc = subprocess.run(args, capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, code, proc)
        result = json.loads(proc.stdout)
        self.assertIs(result['authorized'], False)
        self.assertEqual(result['status'], ['MATCH', 'BLOCK', 'NEEDS_EVIDENCE'][code])
        return result

    def test_named_python_receipt(self):
        result = self.run_case('print("hello")', 0, CASE)
        self.assertEqual(result['scope'], 'execution_inventory_only')
        self.assertEqual(result['cases'], {CASE: 'pass'})
        self.assertEqual(result['exitCode'], 0)
        self.assertEqual(result['before'], result['after'])
        self.assertEqual(len(result['before']), 64)
        raw = base64.b64decode(result['stdout']['base64'])
        self.assertIn(CASE.encode(), raw)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), result['stdout']['sha256'])
        self.assertIn(b'hello', base64.b64decode(result['stderr']['base64']))

    def test_skip_failure_and_zero_exit_without_events(self):
        skip = self.run_case('self.skipTest("later")', 2, CASE)
        self.assertEqual(skip['exitCode'], 0)
        self.assertEqual(skip['cases'], {CASE: 'skip'})
        failed = self.run_case('self.fail()', 1, CASE)
        self.assertEqual(failed['exitCode'], 1)
        self.assertEqual(failed['cases'], {CASE: 'fail'})
        self.run_case('import os; os._exit(0)', 2, CASE)

    def test_missing_extra_and_drift(self):
        result = self.run_case('pass', 2, 'absent')
        self.assertEqual(result['missing'], ['absent'])
        self.assertEqual(result['extra'], [CASE])
        drift = self.run_case('from pathlib import Path; Path("x").touch()', 2, CASE)
        self.assertNotEqual(drift['before'], drift['after'])

    def test_unawaited_coroutine_is_not_success(self):
        for base, code in [('TestCase', 2), ('IsolatedAsyncioTestCase', 1)]:
            self.source.write_text(f'import unittest\nclass Case(unittest.{base}):\n'
                                   '    async def test_ok(self): self.fail("must execute")\n')
            proc = subprocess.run([sys.executable, '-IB', SCRIPT, 'python', self.root,
                                   '--managed', '--require', CASE], capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, code)
            self.assertNotEqual(json.loads(proc.stdout)['status'], 'MATCH')

    def test_sync_wrapper_cannot_discard_an_awaitable(self):
        body = 'async def check(): self.fail("never runs")\n        return check()'
        failed = self.run_case(body, 1, CASE)
        self.assertEqual(failed['cases'], {CASE: 'fail'})
        self.assertEqual(self.run_case('return False', 1, CASE)['exitCode'], 1)

    def test_dropped_coroutine_invalidates_execution_evidence(self):
        body = 'async def check(): self.fail("never runs")\n        check()'
        result = self.run_case(body, 2, CASE)
        self.assertNotEqual(result['exitCode'], 0)
        self.assertIn(b'was never awaited', base64.b64decode(result['stderr']['base64']))

    def test_awaited_coroutine_and_warning_like_output(self):
        body = ('import asyncio, warnings\n'
                '        async def check(): return 7\n'
                '        self.assertEqual(asyncio.run(check()), 7)\n'
                '        print("RuntimeWarning: coroutine \'check\' was never awaited")\n'
                '        warnings.warn("coroutine \'check\' was never awaited", RuntimeWarning)')
        result = self.run_case(body, 0, CASE)
        self.assertEqual(result['cases'], {CASE: 'pass'})
        self.assertIn(b'RuntimeWarning', base64.b64decode(result['stderr']['base64']))

    def test_subtest_failures_and_errors_block_once_per_parent(self):
        body = ('for n in range(3):\n'
                '            with self.subTest(n=n):\n'
                '                if n == 0: self.skipTest("later")\n'
                '                if n == 1: self.fail("wrong value")\n'
                '                raise ValueError("bad input")')
        result = self.run_case(body, 1, CASE)
        self.assertEqual(result['cases'], {CASE: 'fail'})
        self.assertEqual(result['exitCode'], 1)
        traces = base64.b64decode(result['stderr']['base64'])
        self.assertIn(b'wrong value', traces)
        self.assertIn(b'bad input', traces)

    def test_subtest_skips_are_not_successes(self):
        body = ('for n in range(3):\n'
                '            with self.subTest(n=n):\n'
                '                if n: self.skipTest("later")')
        result = self.run_case(body, 2, CASE)
        self.assertEqual(result['cases'], {CASE: 'skip'})
        passed = self.run_case('with self.subTest(n=1): self.assertEqual(self.id(), "test_demo.Case.test_ok")',
                               0, CASE)
        self.assertEqual(passed['cases'], {CASE: 'pass'})

    def test_invalid_inputs_never_start_tests(self):
        write = 'from pathlib import Path; Path("ran").touch()'
        self.run_case(write, 2, CASE, managed=False)
        self.run_case(write, 2)
        self.run_case(write, 2, CASE, CASE)
        (self.root / 'alias').symlink_to(self.source)
        self.run_case(write, 2, CASE)
        self.assertFalse((self.root / 'ran').exists())

    def test_go_correlates_run_and_package(self):
        prefix = b'{"Action":"start","Package":"demo"}\n{"Action":"run","Package":"demo","Test":"TestA"}\n'
        event = b'{"Action":"pass","Package":"demo","Test":"TestA"}\n'
        end = b'{"Action":"pass","Package":"demo"}\n'
        for status in ['pass', 'fail', 'skip']:
            stream = prefix + event.replace(b'pass', status.encode()) + end
            self.assertEqual(go_cases(stream), {'demo.TestA': status})
        for bad in [prefix, event + end, prefix + end, prefix + event * 2 + end,
                    prefix + event.replace(b'demo', b'wrong') + end,
                    prefix + event + end.replace(b'pass', b'skip'),
                    prefix + event.replace(b'"pass"', b'"fail","Action":"pass"') + end]:
            with self.assertRaises(ValueError):
                go_cases(bad)

    def test_bytecode_and_late_exit_cannot_pass(self):
        late_exit = 'import atexit, os; atexit.register(os._exit, 3)'
        result = self.run_case(late_exit, 2, CASE)
        self.assertEqual(result['exitCode'], 3)
        self.assertEqual(result['cases'], {CASE: 'pass'})
        (self.root / 'stale.pyc').touch()
        self.run_case('pass', 2, CASE)

    def test_node_requires_case_and_file_summary(self):
        file = str(self.root / 'demo.test.js')
        case = dict(name='save', nesting=0, file=file, details={'type': 'test'})
        summary = dict(success=True, counts=dict(tests=1, passed=1, failed=0, skipped=0,
                                                cancelled=0, todo=0, suites=0, topLevel=1))

        def stream(rows):
            return b''.join(json.dumps(dict(type='test:' + key, data=value)).encode() + b'\n'
                            for key, value in rows)

        rows = [('start', case), ('pass', case), ('summary', dict(summary, file=file)),
                ('summary', summary)]
        self.assertEqual(node_cases(stream(rows), self.root), {'demo.test.js::save': 'pass'})
        for bad in [rows[1:], rows[:-1], rows[:2] + rows[-1:], rows[:2] + rows,
                    [rows[0], ('pass', dict(case, skip=True)), *rows[2:]],
                    [rows[0], ('pass', dict(case, todo=True)), *rows[2:]],
                    [*rows[:-1], ('summary', dict(summary, success=False))]]:
            with self.assertRaises(ValueError):
                node_cases(stream(bad), self.root)
