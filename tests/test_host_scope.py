"""Exercise the shipped read-only paths independently of legacy ranking."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT), *sys.path]):
    import candidate


class HostScope(TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        pin = candidate.snapshot(ROOT, candidate.REQUIRED | candidate.RUNTIME)
        result = candidate.pack(ROOT, pin, home / 'out')
        name, = (p for p in result['packages'] if '-skill-' in p)
        with ZipFile(home / 'out' / name) as archive:
            archive.extractall(home)
        self.skill = home / 'quality-first'

    def test_audit_without_search_still_rejects_changed_material(self):
        for module in ('practice_match', 'practice_terms', 'benchmark_match'):
            (self.skill / 'scripts' / (module + '.py')).unlink()
        command = [sys.executable, '-IB', 'scripts/experience.py', '--audit']
        report = json.loads(subprocess.check_output(command, cwd=self.skill))
        self.assertEqual(report['status'], 'AUDITED')
        self.assertEqual(report['references'], [])
        self.assertEqual(report['audit']['upstream']['cards'], 318)
        self.assertEqual(report['audit']['comparisons']['cards'], 199)
        path = self.skill / 'references/practices/workflows.json'
        cards = json.loads(path.read_bytes())
        cards[0]['probe'] = 'Do not trust changed material.'
        path.write_text(json.dumps(cards))
        bad = subprocess.run(command, cwd=self.skill, capture_output=True)
        self.assertEqual(bad.returncode, 2)
        self.assertEqual(json.loads(bad.stdout)['status'], 'UNVERIFIED')

    def test_host_can_follow_the_library_without_a_query_command(self):
        pages = [self.skill / 'SKILL.md', self.skill / 'adapters/README.md',
                 *self.skill.glob('references/**/*.md'), ROOT / 'README.md', ROOT / 'README.en.md']
        for page in pages:
            with self.subTest(page=page.name):
                routes = re.findall(r'experience\.py\s+--(?!audit)\S+|(?:benchmark\.py|"\$B") match\b', page.read_text())
                self.assertEqual(routes, [])
        guide = self.skill / 'references/experience.md'
        linked = set(re.findall(r'\]\((practices/\w+\.json)\)', guide.read_text()))
        for name in 'foundations web services platform business clients storage languages design workflows'.split():
            path = f'practices/{name}.json'
            self.assertIn(path, linked)
            rows = json.loads((guide.parent / path).read_bytes())
            self.assertTrue(rows)
            for row in rows:
                for item in row.get('points', [row]):
                    self.assertTrue(all(item[k] for k in ('topic', 'ask', 'probe', 'avoid')))

    def test_project_templates_and_read_only_calibration_are_portable(self):
        for name in ('QUALITY.md', 'PROJECT-NOTES.md'):
            self.assertTrue((self.skill / 'references' / name).is_file(), name)
        project = self.skill.parent / 'sample'
        project.mkdir()
        (project / 'service.py').write_text('def credit(): pass\n')
        (project / 'AGENTS.md').write_text('Existing project instructions.\n')
        before = {path: path.read_bytes() for path in project.iterdir()}
        output = subprocess.check_output([sys.executable, '-IB', self.skill / 'pr/standard.py', project],
                                         cwd=project, text=True)
        self.assertIn('AGENTS.md', output)
        self.assertIn('草案', output)
        self.assertIn('references/QUALITY.md', output)
        self.assertEqual(before, {path: path.read_bytes() for path in project.iterdir()})
