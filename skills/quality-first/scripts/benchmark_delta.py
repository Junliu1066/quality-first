"""Compare every participating edge, not counts or only the shortest witness."""
from collections import defaultdict

from boundary import require, review


def reachable(graph, start, stop):
    pending = [start]
    seen = set()
    while pending:
        node = pending.pop()
        if node in seen or node == stop:
            continue
        seen.add(node)
        pending.extend(graph[node])
    return seen


def violations(policy, facts):
    graph = facts['graph']
    reverse = defaultdict(list)
    for parent, children in graph.items():
        for child in children:
            reverse[child].append(parent)
    keys = set()
    for index, rule in enumerate(policy['rules'], 1):
        upstream = reachable(graph, rule['from'], rule['via'])
        downstream = reachable(reverse, rule['to'], rule['via'])
        for parent in upstream:
            for child in graph[parent]:
                if child in downstream:
                    keys.add(('path', index, parent, child))
    for state, writers in facts['writes'].items():
        for writer in writers:
            if writer != policy['owners'][state]:
                keys.add(('writer', state, writer))
    if policy['noCycles']:
        for parent, children in graph.items():
            ancestors = reachable(reverse, parent, None)
            keys.update(('cycle', parent, child) for child in children if child in ancestors)
    return keys


def delta(policy, before, after, base_id, head_id):
    review(policy, before, base_id)
    findings = review(policy, after, head_id)
    require(base_id != head_id or before == after)
    old = violations(policy, before)
    new = violations(policy, after)
    status = 'NEW_VIOLATION' if new - old else 'EXISTING_VIOLATION' if new else 'NO_MATCH'
    return int(bool(new)), {'status': status, 'introduced': sorted(new - old),
                            'removed': sorted(old - new), 'remaining': sorted(old & new),
                            'witnesses': findings, 'authorized': False}
