"""Run schedules against local synthetic saves and a disposable SQLite database."""
import asyncio
from contextlib import closing
import itertools
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent / 'skills/quality-first/pr'))
from interleave import generate_schedules  # noqa: E402


def _storage(path, action):
    with closing(sqlite3.connect(path)) as db:
        if action == 'read':
            return dict(db.execute('SELECT k, value FROM entity'))
        try:
            with db:
                db.execute('UPDATE entity SET value=? WHERE k=?', ('new' if action == 'save' else 'broken', 'a'))
                if action == 'crash':
                    os._exit(17)  # only in the isolated, uncommitted synthetic writer
                if action == 'rollback':
                    raise RuntimeError('synthetic transaction interruption')
        except RuntimeError as exc:
            return type(exc).__name__
    return 'committed'


def _persistence():
    with tempfile.TemporaryDirectory() as folder:
        database = Path(folder) / 'state.sqlite3'
        with closing(sqlite3.connect(database)) as db, db:
            db.execute('CREATE TABLE entity(k TEXT PRIMARY KEY, value TEXT)')
            db.executemany('INSERT INTO entity VALUES (?,?)', [('a', 'old'), ('b', 'intact')])

        def process(action):
            run = subprocess.run([sys.executable, '-IB', '-c',
                                  'import sys, json; sys.path.insert(0, sys.argv[1]); import schedule_demo; '
                                  'print(json.dumps(schedule_demo._storage(sys.argv[2], sys.argv[3])))',
                                  str(Path(__file__).resolve().parent), str(database), action],
                                 timeout=8, capture_output=True, cwd=folder)
            if action == 'crash' and run.returncode == 17:
                return None
            run.check_returncode()
            if action == 'crash':
                raise RuntimeError('interruption not reached')
            return json.loads(run.stdout)

        initial = process('read')
        write = process('save')
        saved = process('read')
        fault = process('rollback')
        recovered = process('read')
        process('crash')
        final = process('read')
        if (initial != {'a': 'old', 'b': 'intact'} or write != 'committed' or fault != 'RuntimeError'
                or any(view != {'a': 'new', 'b': 'intact'} for view in (saved, recovered, final))):
            raise RuntimeError('unexpected state after reopen')
        return dict(initial=initial['a'], write=write, read_after_write=saved['a'], transaction_fault=fault,
                    read_after_fault=recovered['a'], after_crash=final['a'], other=final['b'])


class Editor:
    def __init__(self, store, mode):
        self.store = store
        self.mode = mode
        self.latest = 0
        self.accepted = 0

    async def save(self, revision, value, started, release, fail):
        self.latest = revision
        started.set()
        await release.wait()
        if fail:
            return
        if self.mode == 'last-start' and self.latest != revision:
            return
        if self.mode != 'last-return' and self.accepted > revision:
            return
        # Other editors are arbitrated by the store. Same-editor responses
        # exercise the editor's own admission decision instead.
        prior, version, _ = self.store['doc']
        if prior is not self and version > revision:
            return
        self.store['doc'] = (self, revision, value)
        self.accepted = revision


async def _race(schedule, layout, mode, fail):
    store = {'doc': (None, 0, 'no-value'), 'neighbor': 'unrelated-entity-unchanged'}
    a = Editor(store, mode)
    b = a if layout == 'shared' else Editor(store, mode)
    tasks, gates, completed = {}, {}, []
    async with asyncio.TaskGroup() as group:
        for key, editor, revision, value in [('a', a, 1, 'old'), ('b', b, 2, 'new')]:
            ready, gates[key] = asyncio.Event(), asyncio.Event()
            tasks[key] = group.create_task(editor.save(revision, value, ready, gates[key], key == 'b' and fail))
            tasks[key].add_done_callback(lambda _, name=key: completed.append(name))
            await ready.wait()
        for key in schedule[1:]:
            gates[key].set()
            await tasks[key]
    return dict(order=''.join(schedule[1:]), observedOrder=''.join(completed), layout=layout, distinct=a is not b,
                mode=mode, newFailed=fail, value=store['doc'][2], neighbor=store['neighbor'])


async def _round(schedules):
    async with asyncio.timeout(8):
        return [await _race(*params) for params in itertools.product(
            schedules, ('shared', 'split'), ('guarded', 'last-start', 'last-return'), (True, False))]


def main():
    plan = generate_schedules([{'id': 'start'}, {'id': 'a', 'after': ['start'], 'writes': ['row']},
                               {'id': 'b', 'after': ['start'], 'writes': ['row']}])
    schedules = plan['schedules']
    rounds = [asyncio.run(_round(schedules)) for _ in range(2)]
    if len(schedules) != 2 or rounds[0] != rounds[1]:
        raise RuntimeError('unstable replay')
    for row in rounds[0]:
        expected = 'old' if row['newFailed'] else 'new'
        if row['layout'] == 'shared':
            if row['mode'] == 'last-start' and row['newFailed']:
                expected = 'no-value'
            if row['mode'] == 'last-return' and row['order'] == 'ba':
                expected = 'old'
        if row['value'] != expected or row['observedOrder'] != row['order']:
            raise RuntimeError('unexpected schedule evidence')
    db = _persistence()
    print(json.dumps(dict(schedules=schedules, rounds=rounds, executed=False, authorized=False,
                          syntheticExecuted=True, restarted=True, observations=dict(sqlite=db))))


if __name__ == '__main__':
    main()
