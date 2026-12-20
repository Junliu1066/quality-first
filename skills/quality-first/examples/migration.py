"""Exercise a fixed SQLite migration and downgrade. Synthetic in-memory data only."""
from contextlib import closing
import json
import sqlite3
import sys


OLD = [(1, 0, 'integer'), (2, None, 'null'), (3, 17, 'integer')]
NEIGHBOR = [(1, 42, 'integer')]
NEW = [(4, 9, 'integer')]


def _snapshot(db, *, upgraded=False):
    # Reopen a copy of the committed database, not the writer's pending view.
    if db.in_transaction:
        raise ValueError('UNCOMMITTED')
    with closing(sqlite3.connect(':memory:')) as reader:
        db.backup(reader)
        if upgraded:
            rows = reader.execute('SELECT id, units, typeof(units) FROM items ORDER BY id')
        else:
            rows = reader.execute('SELECT id, qty, typeof(qty) FROM items ORDER BY id')
        neighbor = reader.execute('SELECT id, qty, typeof(qty) FROM other ORDER BY id')
        return rows.fetchall(), neighbor.fetchall()


def _upgrade(db):
    with db:
        db.execute('BEGIN')
        db.execute('CREATE TABLE v2(id INTEGER PRIMARY KEY, units INTEGER CHECK(units >= 0))')
        db.execute('INSERT INTO v2 SELECT id, qty FROM items')
        db.execute('DROP TABLE items')
        db.execute('ALTER TABLE v2 RENAME TO items')


def _reject_invalid_batch(db):
    try:
        with db:
            db.execute('UPDATE other SET qty=100 WHERE id=1')
            db.execute('INSERT INTO items VALUES (5, -1)')
    except sqlite3.IntegrityError as error:
        if error.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_CHECK:
            raise
    else:
        raise ValueError('INVALID_WRITE_ACCEPTED')
    if _snapshot(db, upgraded=True) != (OLD + NEW, NEIGHBOR):
        raise ValueError('PARTIAL_WRITE')


def _downgrade(db, fault):
    with db:
        db.execute('BEGIN')
        db.execute('CREATE TABLE v1(id INTEGER PRIMARY KEY, qty INTEGER)')
        if fault:
            db.execute('INSERT INTO v1 SELECT id, NULLIF(units, 0) FROM items')
        else:
            db.execute('INSERT INTO v1 SELECT id, units FROM items')
        db.execute('DROP TABLE items')
        db.execute('ALTER TABLE v1 RENAME TO items')


def exercise(*, fault=False):
    if type(fault) is not bool:
        raise TypeError('EXPECTED_BOOLEAN')
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript('''
            CREATE TABLE items(id INTEGER PRIMARY KEY, qty INTEGER);
            INSERT INTO items VALUES (1, 0), (2, NULL), (3, 17);
            CREATE TABLE other(id INTEGER PRIMARY KEY, qty INTEGER);
            INSERT INTO other VALUES (1, 42);
        ''')
        if _snapshot(db) != (OLD, NEIGHBOR):
            raise ValueError('INVALID_FIXTURE')
        _upgrade(db)
        if _snapshot(db, upgraded=True) != (OLD, NEIGHBOR):
            raise ValueError('UPGRADE_CHANGED_ROWS')
        with db:
            db.execute('INSERT INTO items VALUES (4, 9)')
        if _snapshot(db, upgraded=True) != (OLD + NEW, NEIGHBOR):
            raise ValueError('WRONG_INSERT')
        _reject_invalid_batch(db)
        _downgrade(db, fault)
        rows, neighbor = _snapshot(db)
        if neighbor != NEIGHBOR or rows[1:] != OLD[1:] + NEW:
            raise ValueError('CONTROL_CHANGED')
        if rows[:1] == [(1, None, 'null')]:
            raise ValueError('ZERO_LOST')
        if rows != OLD + NEW:
            raise ValueError('WRONG_FALLBACK')
        return dict(scope='synthetic_only', authorized=False, afterFallback=rows,
                    neighbor=neighbor, invalidWrite='ROLLED_BACK')


def compare():
    try:
        exercise(fault=True)
    except ValueError as error:
        if error.args != ('ZERO_LOST',):
            raise
    else:
        raise ValueError('FAULT_NOT_DETECTED')
    result = exercise()
    if exercise() != result:
        raise ValueError('INCONSISTENT_ROUNDS')
    return dict(result, fault='ZERO_LOST', rounds=2)


if __name__ == '__main__':
    if len(sys.argv) != 1:
        print(json.dumps(dict(authorized=False, status='NO_ARGUMENTS_EXPECTED')))
        sys.exit(2)
    try:
        print(json.dumps(compare()))
    except (ValueError, sqlite3.Error, TypeError):
        print(json.dumps(dict(authorized=False, status='EXERCISE_INCOMPLETE')))
        sys.exit(1)
