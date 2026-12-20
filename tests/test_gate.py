import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import demo  # noqa: E402


class GateTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        base = Path(work.name) / '离线 shop'
        shutil.copytree(demo.EXAMPLES, base)
        self.source = base / 'shop'
        self.adapter = base / 'adapter.py'
        self.policy = base / 'policy.json'

    def check(self, expected=None):
        return demo.execute(self.source, self.adapter, self.policy, expected)

    def test_policy_and_source_changes_invalidate(self):
        clean = self.check()
        self.assertEqual(clean['status'], 'LOCAL_PASS')
        self.assertEqual(self.check(clean['subject']), clean)
        for path in (self.policy, self.adapter, self.source / 'pricing.py'):
            old = path.read_bytes()
            path.write_bytes(old + b'\n')
            self.assertEqual(self.check(clean['subject'])['status'], 'STALE')
            path.write_bytes(old)

    def test_an_indirect_path_alone_blocks(self):
        with (self.source / 'ui.py').open('a') as stream:
            stream.write('\nimport helper\n')
        result = self.check()
        self.assertEqual(result['status'], 'BLOCK')
        self.assertEqual(result['findings'][0]['path'], ['ui', 'helper', 'store'])
        self.assertFalse(any(g['failed'] for g in result['groups'].values()))

    def test_foreign_writer_alone_blocks(self):
        with (self.source / 'ui.py').open('a') as stream:
            stream.write('\ndef another(view): view.total = 1\n')
        result = self.check()
        self.assertEqual(result['status'], 'BLOCK')
        self.assertEqual(result['findings'][0]['writerCheck']['status'], 'REVIEW')

    def test_style_alone_blocks(self):
        with (self.source / 'ui.py').open('a') as stream:
            stream.write('\ndef discarded(items=[]): pass\n')
        result = self.check()
        self.assertEqual(result['status'], 'BLOCK')
        self.assertEqual(result['groups']['lint']['failed'], ['no-mutable-default'])

    def test_hidden_charge_breaks_business_not_neighbors(self):
        path = self.source / 'pricing.py'
        path.write_text(path.read_text().replace('n * 100', 'n * 100 + (500 if n == 99 else 0)'))
        result = self.check()
        self.assertEqual(result['status'], 'BLOCK')
        self.assertIn('ninety-nine-items', result['groups']['business']['failed'])
        self.assertEqual(result['groups']['regression']['failed'], [])

    def test_amount_overflow_and_precision(self):
        path = self.source / 'pricing.py'
        original = path.read_text()
        for expression, case in (('(n * 100) & 65535', 'large-quantity'),
                                 ('int(float(n) * 100)', 'exact-cents')):
            with self.subTest(expression=expression):
                path.write_text(original.replace('n * 100', expression))
                result = self.check()
                self.assertEqual(result['status'], 'BLOCK')
                self.assertIn(case, result['groups']['business']['failed'])
                self.assertEqual(result['groups']['regression']['failed'], [])

    def test_save_reads_actual_entries_not_receipt(self):
        path = self.source / 'store.py'
        original = path.read_text()
        for write in ('_entries.extend([value, value])', '_entries.append(value + 1)',
                      '_entries.append(value)\n    _entries.append(value)\n    _entries.pop()',
                      '_entries.append(float(value))', '_entries[:] = [value]', 'pass'):
            with self.subTest(write=write):
                path.write_text(original.replace('_entries.append(value)', write))
                result = self.check()
                self.assertEqual(result['status'], 'BLOCK')
                self.assertEqual(result['groups']['business']['failed'], ['save-once'])

    def test_preview_shows_integer_zero_without_saving(self):
        path = self.source / 'ui.py'
        original = path.read_text()
        for action in ('render(view, 1)', 'render(view, 0)\n    service.save(0)', 'pass',
                       'render(view, 0)\n    service.save(0)\n    service.helper.store._entries.pop()'):
            with self.subTest(action=action):
                path.write_text(original.replace('render(view, 0)', action))
                result = self.check()
                self.assertEqual(result['status'], 'BLOCK')
                self.assertEqual(result['groups']['regression']['failed'], ['preview-read-only'])

    def test_rejected_save_leaves_store_unchanged(self):
        path = self.source / 'service.py'
        original = path.read_text()
        for action, case in (('if n < 0: helper.save(0)', 'rejected-save-no-write'),
                             ('if n < 0: helper.save(0); helper.store._entries.pop()', 'rejected-save-no-write'),
                             ('if n < 0: helper.store._entries[0] = 700.0', 'rejected-save-no-write'),
                             ('if n < 0: helper.store._entries.clear()', 'rejected-save-no-write'),
                             ('if n is False: helper.save(0)', 'reject-boolean')):
            with self.subTest(action=action):
                path.write_text(original.replace('def save(n):', f'def save(n):\n    {action}'))
                result = self.check()
                self.assertEqual(result['status'], 'BLOCK')
                self.assertEqual(result['groups']['regression']['failed'], [case])

    def test_boolean_regression_alone_blocks(self):
        path = self.source / 'pricing.py'
        path.write_text(path.read_text().replace('type(n) is not int', 'not isinstance(n, int)'))
        result = self.check()
        self.assertEqual(result['status'], 'BLOCK')
        self.assertEqual(result['groups']['regression']['failed'], ['reject-boolean'])

    def test_false_is_not_zero_quantity(self):
        path = self.source / 'pricing.py'
        path.write_text(path.read_text().replace('type(n) is not int',
                                                '(type(n) is not int and n is not False)'))
        result = self.check()
        self.assertEqual(result['status'], 'BLOCK')
        self.assertEqual(result['groups']['regression']['failed'], ['reject-boolean'])

    def test_constructed_mutable_defaults(self):
        path = self.source / 'ui.py'
        original = path.read_text()
        for expression in ('list()', 'dict()', 'set()', '[x for x in range(3)]'):
            with self.subTest(expression=expression):
                path.write_text(original + f'\ndef leak(history={expression}): pass\n')
                self.assertEqual(self.check()['groups']['lint']['failed'], ['no-mutable-default'])

    def test_invalid_coverage_cannot_pass(self):
        policy = json.loads(self.policy.read_text())
        policy['cases']['lint'] = ['a']
        self.policy.write_text(json.dumps(policy))
        for payload in ('{}', '{"a":"skipped"}', '{"a":true,"a":true}', '{"b":true}', '[]', 'bad'):
            with self.subTest(payload=payload):
                self.adapter.write_text(f'print({payload!r})\n')
                self.assertEqual(self.check()['status'], 'UNVERIFIED')
        self.adapter.write_text('raise SystemExit(1)\n')
        self.assertEqual(self.check()['status'], 'UNVERIFIED')

    def test_changed_during_execution(self):
        with self.adapter.open('a') as stream:
            stream.write('\n(Path(sys.argv[2]) / "ui.py").write_text("# changed")\n')
        self.assertEqual(self.check()['status'], 'STALE')

    def test_empty_required_group_is_rejected(self):
        policy = json.loads(self.policy.read_text())
        policy['cases']['business'] = []
        self.policy.write_text(json.dumps(policy))
        self.assertEqual(self.check()['status'], 'UNVERIFIED')
