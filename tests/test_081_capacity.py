"""Synthetic, static exports only. A capacity plan is not a review receipt."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / 'skills/quality-first/pr/capacity.py'


class Capacity(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name).resolve()
        self.root = self.home / 'private-export'
        self.root.mkdir()

    def inspect(self, *args, code=2):
        proc = subprocess.run([sys.executable, '-IB', CLI, *args], capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr)
        self.assertEqual(proc.stderr, '')
        self.assertNotIn('private-', proc.stdout)
        self.assertNotIn(str(self.home), proc.stdout)
        result = json.loads(proc.stdout)
        for flag in ('authorized', 'complete', 'executed'):
            self.assertIs(result[flag], False)
        return result

    def test_metadata_only_unknown_is_not_analyzer_coverage(self):
        (self.root / 'private-empty').mkdir()
        (self.root / 'private-name.py').write_bytes(b'\xff')
        (self.root / 'private-name.private-lang').write_bytes(b'private-text')
        result = self.inspect(self.root, '--json')
        self.assertEqual(result['export'], dict(files=2, directories=1, entries=3, bytes=13,
                         largestBytes=12, languages={'python': 1, 'unknown': 1}, exceeded=[]))
        self.assertIn('UNKNOWN_LANGUAGE', result['gaps'])
        self.assertIsNone(result['sites'])

    def test_exact_byte_boundaries_then_real_overflow_and_unsplittable(self):
        for index in range(16):
            with (self.root / f'{index}.py').open('wb') as stream:
                stream.truncate(2097152)
        result = self.inspect(self.root, code=0)
        self.assertEqual(result['export']['exceeded'], [])
        self.assertEqual(result['status'], 'INVENTORY_ONLY')
        (self.root / 'z.py').write_bytes(b'x')
        result = self.inspect(self.root)
        self.assertEqual(result['export']['exceeded'], ['bytes'])
        self.assertEqual([(b['first'], b['last']) for b in result['batches']], [(1, 16), (17, 17)])
        self.assertIn('CROSS_BATCH_DEPENDENCIES_UNVERIFIED', result['gaps'])
        self.assertIn('BATCHES_UNVERIFIED', result['gaps'])
        with (self.root / 'z.py').open('wb') as stream:
            stream.truncate(2097153)
        result = self.inspect(self.root)
        self.assertIn('largestBytes', result['export']['exceeded'])
        self.assertEqual(result['batches'], [])

    def test_count_entries_including_empty_directories_and_repeat_parents(self):
        folder = self.root / 'a'
        folder.mkdir()
        for i in range(4000):
            (folder / f'{i}.go').touch()
        for i in range(1999):
            (self.root / f'z{i}').mkdir()
        self.assertEqual(self.inspect(self.root, code=0)['export']['entries'], 6000)
        (self.root / 'z-last').mkdir()
        self.assertEqual(self.inspect(self.root)['export']['exceeded'], ['entries'])
        (folder / 'last.go').touch()
        report = self.inspect(self.root)
        self.assertCountEqual(report['export']['exceeded'], ['entries', 'files'])
        self.assertEqual([b['entries'] for b in report['batches']], [4001, 2002])

    def test_site_limit_counts_definitions_not_files_and_never_runs_code(self):
        old = self.home / 'before'
        old.mkdir()
        panel = self.root / 'private-panel.py'
        panel.write_text('raise RuntimeError("private-error")\n' + 'x=1\n' * 4095)
        args = self.root, '--before', old, '--sites'
        self.assertEqual(self.inspect(*args, code=0)['sites'], 4096)
        with panel.open('a') as stream:
            stream.write('x=2\n')
        result = self.inspect(*args)
        self.assertIn('SCOPE_LIMIT', result['gaps'])
        self.assertIsNone(result['sites'])
        self.assertEqual(result['batches'], [])

    def test_over_budget_old_tree_stops_before_reading_either_export(self):
        old = self.home / 'before'
        old.mkdir()
        with (old / 'private-big.py').open('wb') as stream:
            stream.truncate(2097153)
        (self.root / 'private-panel.py').write_bytes(b'x=2\n')
        report = self.inspect(self.root, '--before', old, '--sites')
        self.assertIsNone(report['sites'])
        self.assertEqual(report['before']['exceeded'], ['largestBytes'])
        self.assertEqual(report['beforeBatches'], [])
        self.assertEqual(report['export']['exceeded'], [])

    def test_directory_alias_cannot_hide_nested_input(self):
        child = self.root / 'child'
        child.mkdir()
        alias = self.home / 'PRIVATE-EXPORT'
        if not alias.exists():
            alias = self.root
        self.assertIn('INVALID_EXPORT', self.inspect(alias, '--before', child)['gaps'])

    def test_reject_aliases_special_entries_and_bad_arguments_without_echo(self):
        alias = self.home / 'private-link'
        alias.symlink_to(self.root, target_is_directory=True)
        (self.root / 'child').mkdir()
        for args in [(alias,), (alias / 'child',), (self.root, '--before', self.root / 'child'),
                     (self.root, '--private-option'), ('/',), (self.root, '--sites')]:
            self.assertIn('INVALID_EXPORT', self.inspect(*args)['gaps'])
        outside = self.home / 'private-outside'
        outside.write_bytes(b'private-secret')
        item = self.root / 'private-item'
        for create in (lambda: item.symlink_to(outside), lambda: os.link(outside, item),
                       lambda: os.mkfifo(item), lambda: (self.root / '.git').mkdir()):
            create()
            self.assertIn('INVALID_EXPORT', self.inspect(self.root)['gaps'])
            item.unlink(missing_ok=True)
