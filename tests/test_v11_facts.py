"""Inventory and delta evidence from immutable, synthetic bytes only."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1] / 'skills' / 'quality-first'
with patch.object(sys, 'path', [str(SKILL / 'pr'), str(SKILL / 'scripts'), *sys.path]):
    from inspection_facts import collect


def codes(result, snapshot='current'):
    return {r['code'] for r in result['evidence'] if r['snapshot'] == snapshot}


class InspectionFacts(unittest.TestCase):
    def test_inventory_finds_existing_cycle_and_shared_writes_without_fake_delta(self):
        files = {'hold.py': b'import gate\nasync def hold(item): item.blocked = True; await save(item)',
                 'gate.py': b'import hold\ndef accept(item):\n if item.blocked: return False',
                 'reset.py': b'def reset(item): item.blocked = False',
                 'tests/test_gate.py': b'import gate\nitem.blocked = True\nretry()',
                 'ui.py': b'print(widget.blocked)'}
        result = collect(None, files, set())
        self.assertEqual(result['affected'], set(files))
        self.assertEqual({e['snapshot'] for e in result['evidence']}, {'current'})
        self.assertTrue({'DEPENDENCY_CYCLE', 'SHARED_STATE', 'MULTIPLE_WRITERS', 'FAILURE_GUARD'} <= codes(result))
        self.assertIn(dict(source='hold.py', consumer='gate.py', line=3, kind='shared', snapshot='current'), result['links'])
        self.assertNotIn('blocked', repr(result))
        self.assertNotIn('tests/', repr(result['evidence']))
        self.assertNotIn('ui.py', repr(result['links']))
        self.assertEqual(result['coverage'], [dict(stack='python', engine='python-ast', files=5)])

    def test_delta_traverses_each_snapshot_independently_including_mode_changes(self):
        old = {'one.py': b'retry()', 'two.py': b'import one', 'three.py': b'pass', 'run.py': b'pass',
               'four.py': b'import run', 'other.py': b'recover()'}
        new = {**old, 'two.py': b'pass', 'three.py': b'import two'}
        del new['one.py']
        # Only seed one.py and run.py: a new edge must not extend the deleted import.
        result = collect(old, new, {'one.py', 'run.py'})
        self.assertEqual(result['affected'], {'one.py', 'two.py', 'run.py', 'four.py'})
        self.assertEqual(codes(result, 'base'), {'RECOVERY'})
        self.assertFalse(codes(result))
        self.assertIn(dict(snapshot='base', source='one.py', consumer='two.py', line=1, kind='import'), result['links'])

    def test_divergence_needs_two_original_owners_and_a_surviving_rule(self):
        before = {'a.py': b'def fee(total):\n if total > 10: return 1',
                  'b.py': b'def gift(total):\n if total > 10: return 2',
                  'c.py': b'def load(size):\n if size > 10: return 2'}
        after = {**before, 'a.py': b'def fee(total):\n if total > 20: return 1'}
        self.assertEqual(codes(collect(None, before, set())), {'DUPLICATE_DECISION'})
        self.assertFalse(codes(collect(None, after, set())))
        diff = collect(before, after, {'a.py'})
        self.assertEqual(codes(diff), {'DECISION_DIVERGENCE'})
        self.assertEqual(diff['affected'], {'a.py', 'b.py'})
        self.assertEqual(codes(collect(after, before, {'a.py'})), {'DUPLICATE_DECISION'})

    def test_python_and_web_only_signal_executable_contexts(self):
        files = {'core.py': b'if now >= state.retry_at:\n recover()\nif state.blocked: raise RuntimeError()',
                 'app.ts': b'// retry()\nif (state.blocked) return false;\nsetTimeout(() => resume(), 100);',
                 'noise.js': b'/* retry() */ const doc = `if (blocked) recover()`; const help = "timeout()";',
                 'noise.py': b'"""if blocked: retry()"""\n# recover()\nlabel = "timeout()"',
                 'app.spec.ts': b'setTimeout(recover, 42);', 'doc.md': b'retry()'}
        result = collect(None, files, set())
        self.assertEqual({(r['path'], r['line'], r['code']) for r in result['evidence']}, {
            ('core.py', 1, 'TIME_BOUND'), ('core.py', 2, 'RECOVERY'), ('core.py', 3, 'FAILURE_GUARD'),
            ('app.ts', 2, 'FAILURE_GUARD'), ('app.ts', 3, 'TIME_BOUND'), ('app.ts', 3, 'RECOVERY')})
        self.assertIn('LEXICAL_ONLY', result['gaps'])

    def test_reader_change_locates_writers_and_test_consumers_without_test_only_risk(self):
        files = {'a.js': b'function put(){ item.count = 1; }\nfunction clear(){ item.count = 0; }',
                 'b.js': b'export function show(){ return item.count; }',
                 'b.test.js': b'import "./b.js"; retry()', 'c.js': b'other.count = 1;'}
        result = collect(files, files, {'b.js'})
        self.assertEqual(result['affected'], {'a.js', 'b.js', 'b.test.js'})
        self.assertEqual(codes(result), {'MULTIPLE_WRITERS', 'SHARED_STATE'})
        self.assertFalse(codes(collect(files, files, {'b.test.js'})))

    def test_gaps_do_not_disclose_literals_or_execute_sources(self):
        result = collect(None, {'a.py': b'raise RuntimeError("should not run")\nexec(variable)',
                                'b.py': b'if private_marker', 'c.js': b'\xff', 'd.xyz': b'pass',
                                'e.py': b'x' * 300000}, set())
        self.assertTrue({'BINARY_OR_ENCODING', 'DYNAMIC_REFERENCE', 'PARSE_FAILED', 'UNSUPPORTED_STACK',
                         'ANALYSIS_LIMIT'} <= set(result['gaps']))
        self.assertNotIn('private_marker', repr(result))
        self.assertNotIn('should not run', repr(result))

    def test_dense_shared_state_is_bounded_and_reports_omission(self):
        files = {f'f{i}.py': b'item.total = item.total + 1' for i in range(200)}
        result = collect(None, files, set())
        self.assertIn('ANALYSIS_LIMIT', result['gaps'])
        self.assertLess(len(result['links']), 5000)
        self.assertEqual(result['affected'], set(files))

    def test_literal_storage_keys_are_private_and_scoped_by_receiver(self):
        files = {'save.py': b'cache["private_marker"] = value',
                 'read.py': b'print(cache.get("private_marker"))',
                 'other.py': b'print(labels.get("private_marker"))',
                 'a.js': b'localStorage.setItem("private_marker", value);',
                 'b.js': b'const current = localStorage.getItem("private_marker");'}
        result = collect({}, files, {'save.py', 'a.js'})
        self.assertEqual(result['affected'], {'save.py', 'read.py', 'a.js', 'b.js'})
        self.assertEqual({(e['source'], e['consumer'], e['line']) for e in result['links']},
                         {('save.py', 'read.py', 1), ('a.js', 'b.js', 1)})
        self.assertNotIn('private_marker', repr(result))

    def test_clear_block_and_schedule_recovery_without_incidental_labels(self):
        files = {'resume.py': b'item.blocked = False\nloop.call_later(30, retry)',
                 'resume.js': b'item.blocked = false;\nsetInterval(probe, 5000);',
                 'labels.py': b'failure_message = "try again"\ntimeout_label = "later"',
                 'labels.js': b'const failureMessage = "try again"; const timeoutLabel = "later";'}
        result = collect(None, files, set())
        self.assertEqual({(e['path'], e['line'], e['code']) for e in result['evidence']}, {
            ('resume.py', 1, 'RECOVERY'), ('resume.py', 2, 'TIME_BOUND'), ('resume.py', 2, 'RECOVERY'),
            ('resume.js', 1, 'RECOVERY'), ('resume.js', 2, 'TIME_BOUND'), ('resume.js', 2, 'RECOVERY')})

    def test_web_decisions_require_same_input_and_historical_split(self):
        old = {'a.js': b'if (amount >= 10) pay();', 'b.js': b'if (amount >= 10) gift();',
               'c.js': b'if (days >= 10) wait();'}
        new = {**old, 'a.js': b'if (amount >= 20) pay();'}
        self.assertEqual(codes(collect(None, old, set())), {'DUPLICATE_DECISION'})
        self.assertFalse(codes(collect(None, new, set())))
        self.assertEqual(codes(collect(old, new, {'a.js'})), {'DECISION_DIVERGENCE'})

    def test_deleted_dependency_keeps_unresolved_consumer_but_not_test_only_writes(self):
        files = {'lib.py': b'item.count = 1', 'view.py': b'import lib',
                 'tests/test_view.py': b'import view\nitem.count = 2\nprint(item.count)'}
        result = collect(files, {p: v for p, v in files.items() if p != 'lib.py'}, {'lib.py'})
        self.assertEqual(result['affected'], set(files))
        self.assertIn('DYNAMIC_REFERENCE', result['gaps'])
        self.assertFalse(result['evidence'])
        self.assertEqual(codes(collect(None, files, set())), set())

    def test_bound_repeated_signals_without_hiding_other_codes_or_blame(self):
        result = collect(None, {'a.py': b'retry()\n' * 3000 + b'if blocked: deny()',
                                'b.py': b'pass', 'c.py': b'if broken', 'd.js': b'const x = 1;'}, set())
        self.assertLess(len(result['evidence']), 200)
        self.assertEqual(codes(result), {'RECOVERY', 'FAILURE_GUARD'})
        self.assertIn('ANALYSIS_LIMIT', result['gaps'])
        self.assertEqual(result['gapFiles'], ['a.py', 'c.py', 'd.js'])
