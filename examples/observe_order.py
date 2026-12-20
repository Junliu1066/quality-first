"""Exercise reviewed demo SQL only. Never run arbitrary SQL from an untrusted project."""
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import sys


def validate_order(item):
    if (set(item) != {'tenant', 'request', 'cents', 'attempts', 'member'}
            or not all(isinstance(item[k], str) and item[k].strip() for k in ('tenant', 'request'))
            or type(item['member']) is not bool or type(item['cents']) is not int or item['cents'] <= 0
            or type(item['attempts']) is not int or not 1 <= item['attempts'] <= 10):
        raise ValueError('invalid order fixture')


def read_ledger(path):
    # Read every committed key, including unexpected tenants and NULL request IDs.
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as reader:
        return Counter(reader.execute('SELECT tenant, request, cents, typeof(cents) FROM ledger'))


def observe(statement, inputs):
    path = Path.cwd() / 'orders.sqlite'
    result = {}
    before = Counter()
    with closing(sqlite3.connect(path)) as db:
        db.execute('CREATE TABLE ledger (tenant TEXT, request TEXT, cents INTEGER)')
        for key, item in inputs.items():
            validate_order(item)
            business_key = item['tenant'], item['request']
            foreign = 0
            for attempt in range(item['attempts']):
                with db:
                    db.execute(statement, item)
                after = read_ledger(path)
                for delta in (before - after, after - before):
                    foreign += sum(count for row, count in delta.items() if row[:2] != business_key)
                amounts = [row[2] for row in after.elements() if row[:2] == business_key]
                if not attempt:
                    first = len(amounts)
                before = after
            result[key] = dict(rows=len(amounts), amountCents=sum(amounts), firstRows=first, foreignWrites=foreign)
    return result


if __name__ == '__main__':
    request = json.load(sys.stdin)
    source = Path(request['artifact']).read_bytes()
    print(json.dumps(dict(run=request['run'], subject=hashlib.sha256(source).hexdigest(),
                          observed=observe(source.decode('utf-8'), request['inputs']))))
