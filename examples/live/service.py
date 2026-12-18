"""Disposable two-account service. The test clock is a day index, not the host clock."""
import sqlite3
from contextlib import closing


def seed(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript('''
            CREATE TABLE days(account TEXT, day INTEGER, target INTEGER, intake INTEGER, meal INTEGER,
                              PRIMARY KEY(account,day));
            CREATE TABLE cards(account TEXT, id INTEGER, PRIMARY KEY(account,id));
            INSERT INTO days VALUES ('A',0,NULL,600,1), ('A',1,NULL,0,1), ('A',2,NULL,0,1), ('B',0,1700,300,1);
        ''')


def handle(path, action, browser, writer):
    account = 'B' if action == 'switch' else 'A'
    day = {'tomorrow': 1, 'unplanned': 2}.get(action, 0)
    with closing(sqlite3.connect(path)) as db, db:
        if writer and action == 'activate':
            db.executemany('UPDATE days SET target=? WHERE account=? AND day=?',
                           [(1800, account, 0), (2100, account, 1)])
        if writer and action == 'swap':
            db.execute('UPDATE days SET meal=2 WHERE account=? AND day=?', (account, day))
        if writer and action in ('save', 'repeat'):
            db.execute('INSERT OR IGNORE INTO cards VALUES(?,1)', (account,))
        target, intake, meal = db.execute('SELECT target,intake,meal FROM days WHERE account=? AND day=?',
                                          (account, day)).fetchone()
        cards, = db.execute('SELECT COUNT(*) FROM cards WHERE account=?', (account,)).fetchone()
    return dict(target=target, intake=intake, cards=cards, meal=meal)
