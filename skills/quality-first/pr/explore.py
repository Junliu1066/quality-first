"""Draft journey cases from one reviewer-owned, synthetic state machine. No execution."""
from collections import deque
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'scripts')]
from boundary import load, names, require  # noqa: E402
from contract import identifier  # noqa: E402
import journey  # noqa: E402
from privacy import classify  # noqa: E402

MAX_CASES = 16
MAX_EDGES_VISITED = 4096
RESERVED = {'expect', 'expected', 'observed', 'fault', 'faulteffects', 'effects', 'role', 'ticket',
            'answer', 'candidate', 'verdict', 'authorized', 'command', 'cmd', 'argv', 'shell'}


def _selector(model):
    if 'distinguish' not in model:
        return None
    choice = model['distinguish']
    require(isinstance(choice, dict) and set(choice) == {'channel', 'field'})
    channel, field = choice['channel'], choice['field']
    identifier(field)
    require(channel in journey.CHANNELS or (channel, field) == ('effects', 'sequence'))
    return channel, field


def _transition(edge, graph, selector):
    require(isinstance(edge, dict) and edge['from'] in graph and edge['to'] in graph)
    step = {key: value for key, value in edge.items() if key not in {'from', 'to', 'role'}}
    has_fault = 'fault' in step or 'faultEffects' in step
    if 'role' in edge:
        require(not has_fault and edge['role'] in ('neighbor', 'negative'))
    # Validate even unreachable edges against the actual oracle, including typed differences.
    role = 'target' if has_fault else edge.get('role', 'neighbor')
    signature = journey._scenario(dict(role=role, steps=[step]))
    for key in step['input']:
        require(''.join(c for c in key.casefold() if c.isalnum()) not in RESERVED)
    matches = has_fault
    if selector:
        channel, field = selector
        matches = ('faultEffects' in step if channel == 'effects'
                   else field in step.get('fault', {}).get(channel, {}))
    return signature, (edge['to'], step, edge.get('role'), has_fault, matches)


def _graph(model):
    required = {'schema', 'initial', 'states', 'transitions'}
    require(isinstance(model, dict) and required <= model.keys() <= required | {'maxDepth', 'distinguish'})
    require(type(model['schema']) is int and model['schema'] == 1)
    names(model['states'])
    require(1 <= len(model['states']) <= 128 and model['initial'] in model['states'])
    depth = model.get('maxDepth', 4)
    require(type(depth) is int and 1 <= depth <= 12)
    edges = model['transitions']
    require(isinstance(edges, list) and 1 <= len(edges) <= 256)
    selector = _selector(model)
    graph = {state: {} for state in model['states']}
    seen = {}
    for edge in edges:
        signature, transition = _transition(edge, graph, selector)
        # One initial state + deterministic steps imply unique action/input paths. Compare
        # serialized edges so that True and 1 cannot silently collapse into the same oracle.
        canonical = json.dumps(edge, sort_keys=True)
        require(len(canonical) <= 4096)
        key = edge['from'], signature
        require(seen.setdefault(key, canonical) == canonical)
        graph[edge['from']][signature] = transition
    return graph, depth


def explore(model):
    graph, depth = _graph(model)
    text = json.dumps(model, ensure_ascii=False)
    require(len(text.encode('utf-8')) <= 262144 and not classify(text))
    # Keep histories, not only visited states: A,B and B,A may expose different failures.
    pending = deque([(model['initial'], [], False, False)])
    first, extras = {}, []
    truncated = False
    budget = MAX_EDGES_VISITED
    while pending and budget:
        state, path, faulty, distinguished = pending.popleft()
        for end, step, control, fault, matches in graph[state].values():
            if not budget:
                truncated = True
                break
            budget -= 1
            steps = [*path, step]
            affected = faulty or fault
            witness = distinguished or matches
            if graph[end]:
                if len(steps) < depth:
                    pending.append((end, steps, affected, witness))
                else:
                    truncated = True
            # A control after a faulty prefix is no longer an independent control.
            if affected and not witness:
                continue
            role = 'target' if witness else control
            if role:
                case = dict(role=role, steps=steps)
                if role not in first:
                    first[role] = case
                elif len(extras) < MAX_CASES:
                    extras.append(case)
                else:
                    truncated = True
    # Reserve each role's shortest witness before filling the remaining slots in BFS order.
    selected = [*first.values(), *extras]
    cases = {f'case{i}': case for i, case in enumerate(selected[:MAX_CASES], 1)}
    gaps = [f'MISSING_{role.upper()}' for role in sorted(journey.ROLES - first.keys())]
    return dict(cases=cases, gaps=gaps, truncated=truncated or bool(pending) or len(selected) > MAX_CASES)


def main():
    try:
        require(len(sys.argv) == 2)
        path = Path(sys.argv[1])
        require(not path.is_symlink() and path.is_file())
        model, _ = load(path)
        draft = explore(model)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        draft = dict(cases={}, gaps=['INVALID_MODEL'], truncated=False)
    print(json.dumps(draft, separators=(',', ':')))
    return 2 if draft['gaps'] else 0


if __name__ == '__main__':
    sys.exit(main())
