"""Check the navigation a reader gets from the minimal standalone skill ZIP."""
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT), *sys.path]):
    import candidate


# Pin the routes independently of the archive inventory: a deleted link is also a regression.
STAGES = {
    'references/foundation/index.md': 'business baseline architecture experience',
    'references/guardrails/index.md': 'inspection discovery architecture offline pr',
    'references/acceptance/index.md': 'behavior proof native surfaces system privacy release',
    'references/learning/index.md': 'memory learning',
}
ROUTES = {page: {f'references/{name}.md' for name in guides.split()} for page, guides in STAGES.items()}
ROUTES['SKILL.md'] = set(STAGES) | {'adapters/README.md'}
ROUTES['adapters/README.md'] = set(STAGES) | {'SKILL.md', 'references/experience.md'}
ADAPTER_COMMANDS = {'scripts/experience.py', 'pr/assess.py'}


class StagesAccess(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        home = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.pin = candidate.snapshot(ROOT, candidate.REQUIRED | candidate.RUNTIME)
        result = candidate.pack(ROOT, cls.pin, home / 'pack')
        name, = (name for name in result['packages'] if '-skill-' in name)
        with ZipFile(home / 'pack' / name) as archive:
            archive.extractall(home)
        cls.skill = home / 'quality-first'

    def local_files(self, source):
        page = self.skill / source
        files = set()
        for href in re.findall(r'\[[^\]]*\]\(([^)]+)\)', page.read_text(encoding='utf-8')):
            link = urlsplit(href)
            if link.scheme in ('http', 'https') or href.startswith('#'):
                continue
            path = Path(unquote(link.path))
            self.assertFalse(link.scheme or link.netloc or path.is_absolute(), (source, href))
            target = page.parent / path
            resolved = target.resolve()
            self.assertTrue(resolved.is_relative_to(self.skill) and target.is_file(), (source, href))
            files.add(resolved.relative_to(self.skill).as_posix())
        return files

    def test_minimal_skill_reaches_each_entry_and_its_local_guides(self):
        for page, required in ROUTES.items():
            with self.subTest(page=page):
                self.assertLessEqual(required, self.local_files(page))
        adapter = (self.skill / 'adapters/README.md').read_text(encoding='utf-8')
        for command in sorted(ADAPTER_COMMANDS):
            self.assertIn(command, adapter)
            self.assertTrue((self.skill / command).is_file(), command)

    def test_pack_rejects_each_missing_entry_or_linked_file(self):
        required = ADAPTER_COMMANDS.union(*ROUTES.values())
        for page in ROUTES:
            required.update(self.local_files(page))
        for index, missing in enumerate(sorted(required)):
            with self.subTest(missing=missing):
                partial = self.pin.copy()
                del partial[candidate.SKILL + missing]
                destination = self.skill.parent / f'incomplete-{index}'
                with self.assertRaises(ValueError):
                    candidate.pack(ROOT, partial, destination)
                self.assertFalse(destination.exists())
