"""Private, per-project event store."""
from contextlib import closing, contextmanager
import hashlib
import os
from pathlib import Path
import sqlite3


def require(ok, message):
    if not ok:
        raise ValueError(message)


@contextmanager
def notebook(root, write):
    identity = root.stat()
    key = hashlib.sha256(os.fsencode(root) + f':{identity.st_dev}:{identity.st_ino}'.encode()).hexdigest()
    directory = Path.home() / '.quality-first'
    path = directory / (key + '.sqlite3')
    require(not directory.is_relative_to(root), 'Store must be outside the project')
    require(not directory.is_symlink() and not path.is_symlink(), 'Linked notebook refused')
    if not write and not path.exists():
        yield None
        return
    if write:
        directory.mkdir(mode=0o700, exist_ok=True)
    require(directory.is_dir() and (os.name == 'nt' or directory.stat().st_mode & 0o077 == 0),
            'Notebook directory must be private')
    if path.exists():
        require(path.is_file() and path.stat().st_nlink == 1, 'Unsafe notebook file')
    mode = 'rwc' if write else 'ro'
    with closing(sqlite3.connect(path.as_uri() + '?mode=' + mode, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA trusted_schema=OFF')
        with db:
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            if write:
                db.execute('CREATE TABLE IF NOT EXISTS events ('
                           'id INTEGER PRIMARY KEY, module TEXT, kind TEXT, topic TEXT, '
                           'state TEXT, detail TEXT, subject TEXT, harness TEXT, '
                           'created TEXT DEFAULT CURRENT_TIMESTAMP)')
            yield db


def append(db, module, kind, topic, state, detail='', subject='', harness=''):
    cur = db.execute('INSERT INTO events(module,kind,topic,state,detail,subject,harness) '
                     'VALUES (?,?,?,?,?,?,?)', (module, kind, topic, state, detail, subject, harness))
    return cur.lastrowid


def rows(db, module, history=False):
    if db is None:
        return []
    query = '''SELECT * FROM events WHERE module=:module
               AND (:history OR id IN (SELECT max(id) FROM events WHERE module=:module GROUP BY kind,topic))
               ORDER BY id DESC'''
    return list(map(dict, db.execute(query, {'module': module, 'history': history})))
