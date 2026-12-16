import importlib.util
from pathlib import Path
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts'


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


imports = load('imports')
boundary = load('boundary')


class ImportsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'src'
        self.root.mkdir()

    def source(self, name, text=''):
        path = self.root / f'{name}.py'
        path.write_text(text, encoding='utf-8')
        return path

    def test_collects_nested_and_aliased_imports_without_execution(self):
        self.source('ui', 'raise RuntimeError()\nimport sys, store as db\n'
                          'from pathlib import Path\ndef run():\n    import service, store\n')
        self.source('store')
        self.source('service', 'from store import save as persist')
        self.assertEqual(imports.extract(self.root),
                         {'service': ['store'], 'store': [], 'ui': ['service', 'store']})

    def review(self):
        policy = {'rules': [{'from': 'ui', 'to': 'store', 'via': 'service'}],
                  'owners': {}, 'noCycles': True}
        facts = {'subject': 'a' * 40, 'complete': True,
                 'graph': imports.extract(self.root), 'writes': {}}
        return boundary.review(policy, facts, facts['subject'])

    def test_legal_branch_does_not_mask_indirect_bypass(self):
        self.source('ui', 'import service, helper')
        self.source('service', 'import store')
        self.source('helper', 'def retry(): import store')
        self.source('store')
        self.assertEqual(self.review(), [{'kind': 'forbiddenPath', 'rule': 1,
                                          'path': ['ui', 'helper', 'store']}])
        self.source('helper', 'import service')
        self.assertEqual(self.review(), [])

    def test_rejects_unsupported_imports_and_invalid_syntax(self):
        self.source('store')
        for text in ('import missing_dep', 'from missing_dep import x', 'from . import store',
                     'from .store import x', 'import store.sub', 'from store.sub import x',
                     'from store import *', '__import__(name)', 'load = __import__; load(name)',
                     'import importlib as lib; lib.import_module("store")',
                     'from importlib import import_module as load; load(name)',
                     'import importlib; getattr(importlib, name)("store")',
                     'exec("import store")', 'eval(code)', 'def broken(', 'return 1'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.source('ui', text)
                imports.extract(self.root)

    def test_rejects_empty_directory(self):
        with self.assertRaises(ValueError):
            imports.extract(self.root)

    def test_rejects_package_directory(self):
        self.source('ui')
        (self.root / 'pkg').mkdir()
        with self.assertRaises(ValueError):
            imports.extract(self.root)

    def test_rejects_ambiguous_module_names(self):
        for name in ('__init__', 'sys', 'not-valid', 'class'):
            folder = self.root / name
            folder.mkdir()
            (folder / f'{name}.py').touch()
            with self.subTest(name=name), self.assertRaises(ValueError):
                imports.extract(folder)

    def test_rejects_linked_root_and_module(self):
        path = self.source('ui')
        link = self.root.parent / 'link'
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            imports.extract(link)
        (self.root / 'alias.py').symlink_to(path)
        with self.assertRaises(ValueError):
            imports.extract(self.root)
