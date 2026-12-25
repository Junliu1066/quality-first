"""The same pinned release must work outside the source checkout."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT), *sys.path]):
    import candidate


class Release(unittest.TestCase):
    def test_historical_trial_is_not_relabelled(self):
        for path, digest in [('quality_trial.py', 'c62940f62a281d0448ecf1c1bff5bba44799cc06c3e97e7c4cca17a9043991a4'),
                             ('tests/test_v09_trial.py', '81dfda2ee0f3f0f957afe038beadc78e59cfc96d4772435f61b0a50f13a33e8a')]:
            self.assertEqual(hashlib.sha256((ROOT / path).read_bytes()).hexdigest(), digest)

    def test_no_partial_release_even_if_only_a_transitive_input_is_missing(self):
        files = {name: (ROOT / name).read_bytes() for name in candidate.REQUIRED | candidate.RUNTIME}
        for path in ('scripts/project_profile.py', 'scripts/practice_match.py', 'scripts/experience.py',
                     'scripts/benchmark_match.py', 'scripts/boundary.py', 'scripts/outbound_files.py',
                     'references/benchmarks.json', 'references/practices/evidence.json',
                     'references/practices/platform.json', 'references/transfer.md', 'references/business.md',
                     'references/practices/design.json', 'scripts/practice_terms.py', 'scripts/practice_analogy.py',
                     'references/practices/synonyms.json'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                candidate._release({k: v for k, v in files.items() if k != candidate.SKILL + path})

    def test_minimal_versioned_skill_actually_answers_offline(self):
        names = candidate.REQUIRED | candidate.RUNTIME
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder).resolve() / 'pack'
            result = candidate.pack(ROOT, candidate.snapshot(ROOT, names), target)
            name, = (p for p in result['packages'] if '-skill-' in p)
            with ZipFile(target / name) as archive:
                archive.extractall(target)
            cli = target / 'quality-first/scripts/experience.py'
            run = subprocess.run([sys.executable, '-IB', cli, '--task', 'CSV 导出失败'],
                                 cwd=target, capture_output=True, timeout=10)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(json.loads(run.stdout)['references'][0]['repo'], 'golang/go')
