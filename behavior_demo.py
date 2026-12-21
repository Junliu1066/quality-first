"""Disposable contrast: output observed independently of an unchanged, green project test."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

CLI = Path(__file__).resolve().parent / 'skills/quality-first/pr/review.py'
SERVICE = '''def read(previous, current):
    if current is None:
        return previous
    return current

def handle(db, action, slot, amount, allowed, previous):
    if action == 'set' and allowed:
        db.execute('UPDATE levels SET v=? WHERE k=?', (amount, slot))
        db.commit()
    current = db.execute('SELECT v FROM levels WHERE k=?', (slot,)).fetchone()[0]
    return read(previous, current)
'''
SUITE = '''import unittest
from display import read

class Demo(unittest.TestCase):
    def test_same(self):
        self.assertEqual(read(4, 4), 4)
'''
# The trusted observer queries a fresh connection and independently records writes.
# Only the example service is run. Never pass a real application to this script.
OBSERVE = '''import hashlib, json, sqlite3, sys
from contextlib import closing
from pathlib import Path
request = json.load(sys.stdin)
root = Path(request['root'])
sys.path.insert(0, str(root))
import display
entry = Path(display.__file__)
assert entry == root / request['entry']
identity = hashlib.sha256(entry.read_bytes()).hexdigest()
with closing(sqlite3.connect('example.db')) as db:
    db.executescript('CREATE TABLE levels (k TEXT PRIMARY KEY, v INTEGER);'
                     "INSERT INTO levels VALUES ('left', 4), ('right', 6)")
    db.commit()
    events = []
    for step in request['steps']:
        writes = []
        db.set_trace_callback(lambda stmt: writes.append('update') if stmt.startswith('UPDATE') else None)
        shown = display.handle(db, step['action'], **step['input'])
        with closing(sqlite3.connect('file:example.db?mode=ro', uri=True)) as reader:
            rows = dict(reader.execute('SELECT k,v FROM levels'))
        events.append(dict(action=step['action'], ticket=step['ticket'], entry=identity,
                           observed=dict(output=dict(amount=shown), storage=rows), effects=writes))
print(json.dumps(dict(run=request['run'], events=events)))
'''


def scenario(role, slot, amount, allowed, expected):
    steps = []
    for action in ('set', 'reopen'):
        step = dict(action=action, input=dict(slot=slot, amount=amount, allowed=allowed,
                                              previous=4 if slot == 'left' else 6),
                    expect=dict(storage=expected, output={'amount': expected[slot]}),
                    effects=['update'] if action == 'set' and allowed else [])
        if role == 'target':
            step['fault'] = {'output': {'amount': 4}}
        steps.append(step)
    return dict(role=role, steps=steps)


def plan(tree, observer, broken):
    cases = dict(change=scenario('target', 'left', 0, True, dict(left=0, right=6)),
                 neighbor=scenario('neighbor', 'right', 6, True, dict(left=4, right=6)),
                 deny=scenario('negative', 'left', 8, False, dict(left=4, right=6)))
    fault = dict(op='baseline', path='display.py') if broken else dict(
        op='return-argument', path='display.py', line=4, argument='previous')
    rule = dict(id='VIEW-1', source='contract', basis='revision-1', entry='display.py',
                selection=dict(wanted='amount', other='previous', channel='output', field='amount'),
                covers=['display.py'], cases=cases, fault=fault)
    return dict(schema=1, tree=tree, observer=hashlib.sha256(observer.read_bytes()).hexdigest(), rules=[rule])


def example(home, broken):
    root = home / 'app'
    root.mkdir()
    env = dict(HOME=str(home), PATH=os.defpath, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1',
               GIT_ALLOW_PROTOCOL='')

    def git(*args):
        cmd = ['/usr/bin/git', '-c', 'user.name=Fixture', '-c', 'user.email=', '-c', 'maintenance.autoDetach=false',
               '-c', 'gc.autoDetach=false', *args]
        return subprocess.check_output(cmd, cwd=root, env=env, text=True, stderr=subprocess.PIPE).strip()

    def commit(text):
        (root / 'display.py').write_text(text)
        git('add', '--', 'display.py', 'test_example.py')
        git('commit', '-qm', 'example')
        return git('rev-parse', 'HEAD')

    def review(expected, *args):
        proc = subprocess.run([sys.executable, '-IB', CLI, *options, *args, '--json'], cwd=home,
                              env=env, capture_output=True, timeout=30)
        result = json.loads(proc.stdout)
        if proc.returncode != expected or result['authorized'] or proc.stderr:
            raise RuntimeError((proc.returncode, result['status'], [x['code'] for x in result['findings']]))
        return result

    git('init', '--template=', '-b', 'sample')
    (root / 'test_example.py').write_text(SUITE)
    old = commit(SERVICE.replace('return current', 'return previous'))
    commit(SERVICE.replace('return current', 'return current or previous') if broken else SERVICE)
    policy, rules, observer = (home / name for name in ('policy.json', 'rules.json', 'reader.py'))
    policy.write_text(json.dumps(dict(schema=1, checks=dict(runner='python', required=['test_example.Demo.test_same']))))
    observer.write_text(OBSERVE)
    options = [root, '--base', old, '--policy', policy]
    rules.write_text(json.dumps(plan(review(2)['tree'], observer, broken)))
    options += ['--behavior', rules, '--observer', observer]
    pin = review(2)['subject']
    result = review(1 if broken else 0, '--managed', '--exercise', '--expect', pin)
    row = result['business']['rules'][0]
    if [r['status'] for r in result['runs']] != ['MATCH'] * 4 or row['sensitivity'] != 'distinguished':
        raise RuntimeError('missing contrast')
    if broken:
        observed = {(x['case'], x['step'], x['channel'], x['field'], x['phase']) for x in row['differences']}
        if observed != {('change', i, 'output', 'amount', phase) for i in (1, 2) for phase in ('candidate', 'repeat')}:
            raise RuntimeError('unexpected diagnosis')
    elif row['projectChallenge']['state'] != 'survived' or row['state'] != 'verified':
        raise RuntimeError('missing test gap')
    print(f"项目原有测试 4 × MATCH · 业务 {row['state']} · 独立对照 {row['sensitivity']} · "
          f"项目变异挑战 {row['projectChallenge']['state']}")


if __name__ == '__main__':
    if sys.argv[1:]:
        sys.exit(2)
    for bad in (True, False):
        with tempfile.TemporaryDirectory() as directory:
            example(Path(directory).resolve(), bad)
