"""Exercise the installed discovery CLI against independent, synthetic snapshots."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts'


class BehaviorDiscovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / 'current'
        self.old = self.base / 'old'
        self.root.mkdir()
        self.old.mkdir()

    def put(self, files, old=False):
        for path, text in files.items():
            file = (self.old if old else self.root) / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding='utf-8')

    def scan(self, changed, *, previous=False, scripts=SCRIPTS, code=0):
        args = ['--baseline', self.old] if previous else []
        proc = subprocess.run([sys.executable, '-IB', scripts / 'discover.py', self.root, changed, *args],
                              cwd=self.root, capture_output=True, timeout=10)
        self.assertEqual(proc.stderr, b'')
        self.assertEqual(proc.returncode, code, proc.stdout[:800])
        report = json.loads(proc.stdout)
        self.assertIs(report['authorized'], False)
        self.assertIs(report['complete'], False)
        return report

    def test_any_entry_reaches_writer_bridge_and_pure_caller(self):
        self.put({'A.java': 'package p; class Store { void save(){obj.put("height", n);} }',
                  'lib/B.kt': 'package p\nfun relay(store: Store) = store.save()',
                  'ui/C.kt': 'package ui\nimport p.relay\nfun render() = relay(current)',
                  'other/D.kt': 'package other\nfun relay() = 1',
                  'table.py': 'row.get("height")'})
        for seed in ('A.java', 'lib/B.kt', 'ui/C.kt', 'table.py'):
            with self.subTest(seed=seed):
                result = self.scan(seed)
                self.assertEqual(result['affected'], ['A.java', 'lib/B.kt', 'table.py', 'ui/C.kt'])
                self.assertEqual(result['relations'], [
                    dict(snapshot='candidate', source='A.java', consumer='lib/B.kt', line=2, kind='possible-import'),
                    dict(snapshot='candidate', source='lib/B.kt', consumer='ui/C.kt', line=2, kind='possible-import'),
                ])
                self.assertNotIn('relay', str(result))

    def test_no_stitched_relation_through_snapshot_or_shared_key(self):
        self.put({'A.swift': 'struct Store {}', 'B.swift': 'func relay(_ v: Store) {}',
                  'old.py': 'x.get("one")', 'slot.kt': 'x.get("one")'}, old=True)
        self.put({'A.swift': 'struct Store {}', 'B.swift': 'func relay() {}', 'C.swift': 'relay()',
                  'slot.kt': 'class Slot { val key = x.get("two") }', 'D.kt': 'val s=Slot()'})
        result = self.scan('A.swift', previous=True)
        self.assertEqual(result['affected'], ['A.swift', 'B.swift'])
        self.assertEqual(result['relations'], [dict(snapshot='baseline', source='A.swift', consumer='B.swift',
                                                    line=1, kind='possible-import')])
        self.assertNotIn('D.kt', self.scan('old.py', previous=True)['affected'])

    def test_known_imports_and_unmapped_or_dynamic_remain_distinct(self):
        self.put({'db.py': 'row["size"] = n', 'read.py': 'import db', 'route.py': 'import read',
                  'nothing.py': 'x = 1'})
        result = self.scan('route.py')
        self.assertEqual(result['affected'], ['db.py', 'read.py', 'route.py'])
        self.assertEqual({edge['kind'] for edge in result['relations']}, {'import'})
        self.assertIn(dict(file='nothing.py', reason='unmapped_change'), self.scan('nothing.py', code=2)['unknown'])
        self.put({'db.py': 'row.get(name)'})
        result = self.scan('db.py', code=2)
        self.assertIn('unresolved_key', {row['reason'] for row in result['unknown']})

    def test_callers_on_both_sides_of_shared_data(self):
        self.put({'a.py': 'row["width"] = n', 'b.py': 'import a',
                  'c.py': 'n = row.get("width")', 'd.py': 'import c'})
        for seed in ('b.py', 'd.py'):
            with self.subTest(seed=seed):
                self.assertEqual(self.scan(seed)['affected'], ['a.py', 'b.py', 'c.py', 'd.py'])

    def test_ambiguous_calls_are_not_confirmed_imports(self):
        self.put({'a.kt': 'package q\nclass Shape', 'b.kt': 'package q\nclass Shape',
                  'page.kt': 'package q\nval current = Shape()'})
        result = self.scan('page.kt', code=2)
        self.assertIn('AMBIGUOUS_IMPORT', {row['reason'] for row in result['unknown']})
        self.assertEqual({row['reason'] for row in result['limitations']}, {'UNSUPPORTED_SOURCE'})
        self.assertEqual({row['kind'] for row in result['relations']}, {'possible-import'})

    def test_scripts_only_keeps_literal_discovery_without_project_imports(self):
        scripts = self.base / 'package/scripts'
        scripts.mkdir(parents=True)
        for file in SCRIPTS.glob('*.py'):
            shutil.copyfile(file, scripts / file.name)
        self.put({'db.py': 'x.get("side")', 'route.py': 'import db', 'relations.py': 'raise RuntimeError()'})
        report = self.scan('db.py', scripts=scripts)
        self.assertEqual(report['affected'], ['db.py'])
        self.assertEqual(report['relations'], [])
        self.scan('route.py', scripts=scripts, code=2)
