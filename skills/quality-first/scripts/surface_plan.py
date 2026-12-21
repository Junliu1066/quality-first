"""Expand the current review through shared data, without persisting a registry."""
import math
import re

from boundary import names, require


def valid_value(value):
    if isinstance(value, str):
        return bool(value.strip()) and value.strip().casefold() not in {
            'skip', 'skipped', 'passed', '已检查', '已验证', '通过', '未验证'}
    if type(value) is float:
        return math.isfinite(value)
    return value is None or type(value) in (bool, int)


CHANNELS = {'backend': ('storage', 'response'), 'frontend': ('visible',),
            'integration': ('visible', 'response', 'storage')}


def validate_checks(checks):
    require(isinstance(checks, dict) and checks)
    names(list(checks))
    require(all(valid_value(v) for v in checks.values()))


def affected(plan):
    required = {'adapter', 'witness', 'builds', 'features', 'changed', 'platform'}
    require(isinstance(plan, dict) and plan.get('platform') in ('web', 'android'))
    required.add('checks' if 'checks' in plan else 'expectations')
    if plan['platform'] == 'android':
        required.add('devicePlan')
    require(set(plan) == required)
    builds = plan['builds']
    require(isinstance(builds, dict) and set(builds) == {'frontend', 'backend'})
    hashes = [plan['adapter'], plan['witness'], *builds.values()]
    if 'devicePlan' in plan:
        hashes.append(plan['devicePlan'])
    for value in hashes:
        require(isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value))
    require(plan['adapter'] != plan['witness'])
    features = plan['features']
    require(isinstance(features, dict))
    names(list(features))
    cases = expand(features, plan['changed'])
    if 'checks' in plan:
        validate_checks(plan['checks'])
    else:
        views = plan['expectations']
        require(isinstance(views, dict) and set(views) == set(cases))
        for view in views.values():
            require(isinstance(view, dict) and set(view) == set(CHANNELS['integration']))
            for checks in view.values():
                validate_checks(checks)
    return cases


def expand(features, changed):
    names(changed, features)
    require(changed)
    consumers = {}
    for feature, keys in features.items():
        names(keys)
        require(keys)
        for key in keys:
            consumers.setdefault(key, set()).add(feature)
    pending = set(changed)
    found = set()
    while pending:
        feature = pending.pop()
        found.add(feature)
        for key in features[feature]:
            pending.update(consumers.pop(key, set()) - found)
    return sorted(found)
