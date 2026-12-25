"""Only related, source-free signals should inform recovery questions."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1] / 'skills' / 'quality-first'
with patch.object(sys, 'path', [str(SKILL / 'pr'), str(SKILL / 'scripts'), *sys.path]):
    from inspection_facts import collect


def reasons(result):
    return {(row['path'], row['line'], row['code']) for row in result['evidence'] if row.get('recoveryReason')}


class GuardLinks(unittest.TestCase):
    def test_reject_and_set_same_field_only(self):
        files = {'a.py': b'def send(private_marker, refused):\n if private_marker.blocked: return False\n'
                         b' if refused: private_marker.blocked = True\n return not refused\n'
                         b'def hours(timeout): return timeout / 3600'}
        result = collect(None, files, set())
        self.assertEqual(reasons(result), {('a.py', 2, 'FAILURE_GUARD'), ('a.py', 3, 'FAILURE_GUARD')})
        self.assertNotIn('private_marker', repr(result))
        self.assertNotIn('blocked', repr(result))
        self.assertEqual(result.get('inventory', {}).get('candidates'), 1)

    def test_shared_guard_across_owners_and_files(self):
        files = {'a.py': b'def hold(item): item.blocked = True\ndef send(item): return not item.blocked',
                 'b.py': b'def read(item): return item.blocked', 'c.py': b'print(label.blocked)'}
        self.assertEqual(reasons(collect(None, files, set())),
                         {('a.py', 1, 'FAILURE_GUARD'), ('a.py', 2, 'FAILURE_GUARD'), ('b.py', 1, 'FAILURE_GUARD')})

    def test_mapping_guard_and_clear(self):
        files = {'a.py': b'def accept(item):\n if item.get("blocked"): return False\n item["blocked"] = True\n'
                         b'def clear(item): item["blocked"] = False'}
        self.assertEqual(reasons(collect(None, files, set())),
                         {('a.py', 2, 'FAILURE_GUARD'), ('a.py', 3, 'FAILURE_GUARD'), ('a.py', 4, 'RECOVERY')})

    def test_guard_and_call_share_function_not_just_file(self):
        files = {'a.py': b'def send(item):\n if item.blocked: return False\n return retry(item)\n'
                         b'def other(): return resume()'}
        self.assertEqual(reasons(collect(None, files, set())), {('a.py', 2, 'FAILURE_GUARD'), ('a.py', 3, 'RECOVERY')})

    def test_conditional_call_and_class_local_fields(self):
        files = {'a.py': b'class A:\n def hold(self): self.blocked = True\n'
                         b'class B:\n def send(self): return not self.blocked\n'
                         b'def send(item):\n if item.blocked:\n  retry(item)'}
        self.assertEqual(reasons(collect(None, files, set())), {('a.py', 6, 'FAILURE_GUARD'), ('a.py', 7, 'RECOVERY')})

    def test_lexical_web_guard_does_not_merge_different_roots(self):
        files = {'a.js': b'function send(item){\n if(item.blocked) return false;\n item.blocked = true;\n}',
                 'b.js': b'function send(a,b){\n if(a.job.blocked) return false;\n b.job.blocked = true;\n}',
                 'c.js': b'function hold(a){ a.job.blocked = true; }\nfunction send(b){ return !b.job.blocked; }'}
        self.assertEqual(reasons(collect(None, files, set())), {('a.js', 2, 'FAILURE_GUARD'), ('a.js', 3, 'FAILURE_GUARD')})

    def test_scheduler_and_callback(self):
        files = {'a.py': b'loop.call_at(42, svc.probe)', 'b.js': b'setTimeout(() => resume(), 20);',
                 'c.ts': b'setInterval(retry, 10);', 'd.py': b'loop.call_at(42, display)\nretry()'}
        self.assertEqual(reasons(collect(None, files, set())),
                         {(p, 1, code) for p in ('a.py', 'b.js', 'c.ts') for code in ('TIME_BOUND', 'RECOVERY')})

    def test_no_cross_snapshot_or_test_only_partner(self):
        old = {'a.py': b'def hold(item): item.blocked = True', 'tests/test_gate.py': b'print(item.blocked)'}
        new = {'a.py': b'def send(item): return not item.blocked'}
        result = collect(old, new, {'a.py'})
        self.assertEqual({row['snapshot'] for row in result['evidence']}, {'base', 'current'})
        self.assertFalse(reasons(result))
        self.assertNotIn('inventory', result)

    def test_weak_signals_survive_without_spurious_pairing(self):
        for source in (b'def toggle(item):\n was = item.blocked\n item.blocked = not was',
                       b'def send(a,b):\n if a.blocked: return False\n b.blocked = True',
                       b'def send(a,b):\n if a.blocked: return False\n b.blocked = False',
                       b'def parse(x):\n try: return int(x)\n except ValueError: return 0\ndef hours(timeout): return timeout / 3600',
                       b'def send(item):\n if item.blocked: return False\n def nested(): return retry(item)'):
            with self.subTest(source=source):
                result = collect(None, {'a.py': source}, set())
                self.assertGreaterEqual(len(result['evidence']), 2)
                self.assertFalse(reasons(result))
