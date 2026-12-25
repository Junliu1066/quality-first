"""Compare the two static snapshots. Nothing here loads code from the PR."""
from collections import Counter, defaultdict, deque
from fnmatch import fnmatchcase

from symbols import Facts, Threshold, extract


def _issue(code, path, line, related=(), level='warn'):
    return {'code': code, 'level': level, 'path': path, 'line': line, 'related': list(related)}


def _index(snapshot, attribute):
    index = defaultdict(set)
    for path, facts in snapshot.items():
        for key in getattr(facts, attribute):
            index[key].add(path)
    return index


def _walk(roots, graph):
    """Breadth-first predecessor tree, also used to reconstruct a witness path."""
    seen = dict.fromkeys(sorted(roots))
    queue = deque(seen)
    while queue:
        node = queue.popleft()
        for neighbor in sorted(graph.get(node, ())):
            if neighbor not in seen:
                queue.append(neighbor)
                seen[neighbor] = node
    return seen


def _impact(changed, old, new, connections):
    # Walk each snapshot independently: a deleted edge and a new edge may never coexist.
    affected = set(changed)
    witnesses = []
    for label, snapshot, expand in zip(('base', 'candidate'), (old, new), connections, strict=True):
        reverse = _index(snapshot, 'imports')
        possible = _index(snapshot, 'possible_imports')
        readers = _index(snapshot, 'reads')
        writers = _index(snapshot, 'writes')
        pending = deque(sorted(changed))
        seen = set(changed)
        while pending:
            node = pending.popleft()
            neighbors = {p: ('import', snapshot[p].imports[node]) for p in reverse[node]}
            for p in possible[node]:
                neighbors.setdefault(p, ('possible-import', snapshot[p].possible_imports[node]))
            if expand:
                for consumer, kind, line in expand(node):
                    neighbors.setdefault(consumer, (kind, line))
            if node in snapshot:
                for key in snapshot[node].writes:
                    if key[0]:
                        for path in readers.pop(key, set()) | writers.pop(key, set()):
                            neighbors.setdefault(path, ('state', None))
            for path in sorted(neighbors.keys() - seen):
                kind, line = neighbors[path]
                witnesses.append(dict(snapshot=label, source=node, consumer=path, kind=kind, line=line))
                pending.append(path)
                seen.add(path)
        affected.update(seen)
    return affected, witnesses


impact_paths = _impact


def _components(snapshot, reverse):
    """Iterative Kosaraju: even a repository-sized import chain fits the Python stack."""
    seen = set()
    order = []
    for root in snapshot:
        stack = [(root, False)]
        while stack:
            node, done = stack.pop()
            if done:
                order.append(node)
            elif node not in seen:
                seen.add(node)
                stack.append((node, True))
                stack.extend((target, False) for target in snapshot[node].imports)
    groups = {}
    for root in reversed(order):
        queue = [root]
        while queue:
            node = queue.pop()
            if node not in groups:
                groups[node] = root
                queue.extend(reverse.get(node, ()))
    return groups


def _trail(node, parents):
    while node is not None:
        yield node
        node = parents[node]


def _dependencies(snapshot, modules, forbid, added):
    if not added:
        return
    reverse = _index(snapshot, 'imports')
    groups = _components(snapshot, reverse)
    reported = set()
    for source, target in sorted(added):
        group = groups[source]
        if group == groups[target] and group not in reported:
            reported.add(group)
            yield _issue('DEPENDENCY_CYCLE', source, snapshot[source].imports[target], [target])

    # Test each new edge as a bridge. An old path between the same endpoints must
    # not hide a new direct bypass or a new intermediate dependency.
    graph = {p: f.imports for p, f in snapshot.items()}
    for start, end in forbid:
        origins = [p for p in graph if start in modules[p]]
        destinations = [p for p in graph if end in modules[p]]
        forward = _walk(origins, graph)
        backward = _walk(destinations, reverse)
        reported = set()
        for left, right in sorted(added):
            if left not in forward or right not in backward:
                continue
            chain = list(reversed(list(_trail(left, forward)))) + list(_trail(right, backward))
            source = chain[0]
            if source in reported:
                continue
            reported.add(source)
            certain = (all(p.endswith('.py') for p in chain) and len(modules[source]) == 1
                       and len(modules[chain[-1]]) == 1)
            code = 'FORBIDDEN_DEPENDENCY' if certain else 'POSSIBLE_FORBIDDEN_DEPENDENCY'
            yield _issue(code, source, graph[source][chain[1]], chain[1:],
                         'block' if certain else 'gap')


def _decision_index(snapshot):
    groups = defaultdict(dict)
    thresholds = {}
    for path, facts in snapshot.items():
        for key, owners in facts.decisions.items():
            for owner, line in owners.items():
                site = path, owner
                groups[key][site] = line
                if isinstance(key, Threshold):
                    # Multiple thresholds in a function have no unique counterpart.
                    slot = site, key.shape
                    thresholds[slot] = None if slot in thresholds else key
    return groups, thresholds


def _go_decisions(added, sites):
    # Retain one warning per file, respecting package and receiver boundaries.
    if len(sites) < 2:
        return
    paths = sorted({p for p, _ in sites})
    first = {}
    for site in added:
        path, _ = site
        first[path] = min(first.get(path, sites[site]), sites[site])
    for path, line in first.items():
        yield _issue('DUPLICATE_DECISION', path, line, [p for p in paths[:11] if p != path][:10])


