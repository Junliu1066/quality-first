"""A single inventory per snapshot, never a cross-run cache."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
sys.path[:0] = [str(SKILL / d) for d in ('pr', 'scripts')]
import isolation  # noqa: E402


class ScanBudget(unittest.TestCase):
    def setUp(self):
        self.scope = {'ui/__init__.py': b'', 'ui/show.py': b'def show(x): return x\n'}
        self.files = {**self.scope, 'other.py': b'price = 4\n'}

    def closed(self, policy):
        return isolation._closed(self.files, self.scope, {k: [] for k in self.scope}, 'ui/', policy)

    def test_one_static_index_per_snapshot_and_no_stale_cache(self):
        with patch.object(isolation.stacks, 'index', wraps=isolation.stacks.index) as index:
            self.assertTrue(self.closed({}))
            self.assertEqual(index.call_count, 1)
            self.files['other.py'] = b'from ui.show import show\n'
            self.assertFalse(self.closed({}))
            self.assertEqual(index.call_count, 2)

    def test_boundary_both_directions(self):
        for a, b in [('ui/show.py', 'other.py'), ('other.py', 'ui/show.py')]:
            with self.subTest(provider=a):
                self.assertFalse(self.closed({'contracts': {'balance': {'providers': [a], 'consumers': [b]}}}))

    def test_entry_budget(self):
        self.assertLess((SKILL / 'SKILL.md').stat().st_size, 4900)
