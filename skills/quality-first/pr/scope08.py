"""Bind changed sites to externally pinned rules, never infer execution from a file name."""
import ast
from collections import defaultdict
from difflib import SequenceMatcher
import hashlib
import io
import json
import os
import re
import tokenize

from boundary import load, require
from contract import identifier
from privacy import classify


MAX_SITES = 4096


def _digest(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(data.encode()).hexdigest()


def expected_digest(plan, rule, item):
    # Pin the mapping too: adding a second function to a passing rule needs a new review.
    return _digest(dict(id=item['id'], sites=sorted(item['sites']), rule=rule,
                        schema=plan['schema'], observer=plan['observer']))


def _python_parts(raw):
    """Partition physical lines once; retain duplicate names, class scopes and nested definitions."""
    lines = raw.splitlines(keepends=True)
    encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
    if encoding not in ('utf-8', 'utf-8-sig', 'ascii'):
        raise ValueError('UNSUPPORTED_ENCODING')
    compile(raw, '<scope>', 'exec', dont_inherit=True)
    tree = ast.parse(raw)
    owners = [None] * len(lines)
    markers = {}
    parts = {}
    names = defaultdict(int)

    def visit(node, parent):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = parent + node.name
            names[name] += 1
            key = (name, names[name])
            first = min([node.lineno] + [d.lineno for d in node.decorator_list])
            if parent:
                markers[first] = (owners[first - 1], key)
            parts[key] = [first, node.end_lineno]
            owners[first - 1:node.end_lineno] = [key] * (node.end_lineno - first + 1)
            parent = f'{name}#{names[name]}.'
        for child in ast.iter_child_nodes(node):
            visit(child, parent)
    visit(tree, '')
    chunks = defaultdict(list)
    for index, (owner, line) in enumerate(zip(owners, lines), 1):
        if index in markers:
            parent, child = markers[index]
            chunks[parent].append(child)
        if owner is None:
            owner = ('', index)
            parts[owner] = [index, index]
        chunks[owner].append(line)
    return {k: (parts[k], v) for k, v in chunks.items()}


def _changes(path, old, new):
    left, right = old.splitlines(keepends=True), new.splitlines(keepends=True)
    if max(len(left), len(right)) > 20000 or max(len(old), len(new)) > 262144:
        yield 'hunk', None, [1, len(left)] if left else [], [1, len(right)] if right else []
        return
    if path.endswith('.py'):
        try:
            a, b = _python_parts(old), _python_parts(new)
        except (UnicodeError, SyntaxError, ValueError, RecursionError, OverflowError):
            pass
        else:
            # Compare relative order of surviving definitions, not absolute line shifts.
            common = {key for key in a.keys() & b.keys() if key[0]}
            old_order = [key for key in a if key in common]
            new_order = [key for key in b if key in common]
            moved = {key for key, other in zip(old_order, new_order, strict=True) if key != other}
            for key in sorted(a.keys() | b.keys()):
                prev, x = a.get(key, ([], None))
                curr, y = b.get(key, ([], None))
                if x == y and key not in moved:
                    continue
                name = key[0].replace('#1.', '.') or None
                kind = 'deleted' if not curr else 'module' if not name else 'definition'
                yield kind, name, prev, curr
            return
    # Unparsed changes can be investigated but cannot close a verification obligation.
    if len(left) * len(right) > 4_000_000:
        yield 'hunk', None, [1, len(left)] if left else [], [1, len(right)] if right else []
        return
    for op, i, j, k, end in SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        if op != 'equal':
            yield 'hunk', None, [i + 1, j] if j > i else [], [k + 1, end] if end > k else []


def inventory(pair):
    before, after = pair['before'], pair['after']
    if after is None or not pair.get('tree'):
        raise ValueError('SCOPE_UNAVAILABLE')
    rows = []
    for path in sorted(before.keys() | after.keys()):
        mode = path in pair.get('modeChanges', ())
        if before.get(path) == after.get(path) and not mode:
            continue
        old, new = before.get(path, b''), after.get(path, b'')
        stamps = [hashlib.sha256(raw).hexdigest() for raw in (old, new)]
        changes = list(_changes(path, old, new))
        if not changes or mode:
            changes.append(('hunk', None, [], []))
        for kind, name, prev, curr in changes:
            if len(rows) >= MAX_SITES:
                raise ValueError('SCOPE_LIMIT')
            key = [pair['base'], pair['tree'], path, kind, name, prev, curr, stamps]
            rows.append(dict(siteId=_digest(key), path=path, symbol=name, oldRange=prev, range=curr,
                             kind=kind, unresolved=kind in ('deleted', 'hunk')))
    return rows


def _records(rows, fields):
    require(isinstance(rows, list) and len(rows) <= 64)
    indexed = {}
    for row in rows:
        require(isinstance(row, dict) and row.keys() == fields)
        identifier(row['rule'])
        identifier(row['basis'])
        require(row['rule'] not in indexed and isinstance(row['expectedDigest'], str)
                and re.fullmatch('[0-9a-f]{64}', row['expectedDigest']))
        indexed[row['rule']] = row
    return indexed


def read(args, roots, tree):
    paths = (args.scope_plan, args.basis_index)
    try:
        for p in paths:
            absolute = p.resolve(strict=True)
            require(not p.is_symlink() and absolute.is_file() and absolute.stat().st_nlink == 1)
            require(not any(absolute.is_relative_to(root) for root in roots))
        require(not paths[0].samefile(paths[1]))
        plan, stamp = load(paths[0])
        index, source = load(paths[1])
        require(isinstance(plan, dict) and plan.keys() == {'tree', 'items'})
        require(isinstance(index, dict) and index.keys() == {'records'})
        common = {'rule', 'basis', 'expectedDigest'}
        records = _records(index['records'], common)
        items = _records(plan['items'], common | {'id', 'sites'})
        require(items and isinstance(plan['tree'], str))
        for item in items.values():
            identifier(item['id'])
            ids = item['sites']
            require(isinstance(ids, list) and 0 < len(ids) <= MAX_SITES)
            require(all(isinstance(k, str) and re.fullmatch('[0-9a-f]{64}', k) for k in ids))
            require(len(set(ids)) == len(ids))
        require(len({r['id'] for r in items.values()}) == len(items))
    except (OSError, ValueError, TypeError, RecursionError, OverflowError) as exc:
        raise ValueError('INVALID_SCOPE') from exc
    if plan['tree'] != tree:
        raise ValueError('STALE_SCOPE_PLAN')
    # Set by the trusted reviewer/CI outside the model's execution boundary, never by a plan.
    pinned = os.environ.get('QF_TRUSTED_BASIS_SHA256') == source
    return items, records if pinned else {}, _digest([stamp, source, pinned])


def prepare(scope, bundle, sites):
    items, records, _ = scope
    plan = bundle[0] if bundle else {'rules': []}
    verified_mapping = set()
    known = {s['siteId']: s for s in sites}
    for rule in plan['rules']:
        key = rule['id']
        item = items.get(key)
        record = records.get(key)
        if not item or not record or item['basis'] != rule['basis'] or record['basis'] != rule['basis']:
            continue
        if not (expected_digest(plan, rule, item) == record['expectedDigest'] == item['expectedDigest']):
            continue
        if all(k in known and known[k]['path'] in rule['covers'] for k in item['sites']):
            verified_mapping.add(key)
    if items.keys() != records.keys() or items.keys() != {r['id'] for r in plan['rules']}:
        return set()
    return verified_mapping


def expected_targets(scope, bundle):
    """Project a canonical target vector; no independent scalar contract => no strict pass."""
    if not scope or not bundle:
        return {}
    result = {}
    for rule in bundle[0]['rules']:
        item = scope[0].get(rule['id'])
        if not item:
            return {}
        values = []
        for name, case in sorted(rule['cases'].items()):
            if case['role'] != 'target':
                continue
            for step in case['steps']:
                for channel, fields in sorted(step.get('fault', {}).items()):
                    values.extend(step['expect'][channel][key] for key in sorted(fields))
        result[item['id']] = values
    return result


def direct_targets(scope, trusted, sites):
    # One intervention cannot establish several independent causal claims.
    by_id = {s['siteId']: s for s in sites if not s['unresolved']}
    return {k: by_id[item['sites'][0]] for k, item in scope[0].items()
            if k in trusted and len(item['sites']) == 1 and item['sites'][0] in by_id}


def assess(scope, trusted, sites, result):
    rows = {r['id']: r for r in result.get('business', {}).get('rules', [])}
    states = dict(verified=[], violated=[], unresolved=[])
    eligible = {s['siteId'] for s in sites if not s['unresolved']}
    mapped = set()
    for key, item in scope[0].items():
        state = 'unresolved'
        if key in trusted:
            observed = rows[key]['state']
            if observed == 'violated':
                state = 'violated'
            elif observed == 'verified' and eligible.issuperset(item['sites']):
                rounds = rows[key]['rounds']
                if len(rounds) == 3 and all(r.get('direct') and r['complete'] for r in rounds):
                    state = 'verified'
                else:
                    rows[key]['gaps'].append('SITE_NOT_PROVEN')
                    result['findings'].append(dict(code='SITE_NOT_PROVEN', rule=key, level='gap'))
            mapped.update(item['sites'])
        states[state].append(item['id'])
    missing = [s['siteId'] for s in sites if s['siteId'] not in mapped]
    if missing or states['unresolved']:
        result['findings'].append(dict(code='BEHAVIOR_SCOPE_UNRESOLVED', level='gap'))
    overall = 'unresolved' if missing or states['unresolved'] else 'verified'
    if states['violated']:
        overall = 'violated'
    result['scopeAssessment'] = dict(states, unmappedSites=missing, overall=overall)


def redact(result, path, stale):
    for site in result.get('sites', []):
        rendered = path(site['path'])
        if rendered != site['path'] or site['symbol'] and classify(site['symbol']):
            site['symbol'] = None
        site['path'] = rendered
    scope = result.get('scopeAssessment')
    if scope and stale:
        scope['unresolved'].extend(scope['verified'] + scope['violated'])
        scope.update(verified=[], violated=[], overall='unresolved')
