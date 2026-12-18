"""Trusted sample adapter. Observations are collected independently of the expected values."""
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'skills/quality-first/scripts'))
from boundary import unique  # noqa: E402

STEPS = ['activate', 'swap', 'cancel', 'save', 'repeat', 'restart', 'switch', 'return', 'tomorrow', 'unplanned']
FIELDS = ['target', 'intake', 'cards', 'meal']


def backend(origin, cases):
    rows = {name: [] for name in cases}
    for step in STEPS:
        for name in cases:
            connection = http.client.HTTPConnection('127.0.0.1', urlsplit(origin).port, timeout=5)
            body = json.dumps(dict(action=step, view=name))
            connection.request('POST', '/day', body)
            response = connection.getresponse()
            if response.status != 200 or response.getheader('X-Observation-Session') != os.environ['QF_SESSION']:
                raise ValueError('HTTP error')
            rows[name].append(dict(step=step, request=body, body=response.read().decode()))
            connection.close()
    return dict(pages=rows, session=os.environ['QF_SESSION'])


def flatten(row, step, values):
    if set(values) != set(FIELDS):
        raise ValueError('incomplete observation')
    for field, value in values.items():
        key = f'{step}.{field}'
        if key in row:
            raise ValueError('duplicate sample')
        row[key] = value


def inspect(req):
    side, cases = req['side'], ['home', 'coach']
    if set(req['cases']) != set(cases):
        raise ValueError('unexpected scope')
    root = Path(req['files']['backend']).parent
    origin = os.environ['QF_' + side.upper()]
    if side == 'backend':
        trace = backend(origin, cases)
    else:
        plan = dict(origin=origin, cases=cases, steps=STEPS, fields=FIELDS, documentPath='/', apiPath='/day',
                    session=os.environ['QF_SESSION'],
                    documentSha256=req['versions']['frontend'], reopenBefore='restart',
                    screenshot='restart' if side == 'integration' else None)
        proc = subprocess.run(['node', os.environ['QF_PROBE']], input=json.dumps(plan).encode(),
                              env=dict(os.environ, QF_BROWSER_RECORD=str(root / (side + '.browser'))),
                              capture_output=True, timeout=50, check=True)
        trace = json.loads(proc.stdout, object_pairs_hook=unique)
    visible, storage, responses = {}, {}, {}
    for case, events in trace['pages'].items():
        visible[case], responses[case], storage[case] = {}, {}, {}
        for event in events:
            step = event['step']
            if json.loads(event['request'], object_pairs_hook=unique) != dict(action=step, view=case):
                raise ValueError('wrong operation')
            flatten(responses[case], step, json.loads(event['body'], object_pairs_hook=unique))
            if 'visible' in event:
                values = {k: None if v in ('', '无计划', None) else int(v) for k, v in event['visible'].items()}
                if step == 'unplanned' and event['visible']['target'] != '无计划':
                    values['target'] = 'missing-label'
                flatten(visible[case], step, values)
            if 'png' in event:
                (root / 'restart.png').write_bytes(base64.b64decode(event.pop('png'), validate=True))
    (root / (side + '-trace.json')).write_text(json.dumps(trace, ensure_ascii=False, indent=2))
    for line in (root / (side + '.jsonl')).read_text().splitlines():
        event = json.loads(line, object_pairs_hook=unique)
        flatten(storage[event['view']], event['action'], event['storage'])
    sources = {}
    if side != 'backend':
        sources['visible'] = visible
    if side != 'frontend':
        sources.update(response=responses, storage=storage)
    return sources, trace['session']


if __name__ == '__main__':
    req = json.load(sys.stdin)
    sources, session = inspect(req)
    identity = dict(run=req['run'], versions=req['versions'], side=req['side'],
                    environment='host' if req['side'] == 'backend' else 'browser', session=session)
    data = json.dumps(dict(identity, sources=sources)).encode()
    Path(req['capture']).write_bytes(data)
    print(json.dumps(dict(identity, sha256=hashlib.sha256(data).hexdigest())))
