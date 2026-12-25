"""Compare physical effects at a named observation boundary, not their global arrival order."""
from collections import defaultdict
from graphlib import TopologicalSorter

from boundary import require
from contract import identifier


COORD = ('object', 'attempt', 'stage')
POINT = {*COORD, 'target'}


def _key(row):
    return tuple(row[k] for k in COORD)


def _bindings(layout):
    require(isinstance(layout, dict) and 1 <= len(layout) <= 32)
    for label, instance in layout.items():
        identifier(label)
        identifier(instance)


def _graph(trace):
    require(isinstance(trace, dict) and trace.keys() == {'probe', 'layout', 'points', 'before'})
    identifier(trace['probe'])
    _bindings(trace['layout'])
    points = trace['points']
    require(isinstance(points, dict) and len(points) <= 128)
    nodes = {}
    for label, point in points.items():
        identifier(label)
        require(isinstance(point, dict) and point.keys() == POINT | {'count'})
        for k in POINT:
            identifier(point[k])
        require(type(point['count']) is int and 1 <= point['count'] <= 512)
        require(_key(point) not in nodes)
        nodes[_key(point)] = label
    require(sum(p['count'] for p in points.values()) <= 512)
    edges = trace['before']
    require(isinstance(edges, list) and len(edges) <= 256)
    graph = {k: set() for k in points}
    for edge in edges:
        require(isinstance(edge, list) and len(edge) == 2)
        first, last = edge
        require(first in graph and last in graph and first not in graph[last])
        graph[last].add(first)
    # Canonical precedence relation: redundant or permuted edges are equivalent.
    for name in TopologicalSorter(graph).static_order():
        graph[name] |= set().union(*(graph[prior] for prior in graph[name]))
    return graph


def check_step(step, role):
    expected = step['trace']
    graph = _graph(expected)
    if 'faultTrace' not in step:
        return
    require(role == 'target')
    fault = step['faultTrace']
    other = _graph(fault)
    require(all(expected[k] == fault[k] for k in ('layout', 'probe')))
    common = graph.keys() & other.keys()
    require(all(_key(expected['points'][k]) == _key(fault['points'][k]) for k in common))
    # A weaker oracle, or a relabelling, cannot serve as the negative control.
    combined = expected['points'] | fault['points']
    require(len({_key(p) for p in combined.values()}) == len(combined))
    for end in common:
        for start in graph[end] & common:
            require(start in other[end] or end in other[start])
    require(expected['points'] != fault['points'] or any(
        end in other[start] for end in common for start in graph[end] & common))


def _layout(trace, aliases):
    return tuple((k, aliases.setdefault(v, len(aliases))) for k, v in sorted(trace['layout'].items()))


def controls(cases):
    """Every collector, including those used to assert zero, needs a live positive control."""
    live, required, zero, probes = set(), set(), set(), set()
    for case in cases.values():
        for step in case['steps']:
            trace = step['trace']
            binding = trace['probe'], _layout(trace, {})
            probes.add(binding)
            stages = {(binding, p['stage']) for p in trace['points'].values()}
            required.update(stages)
            if case['role'] == 'neighbor':
                live.update(stages)
            if case['role'] == 'negative' and not trace['points']:
                zero.add(binding)
    require(required == live and probes == zero == {probe for probe, _ in live})


def compatible(left, right, aliases):
    """Preserve a bijection across common windows, ignoring unrelated probes."""
    return _layout(left, aliases[0]) == _layout(right, aliases[1])


def signature(trace):
    keys = {name: _key(p) for name, p in trace['points'].items()}
    points = sorted((keys[k], p['target'], p['count']) for k, p in trace['points'].items())
    edges = [(keys[a], keys[b]) for a, b in trace['before']]
    return points, edges, _layout(trace, {})


def cycle_owners(orders):
    """A required edge participates in a cycle exactly when its end reaches its start."""
    reachable = defaultdict(set)
    for _, edges in orders:
        for start, end in edges:
            reachable[start].add(end)
    for middle, successors in reachable.items():
        for targets in reachable.values():
            if middle in targets:
                targets.update(successors)
    return {owner for owner, edges in orders if any(a in reachable.get(b, ()) for a, b in edges)}


class Capture:
    """One scenario. Never reuse an event or silently rebind a runtime instance."""
    def __init__(self):
        self.identities = {}
        self.inverse = {}
        self.positions = defaultdict(int)
        self.seen = set()

    def read(self, expected, record, ticket):
        keys = {'probe', 'layout', 'invocation', 'start', 'stop', 'events'}
        require(isinstance(record, dict) and record.keys() == keys)
        probe = expected['probe']
        require(record['probe'] == probe and record['invocation'] == ticket)
        _bindings(record['layout'])
        require(expected['layout'].keys() == record['layout'].keys())
        for role, group in expected['layout'].items():
            actual = record['layout'][role]
            require(self.identities.setdefault(group, actual) == actual)
            require(self.inverse.setdefault(actual, group) == group)
        events, start, stop = record['events'], record['start'], record['stop']
        require(isinstance(events, list) and len(events) <= 512)
        require(type(start) is int and type(stop) is int and start == self.positions[probe])
        require(stop == start + len(events))
        result = defaultdict(list)
        for seq, event in enumerate(events, start + 1):
            require(isinstance(event, dict) and event.keys() == POINT | {'id', 'seq'})
            require(type(event['seq']) is int and event['seq'] == seq)
            for k in POINT | {'id'}:
                identifier(event[k])
            require(event['id'] not in self.seen)
            self.seen.add(event['id'])
            result[_key(event)].append((seq, event['target']))
        self.positions[probe] = stop
        return result


def differences(expected, actual):
    """Only plan coordinates leave this module. Every occurrence counts."""
    delta = []
    positions = {}
    known = set()
    for label, point in sorted(expected['points'].items()):
        key = _key(point)
        known.add(key)
        items = actual.get(key, ())
        if len(items) != point['count'] or any(dest != point['target'] for _, dest in items):
            delta.append(dict(channel='trace', field=label, expectedCount=point['count'], actualCount=len(items)))
        if items:
            positions[label] = (items[0][0], items[-1][0])
    extras = sum(len(actual[key]) for key in actual.keys() - known)
    if extras:
        delta.append(dict(channel='unexpected', field='events', expectedCount=0, actualCount=extras))
    for a, b in expected['before']:
        if a in positions and b in positions and positions[a][1] >= positions[b][0]:
            delta.append(dict(channel='order', field=a + '>' + b))
    return delta
