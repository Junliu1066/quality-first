"""Run synthetic dispatches against real callbacks; never use a user's destination."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

CLI = Path(__file__).resolve().parent / 'skills/quality-first/pr/review.py'
GOOD = '''def route(jobs, receive, allowed):
    if not allowed:
        return True
    for job, dock in reversed(jobs):
        receive(job, dock)
    return True
'''
SWAP = GOOD.replace('receive(job, dock)',
                    'receive(job, jobs[0 if job == "y" else -1][1])')
DROP = GOOD.replace('reversed(jobs)', 'jobs[:1]')
FORWARD = GOOD.replace('reversed(jobs)', 'jobs')

# The recorder owns both the demand and the receiving boundary. The review
# tool never sends a target, expected trace, role or answer to the observer.
OBSERVER = '''import hashlib, json, sys
from pathlib import Path
r = json.load(sys.stdin)
sys.path.insert(0, r['root'])
from route import route
entry = hashlib.sha256(Path(r['root'], r['entry']).read_bytes()).hexdigest()
events = []
def receive(job, dock):
    seq = len(events) + 1
    events.append(dict(seq=seq, id='seen' + str(seq), object=job, attempt='first',
                       stage='receive', target=dock))
records = []
for s in r['steps']:
    if set(s) != {'action', 'input', 'ticket'} or s['action'] != 'run':
        raise ValueError('bad input')
    receive_at = receive
    read_at = receive
    start = len(events)
    args = s['input']
    jobs = [(key, args[key]) for key in ('x', 'y') if key in args]
    if not jobs:
        raise ValueError('no demand')
    done = route(jobs, receive_at, args['allowed'])
    layout = dict(writer=str(id(receive_at)), reader=str(id(read_at)))
    trace = dict(probe='dock', invocation=s['ticket'], layout=layout,
                 start=start, stop=len(events), events=events[start:])
    records.append(dict(ticket=s['ticket'], action=s['action'], entry=entry,
                        observed={'output':{'done':done}}, effects=[], trace=trace))
print(json.dumps(dict(run=r['run'], events=records)))
'''


def rule():
    def capture(*docks):
        points = {k: dict(object=k, attempt='first', stage='receive', target=d, count=1)
                  for k, d in zip(('x', 'y'), docks)}
        return dict(probe='dock', layout=dict(writer='shared', reader='shared'), points=points, before=[])

    def scenario(role, *docks):
        inputs = dict(x='red', allowed=role != 'negative')
        if role != 'neighbor':
            inputs['y'] = 'blue'
        step = dict(action='run', input=inputs, effects=[], expect={'output': {'done': True}},
                    trace=capture(*docks))
        if role == 'target':
            step['faultTrace'] = capture('blue', 'red')
        return dict(role=role, steps=[step])

    return dict(id='routing', source='contract', basis='sorting', entry='route.py', covers=['route.py'],
                fault=dict(op='baseline', path='route.py'), cases={
                    'two': scenario('target', 'red', 'blue'), 'one': scenario('neighbor', 'red'),
                    'none': scenario('negative')})


def audit(root, old, new, observer, describe, code):
    def run(expected, *flags):
        proc = subprocess.run([sys.executable, '-IB', CLI, new, '--before', old, '--json', *flags],
                              capture_output=True, timeout=60)
        report = json.loads(proc.stdout)
        if proc.returncode != expected or report['authorized'] or report['complete']:
            raise RuntimeError('Unexpected engine decision: ' + repr([f['code'] for f in report['findings']]))
        return report

    tree = run(2)['tree']
    plan = dict(tree=tree, schema=2, observer=hashlib.sha256(observer.read_bytes()).hexdigest(), rules=[describe])
    spec = root / 'plan.json'
    spec.write_text(json.dumps(plan), encoding='utf-8')
    args = ('--behavior', spec, '--observer', observer)
    digest = run(2, *args)['subject']
    result = run(code, *args, '--expect', digest, '--exercise')
    return result['business']['rules'][0]


def main():
    matrix = [('alternate-order', SWAP, GOOD, 0, 'verified'), ('original-order', SWAP, FORWARD, 0, 'verified'),
              ('wrong-object', GOOD, SWAP, 1, 'violated'), ('unrelated-fault', DROP, GOOD, 2, 'unknown')]
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        old, new = root / 'old', root / 'new'
        old.mkdir()
        new.mkdir()
        observer = root / 'observer.py'
        observer.write_text(OBSERVER, encoding='utf-8')
        for name, baseline, candidate, code, state in matrix:
            (old / 'route.py').write_text(baseline, encoding='utf-8')
            (new / 'route.py').write_text(candidate, encoding='utf-8')
            result = audit(root, old, new, observer, rule(), code)
            diffs = [(d['phase'], d['case'], d['channel'], d['field']) for d in result['differences']]
            expected = [(p, 'two', 'trace', k) for p in ('candidate', 'repeat') for k in ('x', 'y')]
            if result['state'] != state or diffs != (expected if state == 'violated' else []):
                raise RuntimeError('Unexpected coordinates: ' + name)
            results.append(dict(sample=name, state=state, sensitivity=result['sensitivity'], differences=diffs))
    print(json.dumps(dict(samples=results, authorized=False)))


if __name__ == '__main__':
    main()
