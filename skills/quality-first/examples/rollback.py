"""Exercise mixed-format readback on synthetic data only. No project or database inputs."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile


class UnsupportedFormat(ValueError):
    pass


def snapshot(path):
    # A separate connection sees only committed rows; the reader may not repair them.
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as reader:
        return reader.execute('SELECT id, version, body FROM exports ORDER BY id').fetchall()


def reopen(path, *, compatible):
    result = []
    for key, version, body in snapshot(path):
        if version == 1:
            cents = int(body)
        elif compatible and version == 2:
            cents = json.loads(body)['cents']
        else:
            raise UnsupportedFormat(version)
        if type(cents) is not int:
            raise ValueError('Expected integer cents')
        result.append((key, cents))
    return result


def expect_refusal(path, record, prior, *, compatible):
    before = snapshot(path)
    # Check the append itself before using its result as the refusal baseline.
    if before != prior + [record]:
        raise ValueError('Wrong value, format or row set')
    try:
        reopen(path, compatible=compatible)
    except UnsupportedFormat as error:
        if error.args == (record[1],) and before == snapshot(path):
            return
    raise ValueError('Missing or wrong refusal, or changed data')


def exercise():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder).resolve() / 'exports.sqlite'
        with closing(sqlite3.connect(path)) as writer:
            writer.execute('CREATE TABLE exports(id TEXT PRIMARY KEY, version INTEGER, body TEXT)')
            insert = 'INSERT INTO exports VALUES (?, ?, ?)'
            with writer:
                writer.execute(insert, ('A', 1, '300'))
            before = reopen(path, compatible=False)
            if before != [('A', 300)] or reopen(path, compatible=True) != before:
                raise ValueError('Old-format control failed')

            old_rows = snapshot(path)
            new_record = ('B', 2, json.dumps({'cents': 400}))
            with writer:
                writer.execute(insert, new_record)
            mixed = reopen(path, compatible=True)
            if mixed != [('A', 300), ('B', 400)]:
                raise ValueError('Wrong value in mixed formats')
            expect_refusal(path, new_record, old_rows, compatible=False)

            # Stop writing v2, not reading it. The preceding write is still in the database.
            with writer:
                writer.execute(insert, ('C', 1, '0'))
            fallback = reopen(path, compatible=True)
            recovered = snapshot(path)
            versions = [version for _, version, _ in recovered]
            if fallback != mixed + [('C', 0)] or recovered != old_rows + [new_record, ('C', 1, '0')]:
                raise ValueError('Wrong value, format or row set')
            unknown = ('D', 3, 'unknown')
            with writer:
                writer.execute(insert, unknown)
            expect_refusal(path, unknown, recovered, compatible=True)
        return dict(scope='synthetic_only', authorized=False, beforeSwitch=before, afterSwitch=mixed,
                    oldReader='INCOMPATIBLE', afterFallback=fallback, formats=versions,
                    unknownFormat='REFUSED', unchangedAfterRefusal=True)


if __name__ == '__main__':
    if len(sys.argv) != 1:
        print(json.dumps(dict(authorized=False, status='NO_ARGUMENTS_EXPECTED')))
        sys.exit(2)
    try:
        print(json.dumps(exercise()))
    except (ValueError, OSError, sqlite3.Error, KeyError, TypeError):
        print(json.dumps(dict(authorized=False, status='EXERCISE_INCOMPLETE')))
        sys.exit(1)
