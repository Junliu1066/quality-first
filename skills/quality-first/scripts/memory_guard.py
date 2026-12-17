"""Guard local learning boundaries. This is not an authorization mechanism."""
from memory_store import rows


def guard(db, scope, harness, cases, root):
    if db is None:
        return None
    module, source = scope.split('/', 1)
    # Reconstruct from the original observations, not the latest proposed run.
    bindings = db.execute("SELECT module, harness FROM events WHERE kind='test' "
                          "AND id IN (SELECT min(id) FROM events WHERE kind='test' GROUP BY module)")
    reasons = []
    for entry in bindings:
        owner, path = entry['module'].split('/', 1)
        if scope == entry['module']:
            if harness != entry['harness']:
                reasons.append('HARNESS_CHANGED')
        elif owner == module or source == path or ((root / path).exists() and (root / path).samefile(root / source)):
            reasons.append('SCOPE_CONFLICT')
    tested = {f'{group}:{case}' for group, names in cases.items() for case in names}
    previous = [r for r in rows(db, scope) if r['kind'] == 'test']
    missing = sorted(r['topic'] for r in previous if r['topic'] not in tested)
    if missing:
        reasons.append('MISSING_CASES')
    if not reasons:
        return None
    return {'status': 'UNVERIFIED', 'reasons': sorted(set(reasons)), 'events': [],
            'missingHistoricalCases': missing,
            'unresolved': [r['topic'] for r in previous if r['state'] in ('FAILED', 'REOPENED')]}
