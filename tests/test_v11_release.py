"""Verify a movable, self-contained pair of read-only inspection entry points."""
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


class Release11(unittest.TestCase):
    def test_minimal_versioned_package_checks_a_project_without_git(self):
        self.assertEqual(candidate.RELEASE, '1.1.0-rc.1')
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            pin = candidate.snapshot(ROOT, candidate.REQUIRED | candidate.RUNTIME)
            packages = candidate.pack(ROOT, pin, home/'output')['packages']
            name, = [n for n in packages if '-skill-' in n]
            with ZipFile(home/'output'/name) as z:
                z.extractall(home)
            app = home/'sample'
            app.mkdir()
            (app/'feature.py').write_text('import check\n')
            (app/'check.py').write_text('import feature\n')
            cli = home/'quality-first/pr/assess.py'
            run = subprocess.run([sys.executable, '-IB', cli, 'checkup', app, '--json'],
                                 capture_output=True, text=True, timeout=10, cwd=home)
            self.assertEqual(run.returncode, 0, run.stderr)
            data = json.loads(run.stdout)
            self.assertEqual(data['release'], '1.1.0-rc.1')
            self.assertIn('DEPENDENCY_CYCLE', str(data['evidence']))
            self.assertIs(data['authorized'], False)

    def test_two_modes_require_their_modules_and_instructions(self):
        files = {p: (ROOT/p).read_bytes() for p in candidate.RUNTIME | candidate.REQUIRED}
        for path in ['pr/assess.py', 'pr/inspection_scope.py', 'pr/inspection_facts.py', 'references/inspection.md']:
            with self.subTest(path=path), self.assertRaises(ValueError):
                candidate._release({name: b for name, b in files.items() if name != candidate.SKILL+path})

    def test_skill_is_explicit_about_opt_in_and_preserves_original_proof(self):
        entry = (ROOT/candidate.SKILL/'SKILL.md').read_text()
        for term in ['日常开发', '项目体检', '用户明确', '复核', '合并', '没有新请求', '只读',
                     '(references/inspection.md)', '(references/behavior.md)', '(references/proof.md)']:
            self.assertIn(term, entry, term)
        self.assertLess(len(entry.encode()), 4772)
