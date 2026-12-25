"""Black-box probes for parallel inventory, lifecycle and process failures."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'verify_parallel.py'


class ParallelRunnerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tests = self.root / 'tests'
        self.tests.mkdir()
        self.inventory = self.root / 'cases.txt'
        self.inventory.write_text('test_a.C.test_one\n')
        self.module = self.tests / 'test_a.py'
        self.base = 'import unittest\nclass C(unittest.TestCase):\n    def test_one(self): '
        self.module.write_text(self.base + 'self.assertEqual(self.id(), "test_a.C.test_one")\n')

    def invoke(self, *args):
        return subprocess.run([sys.executable, '-IB', str(SCRIPT), '--candidate', str(self.root),
                               '--workers', '2', *args], capture_output=True, text=True, timeout=20)

    def test_cli_help_and_missing_cases(self):
        help_result = self.invoke('--help')
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn('--shard', help_result.stdout)
        self.inventory.write_text('')
        result = self.invoke()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Missing or duplicate required cases', result.stderr)

    def test_extra_discovered_and_duplicate_cases(self):
        self.module.write_text(self.module.read_text() + '    def test_extra(self): self.fail()\n')
        self.assertNotEqual(self.invoke().returncode, 0)
        self.inventory.write_text('test_a.C.test_one\n' * 2)
        self.assertIn('duplicate', self.invoke().stderr.lower())

    def test_undiscovered_module_rejected(self):
        self.inventory.write_text('other.C.test_one\n')
        (self.tests / 'other.py').write_text(self.base + 'self.assertEqual(self.id(), "other.C.test_one")\n')
        self.module.write_text('')
        self.assertNotEqual(self.invoke().returncode, 0)

    def test_discovered_instance_and_class_fixture(self):
        hook = ('\ndef load_tests(loader, tests, pattern):\n'
                '    C.setUpClass = classmethod(lambda cls: 42)\n    return tests\n')
        self.module.write_text(self.module.read_text() + hook)
        result = self.invoke()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('fixture returned a value', result.stderr)
        self.module.write_text(self.base + 'self.assertEqual(self.marker, 9)\n'
                               'def load_tests(loader, tests, pattern):\n'
                               '    case = C("test_one")\n    case.marker = 9\n'
                               '    return unittest.TestSuite([case])\n')
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_nonzero_exit_after_success(self):
        self.module.write_text('import atexit, os, sys\n' + self.base + '\n'
                               '        atexit.register(os._exit, 37)\n        atexit.register(sys.stdout.flush)\n')
        result = self.invoke()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('37', result.stderr)

    def test_exit_zero_without_receipt(self):
        self.module.write_text('import os\n' + self.base + 'os._exit(0)\n')
        self.assertNotEqual(self.invoke().returncode, 0)

    def test_worker_deadline_rejects_nonterminating_module(self):
        self.module.write_text('import threading\n' + self.base + 'threading.Event().wait()\n')
        result = self.invoke('--timeout', '2')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('test_a: timed out', result.stderr)
        self.assertNotIn('OK (shard', result.stdout)

    def test_failure_error_skip_expected_failure(self):
        for body, marker in [('self.fail("bad")', 'FAIL'), ('raise ValueError("oops")', 'ValueError'),
                             ('self.skipTest("skip")', 'skipped'),
                             ('self.fail("expected")\n    test_one = unittest.expectedFailure(test_one)',
                              'expected failures')]:
            with self.subTest(body=body):
                self.module.write_text(self.base + body + '\n')
                result = self.invoke()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(marker, result.stderr)

    def test_shards_are_disjoint_complete_and_check_all_discovery(self):
        for name in ('a', 'b', 'c'):
            (self.tests / f'test_{name}.py').write_text('from pathlib import Path\n' + self.base +
                'Path(__file__).with_suffix(".ran").open("x").close()\n')
        self.inventory.write_text(''.join(f'test_{name}.C.test_one\n' for name in 'abc'))
        for i in (1, 2):
            result = self.invoke('--shard', f'{i}/2')
            self.assertEqual(result.returncode, 0, result.stderr)
            if i == 1:
                self.assertIn(len(list(self.tests.glob('*.ran'))), (1, 2))
        self.assertEqual(len(list(self.tests.glob('*.ran'))), 3)
        self.inventory.write_text(self.inventory.read_text() + 'test_z.C.test_missing\n')
        for i in (1, 2):
            self.assertIn('inventory mismatch', self.invoke('--shard', f'{i}/2').stderr.lower())