def _decision_hint(code, site, line, peers):
    related = sorted(peers.keys() - {site})[:10]
    row = _issue(code, site[0], line, [p for p, _ in related])
    row['relatedLines'] = [peers[s] for s in related]
    return row


def _decision_changes(old, new, changed):
    """Compare decision owners, not absolute lines. Never infer business identity."""
    before, old_keys = _decision_index(old)
    after, new_keys = _decision_index(new)
    # Look up surviving lines in the new snapshot once per old threshold, even
    # when several entries in the group move to different new values.
    survivors = {}
    for key, sites in after.items():
        previous = before.get(key, {})
        added = sorted(site for site in sites.keys() - previous.keys() if site[0] in changed)
        if not added:
            continue
        if added[0][0].endswith('.go'):
            yield from _go_decisions(added, sites)
            continue
        # An unrelated duplicate must not hide a split in a previous group.
        origins = {}
        for site in added:
            slot = (site, key.shape) if isinstance(key, Threshold) else None
            prior = old_keys.get(slot) if new_keys.get(slot) == key else None
            origins.setdefault(prior, site)
        duplicate = None
        for prior, site in origins.items():
            if prior is not None:
                if prior not in survivors:
                    retained = before[prior].keys() & after.get(prior, {}).keys()
                    survivors[prior] = {s: after[prior][s] for s in sorted(retained)[:10]}
                if survivors[prior]:
                    yield _decision_hint('DECISION_DIVERGENCE', site, sites[site], survivors[prior])
                    continue
                if sites.keys() <= before[prior].keys():
                    continue  # The same group moved together.
            if duplicate is None and len(sites) > 1:
                duplicate = site
        if duplicate is not None:
            yield _decision_hint('DUPLICATE_DECISION', duplicate, sites[duplicate], sites)


def _changes(old, new, modules, owners, affected, changed):
    writers = _index(new, 'writes')
    for path in sorted(affected):
        prior = old.get(path, Facts())
        facts = new.get(path, Facts())
        for code, line in (facts.gaps if path in new else prior.gaps).items():
            yield _issue(code, path, line, level='gap')
        if path in new and 'UNRESOLVED_IMPORT' not in facts.gaps:
            missing = []
            for removed in sorted(prior.imports.keys() - new.keys()):
                stem = removed.removesuffix('.py').removesuffix('/__init__')
                names = {stem, stem.removeprefix('src/')}
                if path not in changed or names & facts.import_names.keys():
                    missing.append(removed)
            if missing:
                yield _issue('UNRESOLVED_IMPORT', path, prior.imports[missing[0]], missing, 'gap')
        if len(modules[path]) > 1:
            yield _issue('AMBIGUOUS_MODULE', path, 1, level='gap')
        for key, sites in facts.writes.items():
            previous = Counter(scope for scope, _ in prior.writes.get(key, ()))
            current = Counter(scope for scope, _ in sites)
            added = current - previous
            if not added:
                continue
            receiver, field = key
            line = min(line for scope, line in sites if scope in added)
            if field in owners and owners[field] not in modules[path]:
                if path.endswith('.py'):
                    yield _issue('UNAUTHORIZED_WRITE', path, line, level='block')
                else:
                    yield _issue('POSSIBLE_UNAUTHORIZED_WRITE', path, line, level='gap')
            if receiver and current.keys() - previous.keys() and (len(writers[key]) > 1 or len(current) > 1):
                yield _issue('MULTIPLE_WRITERS', path, line, sorted(writers[key] - {path})[:10])
        for key, line in facts.mixed.items():
            if key not in prior.mixed:
                yield _issue('MIXED_RESPONSIBILITY', path, line)


def analyze(before, after, changed, policy, connections=(None, None), *, indexes=None):
    """Return sorted file-level deltas and conservative candidates for adjacent tests."""
    if indexes is None:
        indexes = [{p: extract(p, files) for p in sorted(files)} for files in (before, after)]
    old, new = indexes
    affected, witnesses = _impact(changed, old, new, connections)
    patterns = policy.get('modules', {})
    modules = {p: {name for name, globs in patterns.items() if any(fnmatchcase(p, g) for g in globs)}
               for p in old.keys() | new.keys() | affected}
    previous = {(p, dep) for p, f in old.items() for dep in f.imports}
    current = {(p, dep) for p, f in new.items() for dep in f.imports}
    added = current - previous
    findings = list(_changes(old, new, modules, policy.get('writers', {}), affected, changed))
    findings.extend(_decision_changes(old, new, changed))
    findings.extend(_dependencies(new, modules, policy.get('forbid', ()), added))
    writers = defaultdict(set)
    for p, facts in new.items():
        for _, field in facts.writes:
            writers[field].add(p)
    return {'findings': findings, 'affected': sorted(affected), 'impactLinks': witnesses,
            'modules': sorted({m for p in affected for m in modules[p]}),
            'addedEdges': [list(edge) for edge in sorted(added)],
            'removedEdges': [list(edge) for edge in sorted(previous - current)],
            'writers': {k: sorted(v) for k, v in sorted(writers.items())}}
