"""Local falsification examples, not executions of the referenced upstream projects."""
from contextlib import closing
from datetime import date
import hashlib
import io
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
with patch.object(sys, 'path', [str(SKILL / 'scripts'), *sys.path]):
    import practice_catalog as catalog


class Sink(io.BytesIO):
    def __init__(self, refuse_tail):
        super().__init__()
        self.refuse_tail = refuse_tail

    def write(self, chunk):
        if self.refuse_tail and self.tell():
            raise OSError('tail refused')
        return super().write(chunk)


def export(refuse_tail, finish_first):
    target = Sink(refuse_tail)
    writer = io.BufferedWriter(target, buffer_size=16)
    writer.write(b'item,qty\n')
    writer.flush()
    writer.write(b'b,0\n')
    reported = not finish_first
    try:
        writer.flush()
        reported = True
    except OSError:
        pass
    data = target.getvalue()
    target.refuse_tail = False
    writer.close()
    return reported, data


def save(path, *, rollback_inner, use_savepoint, rollback_outer=False):
    with closing(sqlite3.connect(path)) as db:
        db.execute('CREATE TABLE actions (name TEXT PRIMARY KEY)')
        db.execute("INSERT INTO actions VALUES ('prior')")
        db.commit()
        db.execute("INSERT INTO actions VALUES ('outer')")
        if use_savepoint:
            db.execute('SAVEPOINT inner_action')
        db.execute("INSERT INTO actions VALUES ('inner')")
        if rollback_inner and use_savepoint:
            db.execute('ROLLBACK TO inner_action')
        if use_savepoint:
            db.execute('RELEASE inner_action')
        if rollback_outer:
            db.rollback()
        else:
            db.commit()
    with closing(sqlite3.connect(path)) as fresh:
        return [row[0] for row in fresh.execute('SELECT name FROM actions ORDER BY rowid')]


class Transfer(unittest.TestCase):
    def test_buffer_acceptance_does_not_prove_tail_delivery(self):
        self.assertEqual(export(True, False), (True, b'item,qty\n'))
        self.assertEqual(export(True, True), (False, b'item,qty\n'))
        for finish_first in (True, False):
            self.assertEqual(export(False, finish_first), (True, b'item,qty\nb,0\n'))

    def test_failed_inner_step_only_discards_its_own_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            all_rows = ['prior', 'outer', 'inner']
            self.assertEqual(save(root / 'fault', rollback_inner=True, use_savepoint=False), all_rows)
            self.assertEqual(save(root / 'fixed', rollback_inner=True, use_savepoint=True), ['prior', 'outer'])
            self.assertEqual(save(root / 'ok', rollback_inner=False, use_savepoint=True), all_rows)
            self.assertEqual(save(root / 'reject', rollback_inner=False, use_savepoint=True,
                                  rollback_outer=True), ['prior'])

    def test_only_documented_verified_pairs_can_offer_a_local_experiment(self):
        registry = catalog.document(catalog.ROOT / 'evidence.json')
        checked = date.fromisoformat(registry['checked'])
        cards = catalog.load_catalog(today=checked)
        upgraded = {c['id']: c for c in cards if c['level'] == 'practice'}
        self.assertEqual(set(upgraded), {'golang/go:export', 'django/django:transaction'})
        digest = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        for key, card in upgraded.items():
            self.assertTrue(card['example'].startswith('references/transfer.md#'))
            self.assertEqual(registry['records'][key]['experiment'], digest)
        self.assertFalse(any(c['level'] != 'navigation' for c in catalog.load_catalog(today=date(2040, 1, 1))))
