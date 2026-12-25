"""Plan one topological witness per feasible ordering of conflicting operations. Never execute."""
from graphlib import CycleError, TopologicalSorter
from itertools import combinations
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'scripts')]
from boundary import load, names, require  # noqa: E402
from contract import identifier  # noqa: E402
from privacy import classify  # noqa: E402


def _resources(item, bindings):
    def access(key):
        if not key.startswith('local:'):
            return None, key
        actor = item.get('actor')
        require(actor in bindings and len(key) > 6)
        return bindings[actor], key

    reads, writes = item.get('reads', []), item.get('writes', [])
    for values in (reads, writes, item.get('after', [])):
        names(values)
        require(len(values) <= 32)
    if not reads and not writes:
        return None  # Unclassified actions (including crash/restart) constrain all peers.
    return set(map(access, reads)), set(map(access, writes))


def _conflict(a, b):
    if a is None or b is None:
        return True
    return bool(a[1] & (b[0] | b[1]) or b[1] & a[0])


def _orders(graph, access):
    # Orient only conflicting pairs. Each feasible orientation gives one
    # equivalence class; an independent action may enable a future conflict.
    keys = sorted(graph)
    pairs = [(a, b) for a, b in combinations(keys, 2) if _conflict(access[a], access[b])]
    closure = {k: set(deps) for k, deps in graph.items()}
    for k in TopologicalSorter(graph).static_order():
        closure[k] |= set().union(*(closure[v] for v in graph[k]))
    pending = [(0, closure)]
    while pending:
        index, prior = pending.pop()
        for i in range(index, len(pairs)):
            a, b = pairs[i]
            if a in prior[b] or b in prior[a]:
                continue
            for first, last in ((b, a), (a, b)):
                updated = prior.copy()
                added = prior[first] | {first}
                for k in keys:
                    if last == k or last in prior[k]:
                        updated[k] = prior[k] | added
                pending.append((i + 1, updated))
            break
        else:
            # Every predecessor has strictly fewer ancestors; break ties by ID.
            yield sorted(keys, key=lambda k: (len(prior[k]), k))


def generate_schedules(operations, limit=32, *, bindings=None):
    require(type(limit) is int and 1 <= limit <= 128)
    require(isinstance(operations, list) and 1 <= len(operations) <= 32)
    graph, access = {}, {}
    for item in operations:
        require(isinstance(item, dict) and 'id' in item and item.keys() <=
                {'id', 'after', 'actor', 'reads', 'writes', 'layout'})
        for name in item.keys() & {'id', 'actor', 'layout'}:
            identifier(item[name])
        key = item['id']
        if key in graph:
            return dict(schedules=[], gap='duplicate-id', truncated=False)
        access[key] = _resources(item, bindings or {})
        graph[key] = set(item.get('after', []))
    if any(deps - graph.keys() for deps in graph.values()):
        return dict(schedules=[], gap='missing-dependency', truncated=False)
    schedules = []
    try:
        for order in _orders(graph, access):
            if len(schedules) == limit:
                return dict(schedules=schedules, gap='schedule-limit', truncated=True)
            schedules.append(order)
    except CycleError:
        return dict(schedules=[], gap='cycle', truncated=False)
    return dict(schedules=schedules, gap=None, truncated=False)


def draft(model):
    require(isinstance(model, dict) and model.keys() == {'schema', 'limit', 'operations', 'layouts'})
    require(type(model['schema']) is int and model['schema'] == 1)
    require(not classify(json.dumps(model, ensure_ascii=False)))
    layouts = model['layouts']
    require(isinstance(layouts, dict) and 1 <= len(layouts) <= 8)
    require(isinstance(model['operations'], list) and all(isinstance(op, dict) for op in model['operations']))
    actors = {op['actor'] for op in model['operations'] if 'actor' in op}
    rows = []
    for label, bindings in layouts.items():
        identifier(label)
        require(isinstance(bindings, dict) and bindings.keys() == actors)
        for value in bindings.values():
            identifier(value)
        result = generate_schedules(model['operations'], model['limit'], bindings=bindings)
        rows.append(dict(layout=label, **result))
    return dict(layouts=rows, executed=False, authorized=False, complete=False,
                truncated=any(r['truncated'] for r in rows))


def main():
    try:
        require(len(sys.argv) == 2)
        model, stamp = load(Path(sys.argv[1]))
        result = dict(draft(model), model=stamp)
    except (ValueError, KeyError, TypeError, OSError, RecursionError, OverflowError):
        print(json.dumps(dict(gap='invalid-model', authorized=False, executed=False, complete=False)))
        return 2
    print(json.dumps(result))
    return 2 if any(r['gap'] for r in result['layouts']) else 0


if __name__ == '__main__':
    raise SystemExit(main())
