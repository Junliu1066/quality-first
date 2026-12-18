import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts/benchmark_match.py'
spec = importlib.util.spec_from_file_location('benchmark_match', SCRIPT)
match = importlib.util.module_from_spec(spec)
spec.loader.exec_module(match)


class MatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'project'
        self.root.mkdir()

    def files(self, *names):
        for name in names:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

    def test_detects_production_suffixes(self):
        self.files('src/app.py', 'src/view.jsx', 'lib.mjs', 'page.tsx', 'App.vue',
                   'main.go', 'Main.java', 'src/lib.rs')
        with patch.object(Path, 'open', side_effect=AssertionError('read file')):
            self.assertEqual(match.detect(self.root),
                             ['go', 'java', 'javascript', 'python', 'rust', 'typescript', 'vue'])

    def test_detects_native_sources(self):
        self.files('app/src/main/kotlin/Home.kt', 'Sources/Home.swift')
        with patch.object(Path, 'open', side_effect=AssertionError('read file')):
            self.assertEqual(match.detect(self.root), ['kotlin', 'swift'])

    def test_ignores_native_test_sources_and_build_manifests(self):
        self.files('app/src/androidTest/kotlin/Fixture.kt', 'src/test/Fake.kt',
                   'HomeTest.kt', 'AppTests/Fixture.swift', 'AppUITests/Driver.swift',
                   'HomeTests.swift', 'build.gradle.kts', 'Package.swift')
        self.assertEqual(match.detect(self.root), [])

    def test_ignores_dependencies_tests_and_unknown_files(self):
        self.files('node_modules/a.js', 'vendor/lib.go', 'build/a.ts', 'dist/App.vue',
                   '.git/a.rs', '.cache/lib.py', 'tests/a.py', 'src/test/A.java',
                   'test_queue.py', 'main_test.go', 'A.test.js', 'a.spec.ts',
                   'QueueTest.java', 'conftest.py', 'main.cpp', 'README.md')
        self.assertEqual(match.detect(self.root), [])

    def test_skips_symlinks(self):
        outside = self.root.parent / 'outside'
        outside.mkdir()
        (outside / 'app.py').touch()
        (self.root / 'linked').symlink_to(outside, target_is_directory=True)
        (self.root / 'linked.py').symlink_to(outside / 'app.py')
        self.assertEqual(match.detect(self.root), [])
        with self.assertRaises(ValueError):
            match.detect(self.root / 'linked')

    def test_rejects_incomplete_scan(self):
        self.files('main.go', 'src/file.py')
        entries = iter([self.root / 'main.go', self.root / 'src'])
        with patch.object(Path, 'iterdir', side_effect=[entries, PermissionError()]):
            with self.assertRaises(ValueError):
                match.detect(self.root)

    def test_filters_stack_and_topic_in_order(self):
        cards = [{'stack': 'python', 'topic': 'queue'}, {'stack': 'go', 'topic': 'queue'},
                 {'stack': 'python', 'topic': 'cache'}]
        self.assertEqual(match.select(cards, ['python']), [cards[0], cards[2]])
        self.assertEqual(match.select(cards, ['python'], 'queue'), [cards[0]])
        self.assertEqual(match.select(cards, ['python'], ''), [])

    def test_rejects_empty_stacks(self):
        self.assertEqual(match.select([{'stack': 'python', 'topic': 'queue'}], [], 'queue'), [])
