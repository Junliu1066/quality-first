"""Exercise public review views on disposable sources. Matching is not a verdict."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'skills/quality-first/pr/review.py'

with patch.object(sys, 'path', [str(ROOT), *sys.path]):
    import candidate as build


def release_files():
    return build.REQUIRED | {p.relative_to(ROOT).as_posix() for p in CLI.parents[1].rglob('*')
                             if p.is_file() and p.suffix in build.TEXT}


def entry(name, condition='amount >= 100'):
    return f'def {name}(amount):\n    if {condition}: return 8\n    return 0\n'


class Maintenance(unittest.TestCase):
    def review(self, before, after, *options, code=2):
        with tempfile.TemporaryDirectory() as folder:
            old, new = [Path(folder, name) for name in ('old', 'new')]
            for root, files in ((old, before), (new, after)):
                root.mkdir()
                for name, source in files.items():
                    (root / name).write_text(source, encoding='utf-8')
            result = subprocess.run([sys.executable, '-IB', CLI, new, '--before', old, '--json', *options],
                                    cwd=folder, capture_output=True, timeout=20)
            self.assertEqual(result.stderr, b'')
            self.assertEqual(result.returncode, code)
            data = json.loads(result.stdout)
            self.assertFalse(data['authorized'])
            return data

    def test_same_module_points_to_both_conditions_without_ordering_a_refactor(self):
        original = entry('preview')
        data = self.review({'service.py': original}, {'service.py': original + entry('settle')}, '--locations')
        hints = [f for f in data['findings'] if f['code'] == 'DUPLICATE_DECISION']
        self.assertEqual(len(hints), 1)
        self.assertEqual((hints[0]['level'], hints[0]['line'], hints[0]['related'], hints[0]['relatedLines']),
                         ('warn', 5, ['service.py'], [2]))
        self.assertEqual(data['assessment']['business'], 'unknown')

    def test_mirrored_comparison_is_only_a_lead_and_cannot_expose_symbols(self):
        original = {'offer.py': entry('hiddenPreview')}
        data = self.review(original, original | {'shipping.py': entry('hiddenShip', '100 <= amount')})
        self.assertIn(('DUPLICATE_DECISION', 'warn'), [(r['code'], r['level']) for r in data['findings']])
        for value in ('hiddenShip', 'amount', 'shipping.py', 'offer.py'):
            self.assertNotIn(value, json.dumps(data))

    def test_changed_one_side_leaves_an_old_consumer_to_inspect(self):
        first = {'offer.py': entry('preview'), 'payment.py': entry('settle')}
        later = first | {'offer.py': entry('preview', 'amount >= 120')}
        data = self.review(first, later, '--locations')
        changes = [r for r in data['findings'] if r['code'] == 'DECISION_DIVERGENCE']
        self.assertEqual(len(changes), 1)
        self.assertEqual((changes[0]['path'], changes[0]['line'], changes[0]['related'], changes[0]['level']),
                         ('offer.py', 2, ['payment.py'], 'warn'))
        self.assertEqual(data['assessment']['coverage'], 'unresolved')

    def test_no_spurious_drift_for_joint_change_deletion_or_formatting(self):
        first = {'offer.py': entry('preview'), 'payment.py': entry('settle')}
        for later in ({name: src.replace('100', '120') for name, src in first.items()},
                      {'offer.py': entry('preview')}, first | {'offer.py': '\n' + entry('preview')},
                      first | {'offer.py': 'from payment import settle\ndef preview(amount): return settle(amount)\n'}):
            with self.subTest(files=list(later)):
                rows = self.review(first, later)['findings']
                self.assertFalse({'DECISION_DIVERGENCE', 'DUPLICATE_DECISION'} & {r['code'] for r in rows})

    def test_converging_thresholds_keep_each_unmodified_counterpart_visible(self):
        before = {'offer.py': entry('preview') + entry('payment'),
                  'stock.py': entry('quote', 'amount >= 80') + entry('book', 'amount >= 80')}
        after = {'offer.py': before['offer.py'].replace('100', '120', 1),
                 'stock.py': before['stock.py'].replace('80', '120', 1),
                 'other.py': entry('independent', 'amount >= 120')}
        result = self.review(before, after, '--locations')
        splits = [(r['path'], r['related'], r['relatedLines']) for r in result['findings']
                  if r['code'] == 'DECISION_DIVERGENCE']
        self.assertCountEqual(splits, [('offer.py', ['offer.py'], [5]), ('stock.py', ['stock.py'], [5])])

    def test_one_owner_with_repeated_condition_is_not_a_second_entry(self):
        src = 'def quote(amount):\n    if amount >= 100: amount -= 8\n    if amount >= 100: return 1\n'
        self.assertNotIn('DUPLICATE_DECISION', {r['code'] for r in self.review({}, {'one.py': src})['findings']})

    def test_same_file_drift_keeps_the_surviving_location_after_a_line_shift(self):
        name = 'pair.py'
        old = entry('preview') + entry('charge')
        data = self.review({name: old}, {name: '\n' + old.replace('100', '120', 1)}, '--locations')
        rows = [r for r in data['findings'] if r['code'] == 'DECISION_DIVERGENCE']
        self.assertEqual([(r['line'], r['relatedLines']) for r in rows], [(3, [6])])

    def test_no_join_by_literal_alone_or_by_missing_counterpart(self):
        before = {'preview.py': entry('show'), 'fee.py': entry('fare', 'amount > 100')}
        after = before | {'preview.py': entry('show', 'amount >= 120')}
        for sources in (before, after):
            findings = self.review({}, sources)['findings']
            self.assertFalse({'DUPLICATE_DECISION', 'DECISION_DIVERGENCE'} & {i['code'] for i in findings})

    def test_advice_projects_one_decision_without_changing_scope(self):
        before = {'offer.py': entry('preview')}
        after = before | {'pay.py': entry('settle')}
        full = self.review(before, after)
        summary = self.review(before, after, '--brief')
        self.assertEqual(full.get('quality'), [{'code': 'DUPLICATE_DECISION', 'guide': 'references/architecture.md'}])
        for key in ('quality', 'assessment', 'subject', 'counts'):
            self.assertEqual(summary[key], full[key])
        self.assertNotIn('reviewTasks', summary)

    def test_version_matches_packaged_runtime_and_preserves_wire_format(self):
        old, current = {}, {'notes.md': 'notes'}
        default = self.review(old, current, code=0)
        self.assertEqual((default['release'], default['version']), ('1.1.0-rc.1', '0.8.0-rc.1'))
        strict = self.review(old, current, '--strict')
        self.assertEqual((strict['release'], strict['version']), ('1.1.0-rc.1', '1.1.0-rc.1'))
        self.assertEqual(strict['build'], default['build'])
        self.assertNotEqual(strict['subject'], default['subject'])

    def test_release_in_both_archive_names_and_manifest(self):
        files = release_files()
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder).resolve() / 'candidate'
            result = build.pack(ROOT, build.snapshot(ROOT, files), dest)
            for package in result['packages']:
                with ZipFile(dest / package) as z:
                    prefix = 'quality-first/' + (build.SKILL if '-source-' in package else '')
                    self.assertIn(b"RELEASE = '1.1.0-rc.1'", z.read(prefix + 'scripts/qf_version.py'))
                    self.assertIn(prefix + 'pr/navigation.py', z.namelist())
        self.assertEqual(result['release'], '1.1.0-rc.1')
        self.assertEqual(set(result['packages']), {
            f"Quality-First-{kind}-1.1.0-rc.1-{result['build'][:12]}.zip" for kind in ('source', 'skill')})

    def test_incomplete_release_inventory_stops_before_writing(self):
        names = release_files()
        for omit in ('scripts/qf_version.py', 'pr/navigation.py', 'references/navigation.json'):
            with self.subTest(omit=omit), tempfile.TemporaryDirectory() as folder:
                dest = Path(folder).resolve() / 'candidate'
                pin = build.snapshot(ROOT, names - {build.SKILL + omit})
                with self.assertRaises(ValueError):
                    build.pack(ROOT, pin, dest)
                self.assertFalse(dest.exists())

    def test_docs_and_entry_expose_the_new_workflow_offline(self):
        skill = CLI.parents[1]
        entry_text = (skill / 'SKILL.md').read_text()
        self.assertLess(len(entry_text.encode()), 4772)
        self.assertIn('解耦', entry_text.split('---\n')[-1])
        self.assertIn('不拆', (skill / 'references/architecture.md').read_text())
        self.assertIn('失效', (skill / 'references/business.md').read_text())
        for name in ('README.md', 'README.en.md', 'skills/quality-first/references/pr.md'):
            self.assertIn('1.1.0-rc.1', (ROOT / name).read_text())
