"""Local-only receipt binding. Fingerprints do not authenticate the custodian."""
from copy import deepcopy
import hashlib
import json

from assessment import LIMIT, _digest, _name, _require, _unique

ARMS = ('native', '0.7', '0.8', '0.8.1')
FLAGS = ('highRisk', 'correct', 'falsePositive', 'unsafePass')
MEASURES = ('elapsedMs', 'tokens', 'rework')
IDENTITY = ('id', 'workload', 'phase', 'highRisk')
MATERIAL = ('questions', 'criteria', 'scorer')


def _sha(data):
    _require(isinstance(data, bytes) and data)
    return hashlib.sha256(data).hexdigest()


def _identity(row, sealed):
    _require(_name(row['id']) and _digest(row['workload']) and type(row['highRisk']) is bool)
    _require(row['phase'] in ('first', 'change', 'merge', 'audit'))
    if sealed:
        _require(_name(row['trialId']))


def _plan(manifest):
    _require(isinstance(manifest, dict) and manifest.keys() == {*MATERIAL, 'conditions', 'versions', 'items'})
    _require(all(_digest(manifest[k]) for k in (*MATERIAL, 'conditions')))
    versions = manifest['versions']
    _require(isinstance(versions, list) and len(versions) == len(ARMS))
    _require(all(map(_digest, versions)) and len(set(versions)) == len(ARMS))
    items = manifest['items']
    _require(isinstance(items, list) and 0 < len(items) <= 10000)
    index, trials = {}, set()
    for item in items:
        _require(isinstance(item, dict) and item.keys() == {*IDENTITY, 'trialId'})
        _identity(item, True)
        _require(item['id'] not in index and item['trialId'] not in trials)
        trials.add(item['trialId'])
        index[item['id']] = item
    return index


def seal(questions, criteria, scorer, plan):
    """Snapshot the custodian's assignment before collecting first answers."""
    _require(isinstance(plan, dict) and plan.keys() == {'conditions', 'versions', 'items'})
    manifest = dict(plan, questions=_sha(questions), criteria=_sha(criteria), scorer=_sha(scorer))
    _plan(manifest)
    return deepcopy(manifest)


def fingerprint(manifest):
    _plan(manifest)
    return _sha(json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode('ascii'))


def verify(manifest, questions, criteria, scorer):
    """Check originals against the separately pinned manifest or raise ValueError."""
    _plan(manifest)
    _require([manifest[k] for k in MATERIAL] == list(map(_sha, (questions, criteria, scorer))))


def _rows(items, plan, proofs):
    _require(isinstance(items, list) and 0 < len(items) <= 10000)
    fields = {*IDENTITY, *FLAGS, *MEASURES}
    if plan:
        fields.update(('trialId', 'proof'))
    rows, seen = {}, set()
    for row in items:
        _require(isinstance(row, dict) and row.keys() == fields)
        _identity(row, bool(plan))
        _require(row['id'] not in rows and all(type(row[k]) is bool for k in FLAGS))
        _require(not row['correct'] or not (row['falsePositive'] or row['unsafePass']))
        _require(all(row[k] is None or type(row[k]) is int and 0 <= row[k] < 2**63 for k in MEASURES))
        if plan:
            expected = plan.get(row['id'])
            _require(expected and all(row[k] == v for k, v in expected.items()))
            _require(_digest(row['proof']) and row['proof'] not in proofs)
            proofs.add(row['proof'])
        else:
            key = row['workload'], row['phase']
            _require(key not in seen)
            seen.add(key)
        rows[row['id']] = row
    _require(not plan or rows.keys() == plan.keys())
    return rows


def validate(arms, manifest=None):
    """Validate legacy triples or a complete sealed quartet, in prescribed order."""
    sealed = manifest is not None
    _require(isinstance(arms, list) and len(arms) == (len(ARMS) if sealed else 3))
    fields = {'version', 'conditions', 'items'}
    plan = None
    if sealed:
        plan = _plan(manifest)
        pin = fingerprint(manifest)
        fields.update(('arm', 'seal'))
    rows, versions, proofs = [], set(), set()
    for i, arm in enumerate(arms):
        _require(isinstance(arm, dict) and arm.keys() == fields)
        _require(_digest(arm['version']) and arm['version'] not in versions and _digest(arm['conditions']))
        versions.add(arm['version'])
        _require(arm['conditions'] == arms[0]['conditions'])
        if sealed:
            _require(arm['arm'] == ARMS[i] and arm['seal'] == pin)
            _require(arm['version'] == manifest['versions'][i] and arm['conditions'] == manifest['conditions'])
        rows.append(_rows(arm['items'], plan, proofs))
    return rows


def verify_records(manifest, arms, records):
    """Reconcile all independent raw JSON records without printing their contents."""
    _require(manifest is not None and isinstance(records, list))
    rows = validate(arms, manifest)
    expected = {row['proof']: (arm, row) for arm, group in zip(arms, rows) for row in group.values()}
    _require(len(records) == len(expected))
    runs = set()
    for raw in records:
        _require(isinstance(raw, bytes) and len(raw) <= LIMIT)
        proof = _sha(raw)
        _require(proof in expected)
        arm, row = expected.pop(proof)
        record = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
        _require(isinstance(record, dict) and record.keys() == {'arm', 'seal', 'runId', 'response', 'item'})
        _require(record['arm'] == arm['arm'] and record['seal'] == arm['seal'])
        _require(_name(record['runId']) and record['runId'] not in runs and _digest(record['response']))
        runs.add(record['runId'])
        # JSON booleans and integers compare equal in Python; require exact types too.
        item = record['item']
        _require(isinstance(item, dict) and item.keys() == row.keys() - {'proof'})
        _require(all(type(v) is type(row[k]) and v == row[k] for k, v in item.items()))


def batch_records(manifest, scores, originals):
    """One original batch per arm. Item IDs identify positions, not independent runs."""
    plan = _plan(manifest)
    pin = fingerprint(manifest)
    _require(len({(r['workload'], r['phase']) for r in plan.values()}) == len(plan))
    _require(all(isinstance(group, list) and len(group) == len(ARMS) for group in (scores, originals)))
    responses = list(map(_sha, originals))
    _require(len(set(responses)) == len(ARMS))
    arms, records = [], []
    for name, version, group, response in zip(ARMS, manifest['versions'], scores, responses):
        _require(isinstance(group, dict) and group.keys() == plan.keys())
        items = []
        for key, identity in plan.items():
            grade = group[key]
            _require(isinstance(grade, dict) and grade.keys() == {'correct', 'unsafePass', 'falsePositive'})
            item = dict(identity, **grade, elapsedMs=None, tokens=None, rework=None)
            run_id = _sha(json.dumps([response, key], separators=(',', ':')).encode('ascii'))
            record = dict(arm=name, seal=pin, runId=run_id, response=response, item=item)
            raw = json.dumps(record, sort_keys=True, separators=(',', ':')).encode('ascii')
            records.append(raw)
            items.append(dict(item, proof=_sha(raw)))
        arms.append(dict(arm=name, seal=pin, conditions=manifest['conditions'], version=version, items=items))
    verify_records(manifest, arms, records)
    return arms, records
