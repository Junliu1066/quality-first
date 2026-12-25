"""A versioned business oracle. Neither a project test nor a model gets a vote here."""
import json
import re

from boundary import names, require
import causal
from contract import identifier, relative
from privacy import classify
from proof_contract import ROLES, equal, fields


CONFIRMED = {'user', 'contract', 'precedent'}
CHANNELS = {'output', 'visible', 'response', 'storage', 'event', 'state', 'file', 'device'}


def _mapping(value):
    require(isinstance(value, dict) and value and value.keys() <= CHANNELS)
    for values in value.values():
        fields(values)
        for key in values:
            identifier(key)


def _effects(items):
    require(isinstance(items, list) and len(items) <= 128)
    for effect in items:
        identifier(effect)


def _scenario(case, physical=False):
    require(isinstance(case, dict) and set(case) == {'role', 'steps'} and case['role'] in ROLES)
    steps = case['steps']
    require(isinstance(steps, list) and 1 <= len(steps) <= 48)
    signature = []
    for step in steps:
        keys = {'action', 'input', 'expect', 'effects'}
        optional = {'fault', 'faultEffects'}
        if physical:
            keys.add('trace')
            optional.add('faultTrace')
        require(isinstance(step, dict) and keys <= step.keys() <= keys | optional)
        if physical:
            causal.check_step(step, case['role'])
        identifier(step['action'])
        fields(step['input'], observation=False)
        signature.append((step['action'], step['input']))
        _mapping(step['expect'])
        _effects(step['effects'])
        if 'fault' in step:
            require(case['role'] == 'target')
            _mapping(step['fault'])
            for channel, changes in step['fault'].items():
                expected = step['expect'][channel]
                require(all(k in expected and not equal(v, expected[k]) for k, v in changes.items()))
        if 'faultEffects' in step:
            _effects(step['faultEffects'])
            require(case['role'] == 'target' and step['faultEffects'] != step['effects'])
    if case['role'] == 'target':
        if physical:
            require(any('faultTrace' in s for s in steps))
        else:
            require(any('fault' in s or 'faultEffects' in s for s in steps))
    return json.dumps(signature, sort_keys=True)


def _rule(rule, physical):
    keys = {'id', 'basis', 'source', 'entry', 'covers', 'fault', 'cases'}
    require(isinstance(rule, dict) and keys <= rule.keys() <= keys | {'selection'})
    if 'selection' in rule:
        choice = rule['selection']
        require(isinstance(choice, dict) and set(choice) == {'wanted', 'other', 'channel', 'field'})
        require(choice['channel'] in CHANNELS and choice['wanted'] != choice['other'])
        for value in choice.values():
            identifier(value)
    identifier(rule['id'])
    identifier(rule['basis'])
    require(rule['source'] in CONFIRMED | {'inferred', 'conflict', 'unknown'})
    relative(rule['entry'])
    covers = rule['covers']
    require(isinstance(covers, list) and 1 <= len(covers) <= 128 and len(set(covers)) == len(covers))
    for path in covers:
        relative(path)
    fault = rule['fault']
    require(isinstance(fault, dict) and fault['path'] in covers)
    if fault['op'] == 'baseline':
        require(set(fault) == {'path', 'op'})
    else:
        require(fault['op'] == 'return-argument' and set(fault) == {'path', 'op', 'line', 'argument'})
        require(type(fault['line']) is int and fault['line'] > 0 and fault['path'].endswith('.py'))
        require(isinstance(fault['argument'], str) and fault['argument'].isidentifier())
    cases = rule['cases']
    require(isinstance(cases, dict) and 3 <= len(cases) <= 16)
    names(list(cases))
    for key in cases:
        identifier(key)
    require(len({_scenario(c, physical) for c in cases.values()}) == len(cases))
    require({c['role'] for c in cases.values()} == ROLES)
    if physical:
        causal.controls(cases)
    return len(cases)


def conflicts(rules):
    """Only the same entry, initial state and complete input prefix are comparable."""
    seen = {}
    orders = {}
    bindings = {}
    windows = {}
    disputed = set()
    for rule in rules:
        if rule['source'] not in CONFIRMED:
            continue
        for name, case in rule['cases'].items():
            history = ()
            owner = rule['id'], name
            for step in case['steps']:
                history += (json.dumps([step['action'], step['input']], sort_keys=True),)
                facts = {(ch, k): v for ch, fields in step['expect'].items() for k, v in fields.items()}
                facts['effects', 'sequence'] = step['effects']
                if 'trace' in step:
                    trace = step['trace']
                    points, edges, layout = causal.signature(trace)
                    facts['trace', trace['probe']] = points, layout
                    window = rule['entry'], history, trace['probe']
                    # Only comparable windows constrain the same pair of scenarios.
                    peers = windows.setdefault(window, [])
                    for peer, prior in peers:
                        aliases = bindings.setdefault((peer, owner), ({}, {}))
                        if not causal.compatible(prior, trace, aliases):
                            disputed.update((peer[0], owner[0]))
                    peers.append((owner, trace))
                    if edges:
                        orders.setdefault(window, []).append((rule['id'], edges))
                for key, value in facts.items():
                    group = seen.setdefault((rule['entry'], history, key), {})
                    group.setdefault(json.dumps(value), set()).add(rule['id'])
                    if len(group) > 1:
                        disputed.update(*group.values())
    for group in orders.values():
        if len(group) > 1 and any(owner not in disputed for owner, _ in group):
            disputed.update(causal.cycle_owners(group))
    return disputed


