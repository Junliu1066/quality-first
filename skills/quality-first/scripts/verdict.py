"""Offline scoped advice. A protected plan defines the obligations, not the submitted answers."""
import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boundary import names, require
from proof_contract import compare, equal, fields, validate
from reconcile import decode, pinned


def _proof(rule, receipt, subject, key):
    plan = rule['plan']
    validate(plan)
    require(plan['candidate'] == subject and plan['rule'] == key == receipt['rule'])
    versions = receipt['versions']
    original = rule.get('planText', json.dumps(plan)).encode('utf-8')
    require(sha256(original).hexdigest() == versions['plan'])
    require(json.dumps(decode(original), sort_keys=True) == json.dumps(plan, sort_keys=True))
    require(all(versions[k] == plan[k] for k in ('observer', 'fault', 'candidate')))
    failures = ['PROOF_BLOCK'] if receipt.get('status') == 'BLOCK' else []
    runs = receipt.get('runs')
    if not isinstance(runs, list):
        return failures, ['MISSING_RUNS']
    gaps = [] if len(runs) == 3 else ['ROUND_COUNT']
    seen = set()
    for phase, row in zip(('fault', 'candidate', 'repeat'), runs):
        build = plan['fault'] if phase == 'fault' else subject
        try:
            require(row['phase'] == phase and row['subject'] == build and row['observer'] == plan['observer'])
            require(type(row['exitCode']) is int and row['exitCode'] == 0 and re.fullmatch('[0-9a-f]{32}', row['run']))
            require(row['run'] not in seen)
            seen.add(row['run'])
            raw = base64.b64decode(row['raw'], validate=True)
            require(sha256(raw).hexdigest() == row['sha256'])
            diff, exact = compare(raw, row['run'], build, plan['cases'])
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            gaps.append('INVALID_RUN:' + phase)
            continue
        if phase == 'fault':
            if not exact:
                gaps.append('FAULT_NOT_REPRODUCED')
        else:
            failures.extend(d['case'] + ':' + d['field'] for d in diff)
    if (receipt.get('status') != 'DISCRIMINATES' or receipt.get('faultMatched') is not True
            or 'candidateFailed' in receipt or 'reason' in receipt or 'error' in receipt):
        gaps.append('INCOMPLETE_PROOF')
    return failures, gaps


def _inspect(rule, record, subject, key):
    kind = rule['kind']
    if kind == 'proof':
        return _proof(rule, record, subject, key)
    require(record['subject'] == subject)
    if kind == 'review':
        names([rule['author'], rule['reviewer']])
        require(record['reviewer'] == rule['reviewer'] and re.fullmatch('[a-f0-9]{64}', record['evidence']))
    expected, actual = rule['expect'], record['observed']
    fields(expected)
    require(isinstance(actual, dict))
    failures = []
    gaps = [] if actual.keys() == expected.keys() else ['FIELD_SET']
    for name in actual.keys() & expected.keys():
        try:
            fields({name: actual[name]})
        except ValueError:
            gaps.append('INVALID:' + name)
        else:
            if not equal(actual[name], expected[name]):
                failures.append(name)
    return sorted(failures), sorted(gaps)


def evaluate(plan, bundle, subject):
    require(re.fullmatch('[0-9a-f]{64}', subject) and plan['subject'] == bundle['subject'] == subject)
    require(plan['revision'] == bundle['revision'] and re.fullmatch(r'[a-zA-Z0-9._-]{1,60}', plan['revision']))
    rules, records = plan['rules'], bundle['records']
    require(isinstance(rules, dict) and rules and isinstance(records, dict))
    names(list(rules))
    require(any(rule['kind'] in ('check', 'proof') for rule in rules.values()))
    blocks, gaps, verified, notes = [], [], [], []
    if records.keys() - rules.keys():
        gaps.append('UNPLANNED_RECORD')
    if any(r['kind'] == 'proof' for r in rules.values()) and not any(r['kind'] == 'review' for r in rules.values()):
        gaps.append('INDEPENDENT_REVIEW_MISSING')
    for key, rule in rules.items():
        require(rule['kind'] in ('check', 'review', 'proof', 'advice'))
        if rule['kind'] == 'advice':
            notes.append(key)
            continue
        try:
            failures, missing = _inspect(rule, records[key], subject, key)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            gaps.append(key + ':MISSING_STALE_OR_INVALID')
            continue
        blocks.extend(key + ':' + x for x in failures)
        gaps.extend(key + ':' + x for x in missing)
        if not failures and not missing:
            verified.append(key)
    status = 'BLOCK' if blocks else 'UNVERIFIED' if gaps else 'IN_SCOPE_ONLY'
    return dict(status=status, subject=subject, revision=plan['revision'], blocks=blocks, gaps=gaps,
                verified=verified, advice=notes, authorized=False, advisory=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for field in ('plan', 'bundle', 'subject', 'plan-pin', 'bundle-pin'):
        parser.add_argument('--' + field, required=True)
    args = parser.parse_args()
    try:
        plan = decode(pinned(args.plan, args.plan_pin))
        bundle = decode(pinned(args.bundle, args.bundle_pin))
        result = evaluate(plan, bundle, args.subject)
    except (ValueError, KeyError, TypeError, OSError, AttributeError, RecursionError):
        result = dict(status='UNVERIFIED', gaps=['INPUT_OR_BINDING'], authorized=False)
    print(json.dumps(result, sort_keys=True))
    return {'IN_SCOPE_ONLY': 0, 'BLOCK': 1, 'UNVERIFIED': 2}[result['status']]


if __name__ == '__main__':
    sys.exit(main())
