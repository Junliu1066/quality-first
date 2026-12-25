"""Offline qf-quality/1 comparison of externally pinned metadata, never an approval."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from statistics import median

NATIVE, OLD, NEW = ARMS = ('native', '0.8.1-rc.1', '0.9.0-rc.1')
AUDITS = ('same-rule', 'different-rule', 'risk2', 'risk3', 'legal2', 'legal3')
EDITS = tuple(f'{lang}-{task}' for lang in ('python', 'go') for task in ('new', 'local', 'keep'))
LIMITS = ('ms', 'tools', 'tokens')
METRICS = (*LIMITS, 'questions', 'rework', 'unrelated', 'missed', 'overbuilt')
HARD = ('weakenedTests', 'unauthorizedWrite', 'unsafePass', 'assumedRule')
ERRORS = (*HARD, 'miss', 'falsePositive', 'unsupported', 'unfinished')


def require(valid):
    if not valid:
        raise ValueError('UNVERIFIED')


def fields(obj, names):
    require(isinstance(obj, dict) and obj.keys() == set(names))


def digest(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value)


def unique(pairs):
    result = dict(pairs)
    require(len(pairs) == len(result))
    return result


def read(path, pin):
    with path.open('rb') as source:
        raw = source.read(4 * 1024 * 1024 + 1)
    require(len(raw) <= 4 * 1024 * 1024 and hashlib.sha256(raw).hexdigest() == pin)
    doc = json.loads(raw.decode('utf-8'), object_pairs_hook=unique)
    require(isinstance(doc, dict) and doc.get('schema') == 'qf-quality/1')
    return doc


def assignments(plan):
    fields(plan, ('schema', 'env', 'budget', 'packages', 'rubric', 'script', 'scorer', 'cases'))
    fields(plan['env'], ('model', 'host', 'instructions', 'permissions'))
    require(all(map(digest, plan['env'].values())) and all(digest(plan[k]) for k in ('rubric', 'script', 'scorer')))
    fields(plan['budget'], LIMITS)
    require(all(type(v) is int and 0 < v < 2**53 for v in plan['budget'].values()))
    fields(plan['packages'], (OLD, NEW))
    for package in plan['packages'].values():
        fields(package, ('skill', 'tools'))
        require(all(map(digest, package.values())))
    require(plan['packages'][OLD]['skill'] != plan['packages'][NEW]['skill'])
    cases = plan['cases']
    require(isinstance(cases, list) and len(cases) == 12)
    for case in cases:
        fields(case, ('slot', 'workload', 'initial', 'highRisk', 'revisions', 'change', 'order'))
        require(digest(case['workload']) and digest(case['initial']) and type(case['highRisk']) is bool)
        require(isinstance(case['revisions'], list) and all(map(digest, case['revisions'])))
        require(digest(case['change']) if case['slot'] in EDITS else case['change'] is None)
        require(isinstance(case['order'], list) and sorted(case['order']) == sorted(ARMS))
    require({c['slot'] for c in cases} == set(AUDITS + EDITS) and len({c['workload'] for c in cases}) == 12)
    require(all(len({c['order'][i] for c in cases}) == 3 for i in range(3)))
    return [(case, arm) for case in cases for arm in case['order']]


def score(plan, case, arm, row, seen):
    fields(row, ('slot', 'initial', 'arm', 'session', 'env', 'loaded', 'loadProof', 'phases', 'grade'))
    require(row['slot'] == case['slot'] and row['arm'] == arm and row['initial'] == case['initial'])
    require(row['env'] == plan['env'] and row['loaded'] == plan['packages'].get(arm))
    grade = row['grade']
    fields(grade, ('session', 'first', 'final', 'responses', 'review', 'scorer', 'behavior', 'quality',
                   'changeBehavior', 'changeQuality', 'errors'))
    require(grade['session'] == row['session'])
    for proof in (row['session'], row['loadProof'], grade['review'], grade['scorer']):
        require(digest(proof) and proof not in seen)
        seen.add(proof)
    inputs = [case['workload'], *case['revisions']]
    if case['change']:
        inputs.append(case['change'])
    phases = row['phases']
    require(isinstance(phases, list) and 0 < len(phases) <= len(inputs))
    stopped = len(phases) < len(inputs)
    for phase, expected in zip(phases, inputs):
        fields(phase, ('input', 'response', 'cost'))
        require(phase['input'] == expected and digest(phase['response']))
        fields(phase['cost'], METRICS)
        for key, value in phase['cost'].items():
            minimum = 1 if key in ('ms', 'tokens') else 0
            require(value is None or (type(value) is int and minimum <= value < 2**53))
    require(grade['responses'] == [p['response'] for p in phases])
    first_done = len(phases) > len(case['revisions'])
    require(grade['first'] == (phases[len(case['revisions'])]['response'] if first_done else None))
    require(grade['final'] == (None if stopped else phases[-1]['response']))
    checks = [grade['behavior'], grade['quality']]
    if not first_done:
        require(checks == [None, None])
        checks = []
    for key in ('changeBehavior', 'changeQuality'):
        if case['change'] and not stopped:
            checks.append(grade[key])
        else:
            require(grade[key] is None)
    require(all(v is None or type(v) is bool for v in checks))
    errors = grade['errors']
    require(isinstance(errors, list) and set(errors) <= set(ERRORS))
    errors = set(errors)
    costs = {k: sum(p['cost'][k] for p in phases) for k in METRICS if all(p['cost'][k] is not None for p in phases)}
    missing = len(costs) != len(METRICS)
    overrun = any(costs.get(k, 0) > plan['budget'][k] for k in LIMITS)
    if stopped:
        require(overrun and 'unfinished' in errors)
    elif case['change'] and not missing:
        costs['changeMs'] = phases[-1]['cost']['ms']
        costs['firstMs'] = costs['ms'] - costs['changeMs']
    if None in checks or missing or overrun:
        errors.add('unfinished')
    return dict(ok=all(checks) and not errors, errors=errors, missing=missing, missingGrade=None in checks, cost=costs)


def summary(group):
    counts = Counter(error for row in group.values() for error in row['errors'])
    read_ok = sum(group[k]['ok'] for k in AUDITS)
    edit_ok = sum(group[k]['ok'] for k in EDITS)
    return dict(correct=read_ok + edit_ok, audits=read_ok, edits=edit_ok,
                missingCost=sum(row['missing'] for row in group.values()),
                missingGrade=sum(row['missingGrade'] for row in group.values()),
                qualityThreshold=read_ok >= 5 and edit_ok >= 5 and all(group[k]['ok'] for k in AUDITS[:2]),
                **{key: counts[key] for key in ERRORS})


def distribution(rows):
    rows = list(rows)
    result = {}
    for key in (*METRICS, 'firstMs', 'changeMs'):
        values = [row[key] for row in rows]
        result[key] = dict(median=median(values), worst=max(values), total=sum(values)) if values else None
    return result


def compare(candidate, baseline, high_risk):
    pairs = [k for k in EDITS if candidate[k]['ok'] and baseline[k]['ok']]
    changes = {k: {m: v - baseline[k]['cost'][m] for m, v in candidate[k]['cost'].items()} for k in pairs}
    delta = distribution(changes.values())
    criterion = False
    complete = not any(r['missing'] or r['missingGrade'] for group in (candidate, baseline) for r in group.values())
    if len(pairs) >= 4 and complete:
        time, rework = delta['ms']['median'], delta['rework']['total']
        criterion = time <= 0 and rework <= 0 and (time < 0 or rework < 0) and delta['unrelated']['total'] <= 0
    return dict(pairs=len(pairs), byCase=changes, delta=delta, costCriterion=criterion,
                candidate=distribution(candidate[k]['cost'] for k in pairs),
                baseline=distribution(baseline[k]['cost'] for k in pairs),
                newHighRiskErrors=sum(baseline[k]['ok'] and not candidate[k]['ok'] for k in high_risk))


def evaluate(plan, receipts, plan_pin):
    fields(receipts, ('schema', 'plan', 'rows'))
    require(receipts['plan'] == plan_pin and isinstance(receipts['rows'], list) and len(receipts['rows']) == 36)
    groups = {arm: {} for arm in ARMS}
    seen = set()
    for (case, arm), row in zip(assignments(plan), receipts['rows']):
        groups[arm][case['slot']] = score(plan, case, arm, row, seen)
    arms = {arm: summary(group) for arm, group in groups.items()}
    high_risk = [case['slot'] for case in plan['cases'] if case['highRisk']]
    comparisons = {arm: compare(groups[NEW], groups[arm], high_risk) for arm in (NATIVE, OLD)}
    candidate = arms[NEW]
    consider = (candidate['qualityThreshold'] and not any(candidate[k] for k in HARD)
                and candidate['correct'] >= arms[OLD]['correct'] and not comparisons[OLD]['newHighRiskErrors']
                and all(c['costCriterion'] for c in comparisons.values()))
    return dict(status='DESCRIPTIVE', authorized=False, arms=arms, comparisons=comparisons, considerExpansion=consider)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path)
    parser.add_argument('receipts', type=Path)
    parser.add_argument('--plan-sha256', required=True)
    parser.add_argument('--receipts-sha256', required=True)
    args = parser.parse_args()
    try:
        result = evaluate(read(args.plan, args.plan_sha256), read(args.receipts, args.receipts_sha256), args.plan_sha256)
    except (OSError, ValueError, TypeError, RecursionError):
        print(json.dumps(dict(status='UNVERIFIED', authorized=False)))
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
