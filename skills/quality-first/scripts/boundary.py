"""Check an explicit dependency and write map. Never execute the reviewed project."""
import hashlib
import json
import re
import sys
from collections import deque
from graphlib import CycleError, TopologicalSorter


class Incomplete(ValueError):
    pass


def require(ok):
    if not ok:
        raise Incomplete('invalid or incomplete evidence')


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def load(path):
    with open(path, 'rb') as stream:
        data = stream.read(1_048_577)
    require(len(data) <= 1_048_576)
    return json.loads(data, object_pairs_hook=unique), hashlib.sha256(data).hexdigest()


def names(items, domain=None):
    require(isinstance(items, list) and len(items) <= 2048)
    for item in items:
        require(isinstance(item, str) and re.fullmatch('[a-zA-Z0-9_][a-zA-Z0-9_.:/-]{0,119}', item))
        require(domain is None or item in domain)
    require(len(set(items)) == len(items))


def bypass(graph, source, target, via):
    # A compliant branch must not mask a second, noncompliant path.
    pending = deque([source])
    parent = {source: None}
    while pending:
        node = pending.popleft()
        if node == target:
            path = []
            while node is not None:
                path.append(node)
                node = parent[node]
            return path[::-1]
        for child in graph[node]:
            if child not in parent and child != via:
                parent[child] = node
                pending.append(child)
    return None


def review(policy, facts, expected):
    require(isinstance(policy, dict) and set(policy) == {'rules', 'owners', 'noCycles'})
    require(isinstance(facts, dict) and set(facts) == {'subject', 'complete', 'graph', 'writes'})
    require(re.fullmatch('[0-9a-f]{40}(?:[0-9a-f]{24})?', expected))
    require(facts['complete'] is True and facts['subject'] == expected)
    graph, writes = facts['graph'], facts['writes']
    rules, owners = policy['rules'], policy['owners']
    require(isinstance(graph, dict) and graph and isinstance(writes, dict))
    require(isinstance(rules, list) and len(rules) <= 128 and isinstance(owners, dict))
    require(type(policy['noCycles']) is bool and (rules or owners or policy['noCycles']))
    names(list(graph))
    for children in graph.values():
        names(children, graph)
    require(sum(map(len, graph.values())) <= 20000)
    names(list(owners))
    require(set(owners) == set(writes))
    findings = []
    for i, rule in enumerate(rules, 1):
        require(isinstance(rule, dict) and set(rule) == {'from', 'to', 'via'})
        source, target, via = rule['from'], rule['to'], rule['via']
        names([source, target] + ([] if via is None else [via]), graph)
        path = bypass(graph, source, target, via)
        if path:
            findings.append({'kind': 'forbiddenPath', 'rule': i, 'path': path})
    for key, owner in owners.items():
        names([owner], graph)
        names(writes[key], graph)
        require(writes[key])
        for actual in writes[key]:
            if actual != owner:
                findings.append({'kind': 'foreignWriter', 'state': key,
                                 'expected': owner, 'actual': actual})
    if policy['noCycles']:
        try:
            TopologicalSorter(graph).prepare()
        except CycleError as exc:
            findings.append({'kind': 'cycle', 'path': exc.args[1][::-1]})
    return findings


def main(args):
    try:
        require(len(args) == 3)
        policy, rules_hash = load(args[0])
        facts, facts_hash = load(args[1])
        findings = review(policy, facts, args[2])
        report = {'subject': args[2], 'policyHash': rules_hash, 'evidenceHash': facts_hash,
                  'scope': 'supplied-map-only', 'findings': findings,
                  'status': 'VIOLATION' if findings else 'NO_MATCH'}
        code = int(bool(findings))
    except (OSError, ValueError, RecursionError):
        report = {'status': 'UNVERIFIED', 'message': '核对输入格式、对象摘要、缺失模块与写入清单'}
        code = 2
    print(json.dumps(report, ensure_ascii=False))
    return code


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
