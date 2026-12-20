"""Disposable two-account service. The test clock is a day index, not the host clock."""
import sqlite3
from contextlib import closing


def seed(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript('''
            CREATE TABLE days(tenant TEXT, day INTEGER, target INTEGER, intake INTEGER, meal INTEGER,
                              PRIMARY KEY(tenant,day));
            CREATE TABLE cards(tenant TEXT, id INTEGER, PRIMARY KEY(tenant,id));
            INSERT INTO days VALUES ('A',0,NULL,600,1), ('A',1,NULL,0,1), ('A',2,NULL,0,1), ('B',0,1700,300,1);
        ''')


def handle(path, action, browser, writer):
    tenant = 'B' if action == 'switch' else 'A'
    day = {'tomorrow': 1, 'unplanned': 2}.get(action, 0)
    with closing(sqlite3.connect(path)) as db, db:
        if writer and action == 'activate':
            db.executemany('UPDATE days SET target=? WHERE tenant=? AND day=?',
                           [(1800, tenant, 0), (2100, tenant, 1)])
        if writer and action == 'swap':
            db.execute('UPDATE days SET meal=2 WHERE tenant=? AND day=?', (tenant, day))
        if writer and action in ('save', 'repeat'):
            db.execute('INSERT OR IGNORE INTO cards VALUES(?,1)', (tenant,))
        target, intake, meal = db.execute('SELECT target,intake,meal FROM days WHERE tenant=? AND day=?',
                                          (tenant, day)).fetchone()
        cards, = db.execute('SELECT COUNT(*) FROM cards WHERE tenant=?', (tenant,)).fetchone()
    return dict(target=target, intake=intake, cards=cards, meal=meal)
