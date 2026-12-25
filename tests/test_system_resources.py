"""Synthetic snapshots, without running or importing the files being inspected."""
from pathlib import Path
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / 'skills' / 'quality-first'
for folder in ('scripts', 'pr'):
    sys.path.insert(0, str(SKILL / folder))

import impact  # noqa: E402


class Runtime(unittest.TestCase):
    def test_deleted_asset(self):
        files = {'app/main.mjs': b"import './queue.mjs'",
                 'app/queue.mjs': b"// task\nnew Worker(new URL('../job.mjs?v=1', import.meta.url));"}
        pair = dict(before={**files, 'job.mjs': b'run()'}, after=files, modeChanges=set(), conflicts=[], findings=[])
        result = dict(findings=[])
        impact.assess(pair, dict(protected=[], modules={}, owners={}), result)
        self.assertEqual(result['affected'], ['app/main.mjs', 'app/queue.mjs', 'job.mjs'])
        for snapshot in ('base', 'candidate'):
            self.assertIn(dict(snapshot=snapshot, source='job.mjs', consumer='app/queue.mjs', kind='worker', line=2),
                          result['runtimeLinks'])
        self.assertIn(dict(code='RUNTIME_RESOURCE_MISSING', level='gap', path='app/queue.mjs', line=2,
                           related=['job.mjs'], snapshot='candidate'), result['findings'])

    def test_real_paths_not_text_or_forbidden_imports(self):
        files = {'ui/start.js': b'''// new Worker('./bad.js')
const doc = "new URL('./bad.js', import.meta.url)";
const link = new URL('./data.json', import.meta.url);
fork(path.join(__dirname, '..', 'bin', 'go.js'));
spawn(process.execPath, ['./tool.js']);''',
                 'bin/go.js': b'', 'ui/data.json': b'{}', 'tool.js': b''}
        policy = dict(modules={'ui': ['ui/*'], 'bin': ['bin/*']}, forbid=[('ui', 'bin')])
        result = impact.trace({}, files, set(files), policy)
        self.assertEqual({row['source'] for row in result['runtimeLinks']}, {'bin/go.js', 'ui/data.json', 'tool.js'})
        self.assertEqual(result['addedEdges'], [])
        self.assertEqual(result['findings'], [])

    def test_repoint_and_conditional(self):
        old = {'run.js': b"new Worker('./old.js')", 'old.js': b''}
        new = {'run.js': b"if (enabled) { import('./new.js'); }", 'new.js': b''}
        result = impact.trace(old, new, {'old.js', 'new.js', 'run.js'}, {})
        self.assertIn(['run.js', 'new.js'], result['addedEdges'])
        self.assertIn(dict(snapshot='candidate', source='new.js', consumer='run.js', kind='conditional', line=1),
                      result['runtimeLinks'])
        self.assertEqual(result['findings'], [])

    def test_unknown_and_limit(self):
        for source in (b'new Worker(name)', b"new URL('../../outside', import.meta.url)",
                       b"new Worker('/outside')", b'new URL(`./${name}`, import.meta.url)', b'x' * 262145):
            result = impact.trace({}, {'a.js': source}, {'a.js'}, {})
            self.assertNotIn('outside', str(result))
            self.assertTrue(any(row['level'] == 'gap' and row['code'].startswith('RUNTIME_RESOURCE_')
                                for row in result['findings']))

    def test_minimum_package(self):
        import resources
        files = {'start.js': b"import './lib.js'; if (debug) { import('./debug.js'); }",
                 'lib.js': b"new Worker('./work.js')", 'unrelated.js': b'new Worker(name)'}
        optional = ['debug.js', 'work.js']
        bad = resources.slice_package(files, ['start.js'], optional=optional)
        self.assertEqual([item['related'] for item in bad['findings']], [['work.js']])
        files['work.js'] = b"import './start.js'"
        good = resources.slice_package(files, ['start.js'], optional=optional)
        self.assertEqual(good['required'], ['lib.js', 'start.js', 'work.js'])
        self.assertEqual(good['findings'], [])
        strict = resources.slice_package(files, ['start.js'])
        self.assertEqual([item['related'] for item in strict['findings']], [['debug.js']])
        with self.assertRaises(ValueError):
            resources.slice_package(files, ['../outside'])

    def test_computed_suffix_is_not_the_runtime_path(self):
        import resources
        for source in (b"fork(path.join(__dirname, 'job') + '.js');",
                       b"new Worker(new URL('./job', import.meta.url) + '.js');"):
            report = resources.slice_package({'entry.js': source, 'job': b''}, ['entry.js'])
            self.assertEqual([f['code'] for f in report['findings']], ['RUNTIME_RESOURCE_UNKNOWN'])
            self.assertNotIn('job', report['required'])

    def test_constants_are_not_optional(self):
        import resources
        for expression in ('true', '1', 'a || true', '(true)'):
            src = f"if ({expression}) {{ require('./must.js'); }}".encode()
            report = resources.slice_package({'app.cjs': src}, ['app.cjs'], optional=['must.js'])
            self.assertEqual([f['code'] for f in report['findings']], ['RUNTIME_RESOURCE_MISSING'])

    def test_web_routes_are_not_package_assets(self):
        files = {'web.js': b"new URL('/api', location.origin); new URL('./route', base); new URL(value);"}
        result = impact.trace({}, files, set(files), {})
        self.assertFalse([f for f in result['findings'] if f['code'].startswith('RUNTIME_RESOURCE_')])
        self.assertEqual(result['runtimeLinks'], [])

    def test_path_comparison_is_not_package_loading(self):
        source = b"const disallowed = new URL('../legacy', import.meta.url);\n"
        source += b"export function valid(value) { return value !== disallowed.href; }"
        old = {'src/policy.mjs': source}
        new = {'src/policy.mjs': source + b'\n'}
        for prior, missing in ((old, False), (old | {'legacy': b'data'}, True)):
            result = impact.trace(prior, new, set(prior), {})
            self.assertEqual('RUNTIME_RESOURCE_MISSING' in {f['code'] for f in result['findings']}, missing)
            self.assertEqual({r['kind'] for r in result['runtimeLinks']}, {'url'})
        for operation in ('readFileSync', 'readFile', 'createReadStream'):
            code = f"{operation}(new URL('./seed.json', import.meta.url));".encode()
            result = impact.trace({}, {'app.mjs': code}, {'app.mjs'}, {})
            self.assertIn('RUNTIME_RESOURCE_MISSING', [f['code'] for f in result['findings']])

    def test_asset_repoint_and_indirect_read_preserve_missing_evidence(self):
        src = b"const input = new URL('./rules.dat', import.meta.url);\n"
        original = src + b'fs.readFileSync(input);'
        prior = {'main.mjs': original, 'rules.dat': b'old'}
        for candidate in (original.replace(b'rules.dat', b'gone.dat'), src + b'fs.readFileSync(input);',
                          src + b'const bytes = await readFile(input);'):
            base = prior if b'gone' in candidate else {'main.mjs': src}
            result = impact.trace(base, {'main.mjs': candidate}, {'main.mjs'}, {})
            self.assertIn('RUNTIME_RESOURCE_MISSING', [f['code'] for f in result['findings']])
        # The source of a comparison changing is still not proof of a read.
        redirect = src.replace(b'rules.dat', b'gone.dat')
        result = impact.trace({'main.mjs': src, 'rules.dat': b'old'}, {'main.mjs': redirect}, {'main.mjs'}, {})
        self.assertNotIn('RUNTIME_RESOURCE_MISSING', [f['code'] for f in result['findings']])
        result = impact.trace({'main.mjs': src}, {'main.mjs': src + b'fs.writeFileSync(input, value);'},
                              {'main.mjs'}, {})
        self.assertNotIn('RUNTIME_RESOURCE_MISSING', [f['code'] for f in result['findings']])

    def test_line_break_ends_assignment_but_not_continuation(self):
        source = b"const input = new URL('./data.txt', import.meta.url)\n"
        for suffix, expected in ((b'', []), (b'+ extra\n', ['RUNTIME_RESOURCE_UNKNOWN']),
                                 (b'.pathname\n', ['RUNTIME_RESOURCE_UNKNOWN'])):
            files = {'main.js': source + suffix + b'fs.readFileSync(input)\n', 'data.txt': b'rules'}
            result = impact.trace({}, files, set(files), {})
            self.assertEqual([f['code'] for f in result['findings'] if f['code'].startswith('RUNTIME_')], expected)
