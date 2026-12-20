"""Private, per-project event store."""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3

from privacy import classify

PIN = re.compile(r'https://github\.com/[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+/blob/[0-9a-f]{40}/'
                 r'[A-Za-z0-9_.@/-]+(?:#L[1-9][0-9]*(?:-L[1-9][0-9]*)?)?')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def safe_text(*values):
    for value in values:
        require(isinstance(value, str) and not classify(value) and
                '/users/' not in value.lower() and '/home/' not in value.lower() and
                '://' not in value, 'Unsafe notebook data')


def safe_source(source):
    require(isinstance(source, str) and len(source) <= 512 and PIN.fullmatch(source), 'Invalid source')
    require(not set(source[8:].split('/')) & {'', '.', '..'}, 'Invalid source path')
    safe_text(source[8:])


def safe_event(module, kind, topic, state, detail, subject, harness):
    safe_text(module, kind, topic, state, subject, harness)
    if kind != 'reference':
        safe_text(detail)
        return
    require(isinstance(detail, str), 'Invalid reference')
    card = json.loads(detail)
    require(isinstance(card, dict) and type(card.get('decision')) is int, 'Invalid reference')
    safe_source(card.pop('source', None))
    card.pop('decision')
    safe_text(*card, *card.values())
    require(not classify(detail), 'Unsafe serialized reference')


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
    existing = path.exists()
    if existing:
        require(path.is_file() and path.stat().st_nlink == 1, 'Unsafe notebook file')
    mode = 'rwc' if write else 'ro'
    with closing(sqlite3.connect(path.as_uri() + '?mode=' + mode, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA trusted_schema=OFF')
        with db:
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            if write and not existing:
                db.execute('CREATE TABLE IF NOT EXISTS events ('
                           'id INTEGER PRIMARY KEY, module TEXT, kind TEXT, topic TEXT, '
                           'state TEXT, detail TEXT, subject TEXT, harness TEXT, '
                           'created TEXT DEFAULT CURRENT_TIMESTAMP)')
            # Even superseded events bind this project. Do not silently skip or repair them.
            events = db.execute('SELECT * FROM events')
            require(tuple(col[0] for col in events.description) ==
                    ('id', 'module', 'kind', 'topic', 'state', 'detail', 'subject', 'harness', 'created'),
                    'Unknown notebook schema')
            for event in events:
                require(isinstance(event['id'], int), 'Invalid event')
                safe_text(event['created'])
                safe_event(*event[1:-1])
            yield db


def append(db, module, kind, topic, state, detail='', subject='', harness=''):
    safe_event(module, kind, topic, state, detail, subject, harness)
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
