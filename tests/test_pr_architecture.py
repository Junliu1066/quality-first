"""Static PR checks use synthetic sources; none of the inputs are imported."""
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / 'skills' / 'quality-first'
for folder in ('scripts', 'pr'):
    sys.path.insert(0, str(SKILL / folder))

import architecture  # noqa: E402


def review(before, after, **policy):
    changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
    return architecture.analyze(before, after, changed, policy)


def issues(result, level):
    return [(f['code'], f['path']) for f in result['findings'] if f['level'] == level]


class Architecture(unittest.TestCase):
    def test_second_writer(self):
        before = {'save.py': b'def edit(doc): doc.revision += 1',
                  'view.py': b'def show(doc): return doc.revision',
                  'index.py': b'def read(doc): return doc["revision"]',
                  'other.py': b'def read(job): return job.revision'}
        after = dict(before, **{'view.py': b'def show(doc):\n    doc["revision"] = 0'})
        result = review(before, after, modules={'core': ['save.py'], 'ui': ['view.py']},
                        writers={'revision': 'core'})
        self.assertEqual(issues(result, 'block'), [('UNAUTHORIZED_WRITE', 'view.py')])
        self.assertEqual(result['writers'], {'revision': ['save.py', 'view.py']})
        self.assertIn('index.py', result['affected'])
        self.assertNotIn('other.py', result['affected'])
        self.assertIn(('MULTIPLE_WRITERS', 'view.py'), issues(review(before, after), 'warn'))
        self.assertEqual(issues(review(before, after), 'block'), [])

    def test_forbidden_chain(self):
        before = {'ui/page.py': b'from . import bridge', 'ui/bridge.py': b'import api',
                  'api.py': b'', 'storage.py': b'', 'other.py': b'import storage'}
        rules = {'modules': {'view': ['ui/page.py'], 'disk': ['storage.py']},
                 'forbid': [['view', 'disk']]}
        after = dict(before, **{'api.py': b'from storage import save'})
        result = review(before, after, **rules)
        self.assertEqual(result['addedEdges'], [['api.py', 'storage.py']])
        self.assertEqual(result['affected'], ['api.py', 'ui/bridge.py', 'ui/page.py'])
        self.assertEqual(result['modules'], ['view'])
        self.assertEqual(issues(result, 'block'), [('FORBIDDEN_DEPENDENCY', 'ui/page.py')])
        self.assertEqual(issues(review({}, before, **rules), 'block'), [])
        edited = dict(after, **{'api.py': b'\nfrom storage import save'})
        self.assertEqual(issues(review(after, edited, **rules), 'block'), [])
        bypass = dict(after, **{'ui/page.py': b'from . import bridge\nimport storage'})
        self.assertTrue(issues(review(after, bypass, **rules), 'block'))

    def test_removed_and_renamed(self):
        before = {'old.py': b'cache.count = 1', 'board.py': b'import old',
                  'feed.py': b'n = cache.count', '入口.py': b'import feed', 'else.py': b''}
        after = {p: b for p, b in before.items() if p != 'old.py'}
        after['新.py'] = b'cache.total = 1'
        result = review(before, after)
        self.assertEqual(result['affected'], ['board.py', 'feed.py', 'old.py', '入口.py', '新.py'])
        self.assertEqual(result['removedEdges'], [['board.py', 'old.py']])
        self.assertEqual(result['writers'], {'total': ['新.py']})

    def test_js_hints(self):
        before = {'ui/a.tsx': b"export {go} from '../logic.js';", 'logic.ts': b'',
                  'lib/index.js': b'', 'entry.cjs': b"require('./ui/a')",
                  'read.js': b'const n = cart.size === 3;'}
        after = dict(before, **{'logic.ts': b"// import './read'\nimport './lib';\ncart['size']++;"})
        result = review(before, after, modules={'view': ['ui/*'], 'disk': ['lib/*']},
                        writers={'size': 'disk'}, forbid=[['view', 'disk']])
        self.assertEqual(result['addedEdges'], [['logic.ts', 'lib/index.js']])
        self.assertEqual(result['affected'], ['entry.cjs', 'logic.ts', 'read.js', 'ui/a.tsx'])
        self.assertEqual(result['writers'], {'size': ['logic.ts']})
        self.assertEqual(issues(result, 'block'), [])
        self.assertIn(('POSSIBLE_UNAUTHORIZED_WRITE', 'logic.ts'), issues(result, 'gap'))
        self.assertIn(('POSSIBLE_FORBIDDEN_DEPENDENCY', 'ui/a.tsx'), issues(result, 'gap'))

    def test_gaps(self):
        result = review({}, {'broken.py': b'if private_marker', 'x.go': b'package x',
                             'dyn.py': b'setattr(obj, field, 1)', 'lazy.js': b'import(name)',
                             '数据.py': b'\x80', 'text.md': b'plain'})
        self.assertEqual(sorted(issues(result, 'gap')), sorted([
            ('PARSE_GAP', 'broken.py'), ('PARSE_GAP', '数据.py'), ('UNSUPPORTED_SOURCE', 'x.go'),
            ('DYNAMIC_ACCESS', 'dyn.py'), ('DYNAMIC_ACCESS', 'lazy.js')]))
        self.assertNotIn('private_marker', str(result))

    def test_decisions(self):
        old = {'first.py': b'def check(item):\n    if item.value > 42: return False'}
        new = dict(old, **{'next.py': b'def save(item):\n    if item.value > 42:\n        item.valid = False\n        sink.write(item)'})
        result = review(old, new)
        lines = {f['code']: f['line'] for f in result['findings']}
        self.assertEqual(lines['DUPLICATE_DECISION'], 2)
        self.assertEqual(lines['MIXED_RESPONSIBILITY'], 1)
        self.assertEqual(issues(result, 'block'), [])

    def test_large_cycle(self):
        before = {f'm{i}.py': f'import m{i+1}'.encode() for i in range(1600)}
        after = dict(before, **{'m1600.py': b'import m0'})
        result = review(before, after)
        self.assertEqual(len(result['affected']), 1601)
        self.assertIn('DEPENDENCY_CYCLE', {f['code'] for f in result['findings']})

    def test_new_entry_in_same_file(self):
        before = {'api.py': b'def old(env): env.count = 0'}
        after = {'api.py': b'def preview(env): env.count += 1\n' + before['api.py']}
        result = review(before, after, modules={'core': ['service.py']}, writers={'count': 'core'})
        self.assertEqual(issues(result, 'block'), [('UNAUTHORIZED_WRITE', 'api.py')])
        self.assertEqual(result['findings'][0]['line'], 1)
        self.assertIn(('MULTIPLE_WRITERS', 'api.py'), issues(result, 'warn'))

    def test_existing_dynamic_import_outside_change_and_unrelated_classes(self):
        before = {'worker.py': b'importlib.import_module(name)',
                  'other.py': b'class Data:\n    def read(self): return self.size'}
        after = dict(before, **{'new.py': b'class Box:\n    def init(self): self.size = 0'})
        self.assertEqual(review(before, after)['affected'], ['new.py'])
        self.assertEqual(review(before, after)['findings'], [])

    def test_relative_package_initializer_and_renamed_consumer(self):
        before = {'pkg/__init__.py': b'', 'pkg/doc.py': b'', 'app.py': b'import pkg.doc'}
        after = dict(before, **{'pkg/__init__.py': b'from . import doc'})
        result = review(before, after)
        self.assertIn('app.py', result['affected'])
        self.assertEqual(result['addedEdges'], [['pkg/__init__.py', 'pkg/doc.py']])

    def test_removed_dependency_is_not_assumed_external(self):
        before = {'start.py': b'import impl', 'impl.py': b''}
        result = review(before, {'start.py': before['start.py']})
        self.assertIn(('UNRESOLVED_IMPORT', 'start.py'), issues(result, 'gap'))

    def test_long_expression_is_a_gap(self):
        result = review({}, {'deep.py': b'x = ' + b'y+' * 10000 + b'1'})
        self.assertIn(('PARSE_GAP', 'deep.py'), issues(result, 'gap'))