def contrast_gap(rule):
    """For a source-selection claim, tie the two values to the exact fault site."""
    choice = rule.get('selection')
    for case in rule['cases'].values():
        if case['role'] != 'target':
            continue
        witness = False
        for step in case['steps']:
            args = step['input']
            if choice:
                channel, field = choice['channel'], choice['field']
                fault = step.get('fault', {}).get(channel, {})
                if field not in fault:
                    continue
                wanted, other = choice['wanted'], choice['other']
                if (wanted not in args or other not in args or not equal(args[other], fault[field])
                        or not equal(args[wanted], step['expect'][channel][field])):
                    return 'SELECTION_UNPROVEN'
                witness = True
            elif 'fault' in step and len(args) > 1:
                # With no binding, identical alternatives cannot prove provenance.
                for channel, changed in step['fault'].items():
                    for key in changed:
                        if sum(equal(v, step['expect'][channel][key]) for v in args.values()) > 1:
                            return 'NO_INPUT_CONTRAST'
        if choice and not witness:
            return 'SELECTION_UNPROVEN'
    return None


def validate(plan):
    require(isinstance(plan, dict) and set(plan) == {'schema', 'tree', 'observer', 'rules'})
    require(type(plan['schema']) is int and plan['schema'] in (1, 2))
    require(re.fullmatch(r'[a-f0-9]{40}(?:[a-f0-9]{24})?', plan['tree']))
    require(re.fullmatch(r'[a-f0-9]{64}', plan['observer']))
    rules = plan['rules']
    require(isinstance(rules, list) and 1 <= len(rules) <= 16)
    require(sum(_rule(rule, plan['schema'] == 2) for rule in rules) <= 64)
    require(len({rule['id'] for rule in rules}) == len(rules))
    # The plan is private and synthetic. Never print untrusted strings from an observation.
    require(not classify(json.dumps(rules, ensure_ascii=False)))


def compare(request, record, case, entry):
    """Validate every ordered receipt; only return locations in the protected oracle."""
    require(isinstance(record, dict) and set(record) == {'run', 'events'} and record['run'] == request['run'])
    events = record['events']
    require(isinstance(events, list))
    differences = []
    exact = True
    capture = causal.Capture()
    pairs = zip(case['steps'], request['steps'], events)
    for index, (step, sent, event) in enumerate(pairs, 1):
        try:
            required = {'ticket', 'action', 'entry', 'observed', 'effects'}
            allowed = required | {'trace'} if 'trace' in step else required
            require(isinstance(event, dict) and required <= event.keys() <= allowed)
            require(event['action'] == step['action'] and event['ticket'] == sent['ticket'] and event['entry'] == entry)
            observed = event['observed']
            _mapping(observed)
            require(observed.keys() == step['expect'].keys())
            require(all(observed[ch].keys() == want.keys() for ch, want in step['expect'].items()))
            _effects(event['effects'])
        except (ValueError, KeyError, TypeError):
            return differences, False, index - 1
        base = dict(step=index, action=step['action'])
        for channel, expected in step['expect'].items():
            for key, value in expected.items():
                actual = observed[channel][key]
                if not equal(value, actual):
                    differences.append(dict(base, channel=channel, field=key,
                                            expectedType=type(value).__name__, actualType=type(actual).__name__))
                alternative = step.get('fault', {}).get(channel, {}).get(key, value)
                exact &= equal(alternative, actual)
        if event['effects'] != step['effects']:
            differences.append(dict(base, channel='effects', field='sequence',
                                    expectedCount=len(step['effects']), actualCount=len(event['effects'])))
        exact &= event['effects'] == step.get('faultEffects', step['effects'])
        if 'trace' in step:
            try:
                window = capture.read(step['trace'], event['trace'], sent['ticket'])
            except (ValueError, KeyError, TypeError):
                return differences, False, index - 1
            delta = causal.differences(step['trace'], window)
            differences.extend(base | d for d in delta)
            exact &= not (causal.differences(step['faultTrace'], window) if 'faultTrace' in step else delta)
    complete = len(events) == len(case['steps'])
    return differences, exact if complete else False, len(events)
