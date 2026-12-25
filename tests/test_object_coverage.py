"""Exercise the file-level static coverage shown by the public inspection CLI."""
import unittest

import test_v11_modes as modes


def objects(view):
    return {row['path']: row for row in view['objects']}


class ObjectCoverage(unittest.TestCase):
    setUp = modes.Modes.setUp
    query = modes.Modes.query
    git = modes.Modes._git

    def test_checkup_distinguishes_analysis_roles_gaps_and_exclusions(self):
        for name, text in {
            'hold.py': 'def hold(item): item.blocked = True',
            'gate.py': 'def send(item): return not item.blocked',
            'test_gate.py': 'from gate import send\ndef test_send(): assert send(item)',
            'plugin.py': 'exec(private_marker)',
            'invalid.py': 'def broken(',
            'opaque.xyz': 'private_marker',
            'notes.md': 'private_marker',
            '.env': 'private_marker',
        }.items():
            (self.root / name).write_text(text)
        (self.root / 'dist').mkdir()
        (self.root / 'dist/copy.py').write_text('private_marker')
        private = self.query('checkup', codes=(2,))
        self.assertNotIn('hold.py', str(private))
        hidden, = private['objectCoverage']['views']
        self.assertEqual(set(objects(hidden)), set(private['affected']))
        for key in objects(hidden):
            self.assertRegex(key, '^file-[a-f0-9]{12}$')
        report = self.query('checkup', '--locations', '--expect', private['subject'], codes=(2,))
        for secret in ('private_marker', '.env', 'copy.py'):
            self.assertNotIn(secret, str(report))
        coverage = report['objectCoverage']
        self.assertIs(coverage['businessEvidence'], False)
        self.assertEqual(coverage['excluded'], dict(artifact=1, private=1))
        view, = coverage['views']
        self.assertIsNone(view['against'])
        self.assertIsNone(view['affected'])
        self.assertEqual(view['inventory'], dict(discovered=7, analyzed=4, candidates=3, testsOnly=1, unknown=3))
        rows = objects(view)
        self.assertEqual(len(rows), 7)
        self.assertEqual(rows['test_gate.py']['role'], 'testsOnly')
        self.assertEqual(rows['hold.py']['role'], 'candidate')
        self.assertEqual(rows['plugin.py']['gaps'], ['DYNAMIC_REFERENCE'])
        self.assertTrue(rows['plugin.py']['analyzed'])
        self.assertEqual(rows['invalid.py']['gaps'], ['PARSE_FAILED'])
        self.assertEqual(rows['opaque.xyz']['gaps'], ['UNSUPPORTED_STACK'])
        self.assertEqual(rows['notes.md']['gaps'], [])
        for name in ('invalid.py', 'opaque.xyz', 'notes.md'):
            self.assertFalse(rows[name]['analyzed'])
            self.assertEqual(rows[name]['role'], 'unknown')
        self.assertIn(('hold.py', 'gate.py', 'shared'),
                      {(r['source'], r['consumer'], r['kind']) for r in report['links']})
        self.assertIn('recovery', {q['topic'] for q in report['questions']})

    def test_daily_traces_shared_reader_and_callers_without_listing_unrelated_files(self):
        for root, value in ((self.old, 1), (self.root, 2)):
            (root / 'store.py').write_text(f'def put(item): item.total = {value}')
            (root / 'view.py').write_text('def read(item): return item.total')
            (root / 'app.py').write_text('from view import read\ndef show(item): return read(item)')
            (root / 'test_app.py').write_text('import app\ndef test_amount(): assert app.show(item) == 1')
            (root / 'unrelated.xyz').write_text('opaque')
        report = self.query('daily', '--before', self.old, '--locations')
        self.assertNotIn('unrelated.xyz', str(report))
        self.assertEqual(report['changed'], ['store.py'])
        self.assertEqual(report['gaps'], [])
        for view in report['objectCoverage']['views']:
            self.assertEqual(view['inventory']['discovered'], 5)
            self.assertEqual(view['affected'], 4)
            self.assertEqual({p: row['via'] for p, row in objects(view).items()},
                             {'store.py': 'changed', 'view.py': 'shared', 'app.py': 'import', 'test_app.py': 'import'})
            self.assertEqual(objects(view)['test_app.py']['role'], 'testsOnly')

    def test_removed_provider_keeps_the_current_import_gap_and_stale_has_no_coverage(self):
        (self.old / 'lib.py').write_text('def read(): return 1')
        for root in (self.old, self.root):
            (root / 'view.py').write_text('from lib import read\ndef show(): return read()')
        args = ['--before', self.old, '--locations']
        report = self.query('daily', *args, codes=(2,))
        prior, current = report['objectCoverage']['views']
        self.assertEqual((prior['snapshot'], current['snapshot']), ('base', 'current'))
        self.assertEqual(objects(prior)['view.py']['gaps'], [])
        self.assertNotIn('lib.py', objects(current))
        self.assertEqual(objects(current)['view.py']['via'], 'prior-impact')
        self.assertIn('DYNAMIC_REFERENCE', objects(current)['view.py']['gaps'])
        (self.root / 'lib.py').write_text('def read(): return 2')
        stale = self.query('daily', *args, '--expect', report['subject'], codes=(3,))
        self.assertIsNone(stale['objectCoverage'])

    def test_actual_merge_compares_the_result_to_each_ordered_parent(self):
        git = self.git
        git('init', '--template=', '-q')

        def commit(message, *parents):
            git('add', '.')
            return git('commit-tree', git('write-tree'), *parents, '-m', message)

        caller = self.root / 'caller.py'
        provider = self.root / 'value.py'
        caller.write_text('from value import n\ndef show(): return int(n())')
        provider.write_text('def n(): return 1')
        ancestor = commit('original')
        caller.write_text('from value import n\ndef show(): return n() + 1')
        base = commit('left', '-p', ancestor)
        git('read-tree', ancestor)
        git('checkout-index', '-f', '--', 'caller.py')
        provider.write_text('def n(): return "1"')
        head = commit('right', '-p', ancestor)
        caller.write_text('from value import n\ndef show(): return n() + 1')
        (self.root / 'manual.py').write_text('exec(private_marker)')
        result = commit('resolution', '-p', base, '-p', head)
        args = ['--base', base, '--head', head, '--locations']
        preview = self.query('daily', *args)
        self.assertNotIn('manual.py', str(preview))
        actual = self.query('daily', *args, '--result', result, codes=(2,))
        self.assertEqual(actual['identities']['result'], result)
        self.assertEqual(actual['merge']['resultOnly'], ['manual.py'])
        views = {(v['against'], v['snapshot']): objects(v) for v in actual['objectCoverage']['views']}
        self.assertEqual(set(views), {('base', 'base'), ('base', 'current'), ('head', 'head'), ('head', 'current')})
        for parent in ('base', 'head'):
            self.assertNotIn('manual.py', views[parent, parent])
            self.assertEqual(views[parent, 'current']['manual.py']['gaps'], ['DYNAMIC_REFERENCE'])
        self.assertEqual(views['base', 'current']['caller.py']['via'], 'import')
        self.assertEqual(views['head', 'current']['caller.py']['via'], 'changed')
        self.assertNotIn('value.py', views['head', 'current'])
        wrong = self.query('daily', '--base', head, '--head', base, '--result', result, codes=(2,))
        self.assertEqual(wrong['gaps'], ['RESULT_PARENT_MISMATCH'])
        self.assertIsNone(wrong['objectCoverage'])
