"""Validate a single independently specified regression and its unaffected controls."""
import json
import re

from boundary import names, require, unique

ROLES = {'target', 'neighbor', 'negative'}
VERDICTS = {'pass', 'passed', 'fail', 'failed', 'skip', 'skipped', 'ok', 'success',
            'approved', 'verified', 'matched', 'testpassed', 'unverified', 'todo',
            '通过', '不通过', '跳过', '已检查', '已验证', '未验证'}


def fields(values, *, observation=True):
    require(isinstance(values, dict) and 0 < len(values) <= 128)
    names(list(values))
    for key, value in values.items():
        # Exact integer units or an explicitly formatted string; no lossy float equality.
        require(value is None or type(value) in (bool, int, str))
        if observation:
            require(key.casefold() not in VERDICTS | {'status', 'result', 'authorized', 'verdict'})
            if isinstance(value, str):
                require(value.strip().casefold() not in VERDICTS)


def equal(left, right):
    return type(left) is type(right) and left == right


def validate(plan):
    require(isinstance(plan, dict) and set(plan) == {'rule', 'observer', 'fault', 'candidate', 'cases'})
    names([plan['rule']])
    hashes = [plan[key] for key in ('observer', 'fault', 'candidate')]
    require(all(isinstance(h, str) and re.fullmatch('[a-f0-9]{64}', h) for h in hashes))
    require(len(set(hashes)) == len(hashes))
    cases = plan['cases']
    require(isinstance(cases, dict) and 3 <= len(cases) <= 128)
    names(list(cases))
    roles, inputs = set(), set()
    for case in cases.values():
        require(isinstance(case, dict) and isinstance(case.get('role'), str))
        role = case['role']
        required = {'role', 'input', 'expect'}
        if role == 'target':
            required.add('fault')
        require(set(case) == required)
        roles.add(role)
        fields(case['input'], observation=False)
        inputs.add(json.dumps(case['input'], sort_keys=True))
        fields(case['expect'])
        if role == 'target':
            fields(case['fault'])
            for key, value in case['fault'].items():
                require(key in case['expect'] and not equal(case['expect'][key], value))
    require(roles == ROLES and len(inputs) == len(cases))
    return {name: case['input'] for name, case in cases.items()}


def compare(data, run, subject, cases):
    record = json.loads(data.decode('utf-8'), object_pairs_hook=unique)
    require(isinstance(record, dict) and set(record) == {'run', 'subject', 'observed'})
    require(record['run'] == run and record['subject'] == subject)
    rows = record['observed']
    require(isinstance(rows, dict) and rows.keys() == cases.keys())
    differences = []
    exact_fault = True
    for name, case in cases.items():
        actual = rows[name]
        fields(actual)
        require(actual.keys() == case['expect'].keys())
        for key, expected in case['expect'].items():
            value = actual[key]
            if not equal(value, expected):
                differences.append(dict(case=name, field=key, expected=expected, actual=value))
            if not equal(value, case.get('fault', {}).get(key, expected)):
                exact_fault = False
    return differences, exact_fault
