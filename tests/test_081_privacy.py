"""Cross-check isolation and privacy at the public launch and outbound boundaries."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import test_behavior as behavior
import test_outbound as outbound
import test_q08_isolation as scoped

SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
sys.path[:0] = [str(SKILL / d) for d in ('pr', 'scripts')]
import evidence  # noqa: E402
import isolation  # noqa: E402


class IsolationBoundary(unittest.TestCase):
    setUp = scoped.IsolationTest.setUp
    setup_exports = scoped.IsolationTest.setup_exports
    provision = scoped.IsolationTest.provision
    save_plan = scoped.IsolationTest.save_plan
    pin = scoped.IsolationTest.pin
    pin_exports = scoped.IsolationTest.pin_exports
    prepare = scoped.IsolationTest.prepare
    cli = scoped.IsolationTest.cli

    def rejected(self):
        self.setup_exports()
        pre = self.cli(*self.options)
        report = self.cli(*self.options, '--expect', pre.get('subject', '1' * 64), '--exercise')
        self.assertFalse(self.marker.exists())
        self.assertEqual(report['isolated'][0]['state'], 'unresolved')
        self.assertIn('ISOLATION_DEPENDENCY', report['isolated'][0]['blockedBy'])
        return next(f['detail'] for f in report['findings'] if f['code'] == 'ISOLATION_DEPENDENCY')

    def test_unchanged_missing_python_dependency_is_not_an_external_js_gap(self):
        for root in (self.old, self.new):
            (root / 'web/legacy.py').write_text('from .missing import value\n')
        self.assertIn('包外', self.rejected())

    def test_initializer_does_not_prove_missing_sibling_exists(self):
        for root in (self.old, self.new):
            (root / 'web/__init__.py').write_text('')
            (root / 'web/legacy.py').write_text('from . import missing\n')
        self.assertIn('包外', self.rejected())

    def test_unsupported_call_explains_alternative_without_echoing_source(self):
        for root in (self.old, self.new):
            (root / 'api/__init__.py').write_text('hidden_marker = len([])\n')
        detail = self.rejected()
        self.assertIn('调用', detail)
        self.assertIn('原生', detail)
        self.assertNotIn('hidden_marker', detail)

    def test_only_outside_js_can_have_local_gaps(self):
        selected = {'api/__init__.py': b''}
        for ext in ('js', 'mjs', 'cjs', 'ts', 'jsx', 'tsx'):
            with self.subTest(ext=ext):
                files = {**selected, f'view.{ext}': b'import "./missing.js";'}
                self.assertEqual(isolation._closed(files, selected, {'api/__init__.py': []}, 'api/', {}),
                                 ext in ('js', 'mjs', 'cjs'))

    def test_unresolved_rows_keep_only_their_own_rule_and_shared_failures(self):
        result = dict(_behaviorIds={'R1': 'save', 'R2': 'show'},
                      isolated=[dict(behaviorId='show', state='unresolved')], findings=[
                          dict(level='block', code='RULE_VIOLATION', rule='R1'),
                          dict(level='gap', code='RULE_UNVERIFIED', rule='R2'),
                          dict(level='stale', code='ISOLATION_STALE')])
        isolation.finish(result)
        self.assertEqual(result['isolated'][0]['blockedBy'], ['ISOLATION_STALE', 'RULE_UNVERIFIED'])


class SnapshotBoundary(unittest.TestCase):
    setUp = behavior.Audit.setUp
    cli = behavior.Audit.cli
    prepare = behavior.Audit.prepare

    def test_unchanged_sensitive_ancestor_stops_observer(self):
        marker = self.home / 'started'
        self.observer.write_text(behavior.OBSERVER.replace('source = Path', f'Path({str(marker)!r}).touch()\nsource = Path'))
        for root in (self.old, self.new):
            (root / 'credentials.json').mkdir()
            (root / 'credentials.json/note.txt').write_text('synthetic')
        pre = self.prepare()
        result = self.cli(*self.extra, '--exercise', '--expect', pre['subject'], code=1)
        self.assertFalse(marker.exists())
        self.assertIn('UNSAFE_SNAPSHOT', {f['code'] for f in result['findings']})

    def test_static_sensitive_ancestor_matches_execution(self):
        (self.new / 'id_rsa').mkdir()
        (self.new / 'id_rsa/note.txt').write_text('synthetic')
        report = self.cli('--locations')
        self.assertIn('SENSITIVE_PATH', {f['code'] for f in report['findings']})
        self.assertNotIn('id_rsa', str(report))

    def test_managed_phases_and_variant_refuse_sensitive_ancestor(self):
        path = 'cache.db/module.py'
        for phase in ('before', 'headFiles', 'after'):
            with self.subTest(phase=phase):
                pair = dict(before={}, headFiles={}, after={})
                pair[phase][path] = b'count = 1'
                self.assertEqual(evidence.unsafe_snapshot(pair, True), phase)
        self.assertTrue(evidence.unsafe(path, b'count = 2'))

    def test_direct_variant_does_not_materialize_or_collect(self):
        with patch.object(evidence, 'collect') as collect:
            run = evidence.measure('variant', {'cache.db/module.py': b'count = 2'}, set(),
                                   dict(runner='python', required=['check']))
        collect.assert_not_called()
        self.assertEqual(run['status'], 'NEEDS_EVIDENCE')


class OutboundBoundary(unittest.TestCase):
    setUp = outbound.OutboundTest.setUp
    run_cli = outbound.OutboundTest.run_cli

    def test_same_file_is_blocked_from_parent_inside_and_through_alias(self):
        parent = self.root
        folder = parent / 'private-data/nested'
        folder.mkdir(parents=True)
        target = folder / 'notes.md'
        target.write_bytes(outbound.SAFE)
        alias = parent / 'public'
        alias.symlink_to(folder, target_is_directory=True)
        for cwd, path in ((parent, target), (folder, target.name), (folder, target), (parent, alias / target.name)):
            with self.subTest(cwd=cwd.name, path=str(path)):
                self.root = cwd
                result = self.run_cli(1, 'files', path)
                self.assertEqual(result['issues'], [dict(item=1, rules=['PRIVATE_FILE'])])
                self.assertNotIn('scopeSha256', result)
        self.root = parent
        self.run_cli(0, 'files', self.text)

    def test_sensitive_alias_and_archive_ancestor_are_not_waived(self):
        folder = self.root / 'normal'
        folder.mkdir()
        (folder / 'notes.md').write_bytes(outbound.SAFE)
        alias = self.root / 'credentials.json'
        alias.symlink_to(folder, target_is_directory=True)
        self.run_cli(1, 'files', alias / 'notes.md')
        self.bundle.write_bytes(outbound.archive([('cache.db/notes.md', outbound.SAFE)]))
        self.run_cli(1, 'files', self.bundle)
