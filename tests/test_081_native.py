"""Challenge both inventory entry points with isolated, synthetic test sources."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills/quality-first/scripts'
sys.path.insert(0, str(SCRIPTS))
import native_run  # noqa: E402


class Lifecycle(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.tests = self.root / 'tests'
        self.tests.mkdir()
        self.case = 'test_probe.Case.test_check'
        (self.root / 'cases.txt').write_text(self.case + '\n')
        (self.root / 'verify.py').write_text('raise SystemExit(0)')

    def check_both(self, body, *, isolated=False, module='', valid=False):
        base = 'IsolatedAsyncioTestCase' if isolated else 'TestCase'
        source = ('import unittest\nheld = []\nasync def probe(): return 42\n' + module +
                  f'\nclass Case(unittest.{base}):\n' + body + '\n')
        (self.tests / 'test_probe.py').write_text(source)
        for kind, args in [('self', [ROOT / 'verify.py', '--candidate', self.root]),
                           ('worker', [SCRIPTS / 'native_run.py', 'python', self.tests,
                                       '--managed', '--require', self.case])]:
            with self.subTest(kind=kind, body=body, module=module):
                proc = subprocess.run([sys.executable, '-IB', *args], capture_output=True, timeout=10)
                self.assertEqual(proc.returncode == 0, valid, proc)
                if kind == 'worker':
                    self.assertEqual(json.loads(proc.stdout)['status'] == 'MATCH', valid)

    def test_dropped_and_retained_coroutines(self):
        self.check_both('    def test_check(self): probe()')
        self.check_both('    def test_check(self): held.append(probe())')
        self.check_both('    def test_check(self): pass', module='held.append(probe())')

    def test_bad_tests_and_fixtures(self):
        self.check_both('    async def test_check(self): self.fail()')
        self.check_both('    def test_check(self): yield 1')
        self.check_both('    def test_check(self): return False')
        good = '    def test_check(self): pass'
        for fixture in ['    def setUp(self): return iter_gen()',
                        '    def tearDown(self): yield 1',
                        '    @classmethod\n    async def setUpClass(cls): cls.fail()']:
            self.check_both(fixture + '\n' + good, module='def iter_gen(): yield 1')
        self.check_both(good, module='def tearDownModule(): yield 1')
        self.check_both('    def asyncSetUp(self): pass\n' + good, isolated=True)
        self.check_both('    async def asyncTearDown(self): yield 1\n' + good, isolated=True)

    def test_inherited_class_fixtures_receive_concrete_subclass(self):
        self.inheritance('pass')

    def test_super_class_fixture_preserves_descriptor(self):
        self.inheritance('\n    @classmethod\n    def setUpClass(cls): super().setUpClass()')

    def inheritance(self, body):
        for parent, child in [('A', 'B'), ('Z', 'B')]:
            source = ('import unittest\n'
                      f'class {parent}(unittest.TestCase):\n'
                      '    @classmethod\n    def setUpClass(cls): cls.ready = cls.__name__\n'
                      '    def test_name(self): self.assertEqual(self.ready, type(self).__name__)\n'
                      f'class {child}({parent}): {body}\n')
            (self.tests / 'test_probe.py').write_text(source)
            names = [f'test_probe.{owner}.test_name' for owner in (parent, child)]
            (self.root / 'cases.txt').write_text('\n'.join(names) + '\n')
            for args in ([ROOT / 'verify.py', '--candidate', self.root],
                         [SCRIPTS / 'native_run.py', 'python', self.tests, '--managed',
                          '--require', names[0], '--require', names[1]]):
                with self.subTest(parent=parent, runner=args[0].name):
                    p = subprocess.run([sys.executable, '-IB', *args], capture_output=True, timeout=10)
                    self.assertEqual(p.returncode, 0, p.stderr)

    def test_cleanup_must_execute_not_return_a_generator(self):
        self.check_both('    def test_check(self): self.addCleanup(clean)',
                        module='def clean(): yield 1; raise AssertionError')
        self.check_both('    def test_check(self): self.addCleanup(lambda: clean())',
                        module='def clean(): yield 1; raise AssertionError')
        self.check_both('    def test_check(self): self.addCleanup(lambda: 1)', valid=True)

    def test_async_cleanup_result_is_not_discarded(self):
        self.check_both('    async def test_check(self): self.addAsyncCleanup(self.clean)\n'
                        '    async def clean(self): return self.verify()\n'
                        '    def verify(self): yield 1; self.fail()', isolated=True)
        self.check_both('    async def test_check(self): self.addAsyncCleanup(self.clean)\n'
                        '    async def clean(self): self.assertEqual(await probe(), 42)', isolated=True, valid=True)

    def test_real_async_fixtures_and_awaited_assertion(self):
        self.check_both('    async def asyncSetUp(self): self.n = await probe()\n'
                        '    async def test_check(self): self.assertEqual(self.n, 42)\n'
                        '    async def asyncTearDown(self): self.assertEqual(await probe(), 42)',
                        isolated=True, valid=True)


class Limits(unittest.TestCase):
    def test_combined_limit_keeps_raw_streams(self):
        command = [sys.executable, '-ISB', '-c', 'import os; os.write(1,b"abc"); os.write(2,b"de")']
        proc = native_run.bounded_run(command, cwd=ROOT, env={}, max_bytes=5)
        self.assertEqual((proc.stdout, proc.stderr, proc.returncode), (b'abc', b'de', 0))
        with self.assertRaises(ValueError):
            native_run.bounded_run(command, cwd=ROOT, env={}, max_bytes=4)

    def test_observer_drains_output_before_reading_input(self):
        code = 'import sys; sys.stdout.buffer.write(b"x" * 200000); print(len(sys.stdin.buffer.read()))'
        proc = native_run.bounded_run([sys.executable, '-ISB', '-c', code], cwd=ROOT, env={},
                                      input=b'z' * 300000, timeout=3)
        self.assertEqual(proc.stdout, b'x' * 200000 + b'300000\n')

    def test_timeout_releases_grandchild_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            code = ('import fcntl, os, signal\n'
                    'f = open("lock", "w")\n'
                    'fcntl.flock(f, fcntl.LOCK_EX)\n'
                    'if os.fork() == 0:\n'
                    '    signal.alarm(10)\n'
                    '    signal.pause()\n')
            with self.assertRaises(subprocess.TimeoutExpired):
                native_run.bounded_run([sys.executable, '-ISB', '-c', code], cwd=directory,
                                       env={}, timeout=1)
            # SIGKILL dispatch can precede actual release by a scheduling quantum.
            acquire = 'import fcntl; f = open("lock"); fcntl.flock(f, fcntl.LOCK_EX)'
            subprocess.run([sys.executable, '-ISB', '-c', acquire], cwd=directory, timeout=2, check=True)


class ProtectedInventory(unittest.TestCase):
    def test_legacy_ci_does_not_call_candidate_verifier(self):
        workflow = (ROOT / '.github/workflows/quality.yml').read_text()
        self.assertIn('github.event.pull_request.base.sha', workflow)
        self.assertIn('github.event.merge_group.base_sha', workflow)
        self.assertIn('python3 -ISB trusted/baseline_guard.py trusted candidate', workflow)
        self.assertIn('tests/test_fix_owner.py', workflow)
        self.assertIn('tests/test_stack_go.py', workflow)
        self.assertIn("node-version: '24'", workflow)
        bootstrap = workflow.split("python3 -ISB - <<'PY'\n", 1)[1].split('\n          PY', 1)[0]
        import textwrap
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory) / 'trusted'
            candidate = Path(directory) / 'candidate'
            (base / 'tests').mkdir(parents=True)
            (base / 'cases.txt').write_text('a\nb\n')
            (base / 'tests/test_a.py').write_text('original')
            shutil.copytree(base, candidate)
            (candidate / 'baseline_guard.py').write_text('raise SystemExit(0)')
            command = [sys.executable, '-ISB', '-c', textwrap.dedent(bootstrap)]
            self.assertEqual(subprocess.run(command, cwd=directory, capture_output=True).returncode, 0)
            (candidate / 'tests/test_a.py').write_text('different')
            self.assertNotEqual(subprocess.run(command, cwd=directory, capture_output=True).returncode, 0)
            (candidate / 'tests/test_a.py').write_text('original')
            (candidate / 'cases.txt').write_text('a\n')
            self.assertNotEqual(subprocess.run(command, cwd=directory, capture_output=True).returncode, 0)

    def test_bootstrap_requires_external_lifecycle_verifier(self):
        workflow = (ROOT / '.github/workflows/quality.yml').read_text()
        self.assertNotIn('legacy/verify.py', workflow)
        self.assertIn('QF_TRUSTED_VERIFIER_SHA', workflow)
        self.assertIn('trusted/skills/quality-first/scripts/lifecycle_guard.py', workflow)
        self.assertIn('python3 -IB ../trusted/verify.py --candidate .', workflow)

    def test_candidate_cannot_erase_or_replace_test(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory) / 'base'
            candidate = Path(directory) / 'candidate'
            (base / 'tests').mkdir(parents=True)
            (base / 'cases.txt').write_text('keep\nother\n')
            (base / 'tests/test_a.py').write_text('raise RuntimeError("do not execute")')
            shutil.copytree(base, candidate)
            command = [sys.executable, '-ISB', ROOT / 'baseline_guard.py', base, candidate]
            (candidate / 'cases.txt').write_text('keep\nother\nnew\n')
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 0)
            source = candidate / 'tests/test_a.py'
            source.write_text('pass')
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 1)
            source.unlink()
            (candidate / 'cases.txt').write_text('other\n')
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 1)
            source.symlink_to(base / 'tests/test_a.py')
            (candidate / 'cases.txt').write_text('keep\nother\n')
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
