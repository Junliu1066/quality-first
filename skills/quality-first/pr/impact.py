"""Extend language-specific findings with declared and literal producer/consumer links."""
from collections import defaultdict
from pathlib import PurePosixPath

import architecture
from contract import matches
from discover_keys import SOURCES, keys
import integrity
from outbound_files import path_rules
import relations
import resources
import source_privacy
import stacks


def changes(pair):
    if pair['after'] is None:
        return set(pair['ours'])
    old, new = pair['before'], pair['after']
    return {p for p in old.keys() | new.keys() if old.get(p) != new.get(p)} | pair['modeChanges']


def _connections(files, facts, declared, gaps, linked, contracts, runtime):
    emits, listeners = defaultdict(set), defaultdict(dict)

    def link(name, key, role, line):
        if not key:
            return
        if role == 'write' or key.startswith('path:'):
            emits[name].add(('literal', key))
        edges = listeners['literal', key]
        edges[name] = min(line, edges.get(name, line))

    for name, data in files.items():
        suffix = PurePosixPath(name).suffix
        for key, role, line in facts[name].links:
            link(name, key, role, line)
        for key, spec in declared.items():
            if matches(name, spec['providers']):
                emits[name].add(('contract', key))
            if matches(name, spec['consumers']):
                listeners['contract', key][name] = None
        if suffix not in SOURCES or suffix == '.sql':
            continue
        if len(data) > 256 * 1024:
            gaps.add(name)
            continue
        try:
            text = data.decode('utf-8-sig')
        except UnicodeError:
            gaps.add(name)
            continue
        for line, key, role in keys(text, suffix):
            link(name, key, role, line)

    def expand(source):
        yield from runtime.get(source, ())
        for key in sorted(emits.get(source, ())):
            if key[0] == 'contract':
                contracts.add(key[1])
            for path, line in listeners.pop(key, {}).items():
                if path != source:
                    linked.add(path)
                    yield path, 'contract' if key[0] == 'contract' else key[1].partition(':')[0], line
    return expand


def crosses_boundary(files, selected, policy, facts, runtime):
    """Walk one immutable export, not a synthetic diff of the export against itself."""
    if len(selected) == len(files):
        return False
    # Keep the independent shallow safety pass. A richer toolchain may resolve
    # additional edges but must never erase uncertainty in the shallow inventory.
    tools = policy.get('_tools', {})
    if any(tools.values()):
        facts = stacks.index(files, tools)
    for side in (set(selected), files.keys() - selected.keys()):
        # The consumer queue is destructive; each direction needs fresh state.
        expand = _connections(files, facts, policy.get('contracts', {}), set(), set(), set(), runtime)
        affected, _ = architecture.impact_paths(side, {}, facts, (None, expand))
        if affected - side:
            return True
    return False


def trace(before, after, changed, policy):
    # Walk imports, shared state and cross-stack consumers in one queue per version.
    gaps, linked, contracts = set(), set(), set()
    old, new = [stacks.index(files, policy.get('_tools', {})) for files in (before, after)]
    base = resources.scan(before, 'base')
    candidate = resources.scan(after, 'candidate', prior=before)
    connections = (_connections(files, facts, policy.get('contracts', {}), gaps, linked, contracts, runtime)
                   for files, facts, runtime in ((before, old, base[2]), (after, new, candidate[2])))
    result = architecture.analyze(before, after, changed, policy, connections, indexes=(old, new))
    affected = set(result['affected'])
    result['runtimeLinks'] = [edge for edge in base[0] + candidate[0] if edge['consumer'] in affected]
    result['findings'].extend(item for item in candidate[1] if item['path'] in affected
                              or item['code'] == 'RUNTIME_RESOURCE_LIMIT')
    result['coverage'] = stacks.coverage(result['affected'], old, new)
    findings = result['findings']
    result['relations'] = []
    for label, index in (('base', old), ('candidate', new)):
        try:
            result['relations'].extend(dict(edge, snapshot=label) for edge in relations.context(index, changed))
        except ValueError:
            findings.append(dict(code='RELATION_LIMIT', level='gap', snapshot=label))
    for name in sorted(changed):
        findings.extend(stacks.differences(name, old.get(name), new.get(name)))
    if linked - changed:
        findings.append(dict(code='RELATED_CONSUMERS', level='warn', related=sorted(linked - changed)[:20]))
    if gaps:
        findings.append(dict(code='CONTRACT_SCAN_LIMIT', level='gap'))
    result['contracts'] = sorted(contracts)
    return result


def assess(pair, policy, result):
    changed = changes(pair)
    findings = result['findings']
    result.update(changed=sorted(changed), changedCount=len(changed), conflicts=pair['conflicts'], runtimeLinks=[])
    findings.extend(pair['findings'])
    if pair['after'] is None:
        if not any(f['code'] == 'MERGE_CONFLICT' for f in findings):
            findings.append(dict(code='MERGE_CONFLICT', level='block'))
        return
    before, after = pair['before'], pair['after']
    for path in sorted(changed):
        if path in pair['modeChanges']:
            findings.append(dict(code='EXECUTABLE_CHANGED', level='gap', path=path))
        if 'scope' in policy and not matches(path, policy['scope']):
            findings.append(dict(code='OUT_OF_SCOPE', level='block', path=path))
        if path in after and path_rules(path):
            findings.append(dict(code='SENSITIVE_PATH', level='gap', path=path))
        contents = []
        for version in (before, after):
            data = version.get(path)
            try:
                if data and '\0' in data.decode('utf-8-sig'):
                    raise UnicodeError
            except UnicodeError:
                findings.append(dict(code='OPAQUE_CHANGE', level='gap', path=path))
                data = None
            contents.append(data)
        findings.extend(source_privacy.analyze(path, *contents))
    protected = ['SKILL.md', '*/SKILL.md', 'AGENTS.md', '*/AGENTS.md', 'CODEOWNERS', '*/CODEOWNERS',
                 '.github/copilot-instructions.md', '.github/instructions/*', '.github/prompts/*']
    control = integrity.analyze(before, after, changed, dict(policy, protected=protected + policy['protected']))
    findings.extend(control['findings'])
    if not changed:
        return
    structural = trace(before, after, changed, policy)
    findings.extend(structural['findings'])
    affected = set(structural['affected'])
    modules = structural['modules']
    result.update(affected=sorted(affected), affectedCount=len(affected), contracts=structural['contracts'],
                  runtimeLinks=structural['runtimeLinks'],
                  coverage=structural['coverage'], impactLinks=structural['impactLinks'], relations=structural['relations'],
                  modules=modules, owners=sorted({policy['owners'][m] for m in modules if m in policy['owners']}),
                  addedEdges=structural['addedEdges'], removedEdges=structural['removedEdges'],
                  testDelta={key: len(control[key]) for key in ('addedCases', 'removedCases', 'touchedTests')})
    if policy['modules']:
        outside = [p for p in changed if not any(matches(p, globs) for globs in policy['modules'].values())]
        if outside:
            findings.append(dict(code='UNMAPPED_CHANGE', level='gap', related=sorted(outside)[:20]))
    if 'theirs' in pair and affected & pair['theirs']:
        findings.append(dict(code='BASE_INTERACTION', level='warn', related=sorted(affected & pair['theirs'])[:20]))
