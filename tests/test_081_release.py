"""Rebuild the exact approved file list; never zip a worktree recursively."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import candidate  # noqa: E402


class Delivery(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.root = self.home / 'repo'
        self.files = ['skills/quality-first/SKILL.md', 'skills/quality-first/pr/review.py',
                      'LICENSE', 'cases.txt', 'verify.py', 'tests/test_a.py', '.github/workflows/quality.yml']
        for name in self.files:
            file = self.root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text('first')
        (self.root / 'ignored.txt').write_text('not approved')
        self.pin = candidate.snapshot(self.root, self.files)

    def test_same_snapshot_no_overwrite(self):
        builds = []
        for name in ['one', 'two']:
            out = self.home / name
            candidate.pack(self.root, self.pin, out)
            with self.assertRaises(FileExistsError):
                candidate.pack(self.root, self.pin, out)
            result = json.loads((out / 'manifest.json').read_bytes())
            self.assertEqual(result['source'], self.pin)
            builds.append(result['packages'])
            for key, digest in result['packages'].items():
                self.assertEqual(hashlib.sha256((out / key).read_bytes()).hexdigest(), digest)
                with ZipFile(out / key) as archive:
                    self.assertFalse(any('ignored' in f for f in archive.namelist()))
                    self.assertIn(b'first', [archive.read(k) for k in archive.namelist()])
            self.assertEqual(len(result['packages']), 2)
        self.assertEqual(builds[0], builds[1])

    def test_drift_and_bad_boundaries(self):
        for bad in ['../escape.py', '/outside', 'tmp.jpg', 'private-data/a.py', 'tests/test_a.py']:
            with self.assertRaises(ValueError):
                candidate.snapshot(self.root, self.files + [bad])
        (self.root / 'cases.txt').write_text('second')
        with self.assertRaises(ValueError):
            candidate.pack(self.root, self.pin, self.home / 'out')
        self.assertFalse((self.home / 'out').exists())
        with self.assertRaises(ValueError):
            candidate.snapshot(self.root, self.files[1:])
        (self.root / 'saved').symlink_to(self.root / 'tests', target_is_directory=True)
        with self.assertRaises(ValueError):
            candidate.snapshot(self.root, self.files + ['saved/test_a.py'])
