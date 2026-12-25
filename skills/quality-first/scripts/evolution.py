"""Replay reviewed rule revisions and compare like-for-like captures, without changing policy."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boundary import names, require
from reconcile import decode, pinned


def score(expected, outcomes):
    require(outcomes.keys() == expected.keys())
    errors = {}
    for case, wanted in expected.items():
        actual = outcomes[case]
        require(wanted in ('critical', 'fault', 'normal', 'unknown'))
        require(actual in ('block', 'clear', 'gap'))
        if wanted in ('critical', 'fault') and actual != 'block':
            errors[case] = 'criticalMiss' if wanted == 'critical' else 'miss'
        elif wanted == 'normal' and actual != 'clear':
            errors[case] = 'falseBlock' if actual == 'block' else 'falseGap'
        elif wanted == 'unknown' and actual != 'gap':
            errors[case] = 'unsafePass' if actual == 'clear' else 'unsupportedBlock'
    return errors


def compare(data, version, active):
    expected = data['expected']
    names(list(expected))
    require({'normal', 'unknown', 'critical'} <= set(expected.values()))
    require(data['before'] == active and data['after'] == version and version != active)
    before, after = (score(expected, data[k]) for k in ('old', 'new'))
    added = sorted(k for k, v in after.items() if before.get(k) != v)
    fixed = sorted(before.keys() - after.keys())
    return dict(old=dict(Counter(before.values())), new=dict(Counter(after.values())),
                added=added, fixed=fixed, eligible=bool(fixed) and not added and not after)


def replay(book, current):
    require(book['scope'] == current['scope'])
    names([book['scope']])
    names(list(book['rules']))
    require(book['rules'])
    results = {}
    for key, record in book['rules'].items():
        active = record['base']
        names([active])
        prior, verified, pending = [], {active}, None
        previous_state = 'active'
        state, changes, reasons = 'active', [], []
        for event in record['events']:
            action = event['action']
            if action == 'propose':
                require(state in ('active', 'recheck', 'retired'))
                require(event['reason'] in ('incident', 'miss', 'falsePositive', 'recurrence', 'source', 'model', 'merge'))
                pending = event['version']
                names([pending])
                require(pending not in verified)
                state = 'candidate'
                reasons.append(event['reason'])
            elif action == 'compare':
                require(state == 'candidate')
                result = compare(event, pending, active)
                changes.append(result)
                state = 'review' if result['eligible'] else 'recheck'
            elif action == 'activate':
                require(state == 'review' and event['version'] == pending)
                require(re.fullmatch('[0-9a-f]{64}', event['approval']))
                prior.append((active, previous_state))
                active = pending
                previous_state = 'active'
                verified.add(active)
                state = 'active'
            elif action in ('rollback', 'retire', 'recheck'):
                require(re.fullmatch('[0-9a-f]{64}', event['approval']))
                require(event['version'] == active)
                if action == 'rollback':
                    require(prior)
                    active, previous_state = prior.pop()
                    state = previous_state
                else:
                    if previous_state != 'retired':
                        previous_state = 'retired' if action == 'retire' else 'recheck'
                    state = previous_state
            else:
                raise ValueError('unknown event')
        sources = record['sources']
        require(isinstance(sources, dict) and sources)
        names(list(sources))
        require(all(re.fullmatch('[0-9a-f]{64}', digest) for digest in sources.values()))
        changed = sorted(k for k, v in sources.items() if current['sources'].get(k) != v)
        if changed and state != 'retired':
            state = 'recheck'
        results[key] = dict(state=state, selected=None if previous_state == 'retired' else active,
                            sourceChanges=changed, reasons=reasons, comparisons=changes)
    return dict(rules=results, authorized=False, advisory=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ('history', 'history-pin', 'current', 'current-pin'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    try:
        report = replay(decode(pinned(args.history, args.history_pin)), decode(pinned(args.current, args.current_pin)))
    except (ValueError, OSError, TypeError, KeyError, AttributeError, RecursionError):
        print(json.dumps(dict(status='UNVERIFIED', authorized=False)))
        sys.exit(2)
    print(json.dumps(report, sort_keys=True))
    sys.exit(2 if any(r['state'] in ('candidate', 'recheck', 'review') for r in report['rules'].values()) else 0)
