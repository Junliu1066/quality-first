"""Snapshot-local review leads. No project code, external parsers or business verdicts."""
import ast
from collections import Counter, defaultdict, deque
from pathlib import PurePosixPath
import re
import warnings

import architecture
import frontend
import integrity
import stacks
from symbols import Facts, JS, Threshold, _receiver


# Match identifier components in code, never comments or arbitrary string contents.
_TERMS = {
    'RECOVERY': {'recover', 'recovery', 'resume', 'retry', 'reopen', 'unblock', 'restore', 'probe', 'reconcile'},
    'TIME_BOUND': {'deadline', 'timeout', 'expires', 'expiry', 'ttl', 'cooldown', 'until', 'backoff', 'timer'},
    'FAILURE_GUARD': {'blocked', 'block', 'deny', 'denied', 'disabled', 'suspended', 'failed', 'failure', 'reject'},
}
_GAPS = {'PARSE_GAP': 'PARSE_FAILED', 'UNSUPPORTED_SOURCE': 'UNSUPPORTED_STACK'}
_MAX_LINKS = 2000


def _gap(result, snapshot, path, code):
    result['_limits'][snapshot][path].add(code)


def _record(result, snapshot, code, path, line, related, reason=None):
    # Preserve room for other kinds of evidence and for the other snapshot.
    counts = result['_counts']
    if counts[snapshot, code] >= 256 or counts[snapshot, code, path] >= 32:
        _gap(result, snapshot, path, 'ANALYSIS_LIMIT')
        return
    counts[snapshot, code] += 1
    counts[snapshot, code, path] += 1
    row = dict(snapshot=snapshot, code=code, path=path, line=line, related=related)
    if reason:
        row['recoveryReason'] = reason
    result['evidence'].append(row)


def _signal(signals, name, line, call=False, clear=False):
    parts = {p.lower() for p in re.split(r'[_$]|(?<=[a-z])(?=[A-Z])', name)}
    codes = set()
    if parts & {'label', 'message', 'title', 'text', 'caption'}:
        return codes
    if {'retry', 'at'} <= parts or name in ('setInterval', 'call_later', 'call_at'):
        codes.add('TIME_BOUND')
    for code, terms in _TERMS.items():
        if parts & terms and (call or code != 'RECOVERY'):
            codes.add('RECOVERY' if clear and code == 'FAILURE_GUARD' else code)
    signals.update((code, line) for code in codes)
    return codes


class _Recovery:
    """Private joins for one snapshot. Never export field names or scope identities."""
    def __init__(self):
        self.fields = defaultdict(list)
        self.scopes = defaultdict(set)
        self.reasons = {}

    def scheduled(self, path, line, callback):
        self.reasons[path, 'TIME_BOUND', line] = 'SCHEDULED_CALLBACK'
        self.reasons[path, 'RECOVERY', callback] = 'SCHEDULED_CALLBACK'

    def field(self, path, scope, line, key, role):
        receiver, field = key
        if not receiver:
            return
        if receiver == path or receiver.startswith(path + '.'):
            receiver = (receiver, scope[0])  # Separate self/cls by enclosing class.
        if role in ('condition', 'stop'):
            self.scopes[path, scope].add(('FAILURE_GUARD', line))
        self.fields['py', receiver, field].append((path, scope, line, role))

    def resolve(self, affected):
        for (path, _), rows in self.scopes.items():
            if {code for code, line in rows} >= {'FAILURE_GUARD', 'RECOVERY'}:
                for code, line in rows:
                    self.reasons.setdefault((path, code, line), 'GUARD_AND_CALL')
        for accesses in self.fields.values():
            rows = [row for row in accesses if row[0] in affected]
            readers = {(p, owner) for p, owner, _, role in rows if role in ('read', 'condition', 'stop')}
            writers = {(p, owner) for p, owner, _, role in rows if role in ('set', 'clear')}
            if not readers or not writers:
                continue
            shared = len(readers | writers) > 1
            if not shared and not any(role == 'stop' for _, _, _, role in rows):
                continue
            for path, _, line, role in rows:
                code = 'RECOVERY' if role == 'clear' else 'FAILURE_GUARD'
                self.reasons[path, code, line] = 'SHARED_GUARD' if shared else 'GUARD_READ_WRITE'
        return self.reasons


def _scoped_nodes(tree):
    """Use the same lexical owner names as symbols._python uses for writes."""
    pending = [(tree, '', (0, 0, 0), 'read')]
    while pending:
        node, owner, scope, role = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            owner += '.' + getattr(node, 'name', '<lambda>')
            scope = (node.lineno if isinstance(node, ast.ClassDef) else scope[0], node.lineno, node.col_offset)
            role = 'read'
        yield node, owner, scope, role
        for child in ast.iter_child_nodes(node):
            child_role = role
            if isinstance(node, ast.If) and child is node.test:
                exits = (ast.Return, ast.Raise, ast.Continue, ast.Break)
                child_role = 'stop' if any(isinstance(s, exits) for s in node.body) else 'condition'
            pending.append((child, owner, scope, child_role))


def _reader(fact, locations, key, owner, line, signals):
    locations[key] = min(line, locations.get(key, line))
    writes = fact.writes.get(key, ())
    if writes and any(writer != owner for writer, _ in writes):
        signals.add(('SHARED_STATE', line))


def _python(text, path, fact, signals, locations, recovery):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')  # Syntax diagnostics can contain candidate text.
        tree = ast.parse(text)
    cleared = set()
    for node, owner, scope, role in _scoped_nodes(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Constant):
            if node.value.value is False:
                cleared.update(node.targets if isinstance(node, ast.Assign) else [node.target])
        elif isinstance(node, ast.ExceptHandler):
            signals.add(('FAILURE_GUARD', node.lineno))
            recovery.scopes[path, scope].add(('FAILURE_GUARD', node.lineno))
        elif isinstance(node, ast.Call):
            name = getattr(node.func, 'id', '') or getattr(node.func, 'attr', '')
            codes = _signal(signals, name, node.lineno, True)
            if 'RECOVERY' in codes:
                recovery.scopes[path, scope].add(('RECOVERY', node.lineno))
            if name in ('call_later', 'call_at') and len(node.args) >= 2:
                callback = node.args[1]
                callback_name = getattr(callback, 'id', '') or getattr(callback, 'attr', '')
                if 'RECOVERY' in _signal(signals, callback_name, node.lineno, True):
                    recovery.scheduled(path, node.lineno, node.lineno)
            if name == 'get' and isinstance(node.func, ast.Attribute) and node.args:
                field = getattr(node.args[0], 'value', None)
                if isinstance(field, str) and field.isidentifier():
                    receiver = _receiver(node.func.value, path)
                    fact.access(receiver, field, False, node.lineno)
                    _reader(fact, locations, (receiver, field), owner, node.lineno, signals)
                    if 'FAILURE_GUARD' in _signal(signals, field, node.lineno):
                        recovery.field(path, scope, node.lineno, (receiver, field), role)
        elif isinstance(node, ast.keyword) and node.arg:
            _signal(signals, node.arg, node.lineno)
        elif isinstance(node, ast.Name):
            if 'FAILURE_GUARD' in _signal(signals, node.id, node.lineno, clear=node in cleared) and role != 'read':
                recovery.scopes[path, scope].add(('FAILURE_GUARD', node.lineno))
        elif isinstance(node, (ast.Attribute, ast.Subscript)):
            field = node.attr if isinstance(node, ast.Attribute) else getattr(node.slice, 'value', None)
            if isinstance(field, str) and field.isidentifier():
                codes = _signal(signals, field, node.lineno, clear=node in cleared)
                key = _receiver(node.value, path), field
                if isinstance(node.ctx, ast.Load):
                    _reader(fact, locations, key, owner, node.lineno, signals)
                if codes & {'FAILURE_GUARD', 'RECOVERY'} and not isinstance(node.ctx, ast.Del):
                    if isinstance(node.ctx, ast.Store):
                        role = 'clear' if node in cleared else 'set'
                    recovery.field(path, scope, node.lineno, key, role)
    return _implementation_candidate(PurePosixPath(path), tree)


def _implementation_candidate(file, tree):
    # Test scaffolding is ambiguous, not exempt: retain all its evidence.
    if file.name == 'conftest.py':
        return False
    if integrity._is_test(file):
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if node.name.startswith(('test_', 'Test', 'pytest_')) or node.name in (
                    'setUpModule', 'tearDownModule', 'setup_module', 'teardown_module'):
                continue
            decorators = (d.func if isinstance(d, ast.Call) else d for d in node.decorator_list)
            if not any(getattr(d, 'attr', None) == 'fixture' or getattr(d, 'id', None) == 'fixture'
                       for d in decorators):
                return True
        return False
    # A package marker or a re-export beside tests is not an implementation.
    return any(not isinstance(n, (ast.Import, ast.ImportFrom, ast.Pass)) and
               not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)) for n in tree.body)


def _web(text, path, fact, signals, locations, recovery):
    words, lines = frontend._tokens(text, 1)
    scopes = [-1]
    for i, line in enumerate(lines):
        name, op, arg, end, value, close = words[i:i + 6]
        if name == '{':
            scopes.append(i)
        elif name == '}' and len(scopes) > 1:
            scopes.pop()
        if not name.isidentifier():
            continue
        scope = scopes[-1]
        if name == 'catch':
            signals.add(('FAILURE_GUARD', line))
        clear = op == '=' and arg == 'false'
        codes = _signal(signals, name, line, op == '(' and words[i - 1] != 'function', clear)
        if 'RECOVERY' in codes and op == '(':
            recovery.scopes[path, scope].add(('RECOVERY', line))
        # Only join simple receivers. A dotted suffix alone cannot identify the object.
        if (words[i - 1] in ('.', '?.') and words[i - 2].isidentifier() and words[i - 3] not in ('.', '?.')
                and ('FAILURE_GUARD' in codes or (clear and 'RECOVERY' in codes))):
            receiver = words[i - 2]
            role = 'clear' if clear else 'set' if op == '=' else 'read'
            if words[i - 4:i - 2] == ['if', '('] and op == ')':
                recovery.scopes[path, scope].add(('FAILURE_GUARD', line))
                if arg in ('return', 'throw') or (arg == '{' and end in ('return', 'throw')):
                    role = 'stop'
            recovery.fields['web', path if receiver == 'this' else receiver, name].append((path, scope, line, role))
        if name in ('setTimeout', 'setInterval') and op == '(':
            if arg.isidentifier() and 'RECOVERY' in _signal(signals, arg, line, True) and end in (',', ')'):
                recovery.scheduled(path, line, line)
            elif (arg, end, value) == ('(', ')', '=>') and close.isidentifier() and words[i + 6] == '(':
                if 'RECOVERY' in _signal(signals, close, lines[i + 5], True):
                    recovery.scheduled(path, line, lines[i + 5])
        if op == '.' and arg in ('getItem', 'setItem', 'removeItem') and end == '(':
            literal = frontend._literal(value)
            if literal:
                fact.links.add(('storage:' + name + ':' + literal, 'read' if arg == 'getItem' else 'write', line))
            else:
                fact.gaps.setdefault('DYNAMIC_ACCESS', line)
        if op in ('.', '?.', '['):
            field = frontend._literal(arg) if op == '[' else arg
            following = value if op == '[' else end
            if following not in ('=', '++', '--', '+=', '-=', '*=', '/=', '%=', '|=', '&=', '^='):
                locations.setdefault((path if name == 'this' else name, field), line)
        if name == 'if' and op == '(' and arg.isidentifier() and end in ('<', '>'):
            if value == '=':
                end, value, close = end + '=', close, words[i + 6]
            if close == ')' and value.isascii() and value.isdecimal() and len(value) <= 15:
                key = Threshold(('web:' + arg, end, int), int(value))
                fact.decisions.setdefault(key, {})[''] = line


def _index(files):
    usable, skipped = {}, {}
    for path, data in files.items():
        if len(data) > 256 * 1024:
            skipped[path] = 'ANALYSIS_LIMIT'
        else:
            try:
                data.decode('utf-8-sig')
                if b'\0' in data:
                    raise UnicodeError
            except UnicodeError:
                skipped[path] = 'BINARY_OR_ENCODING'
            else:
                usable[path] = data
    facts = stacks.index(usable, {})  # No native tool handles.
    for path, gap in skipped.items():
        facts[path] = Facts(gaps={gap: 1})
    return facts


def _relations(files, facts, tests):
    """Build indices for one snapshot; never join readers across revisions."""
    signals, groups, imports = defaultdict(set), defaultdict(dict), defaultdict(dict)
    keys = defaultdict(set)
    recovery, candidates = _Recovery(), set()
    for path, fact in facts.items():
        for source, line in (fact.possible_imports | fact.imports).items():
            imports[source][path] = line
        locations = {}
        if 'PARSE_GAP' not in fact.gaps:
            hints = _Recovery() if path in tests else recovery
            if fact.engine == 'python-ast':
                candidate = _python(files[path].decode('utf-8-sig'), path, fact, signals[path], locations, hints)
                if candidate and path not in tests:
                    candidates.add(path)
            elif path.endswith(JS) and fact.engine == 'web-static':
                _web(files[path].decode('utf-8-sig'), path, fact, signals[path], locations, hints)
        for key in sorted(fact.reads | fact.writes.keys()):
            if not key[0]:
                continue
            writes = fact.writes.get(key, ())
            line = min((n for _, n in writes), default=None)
            owners = len({owner or (n if path.endswith(JS) else '') for owner, n in writes})
            identity = fact.engine, key
            groups[identity][path] = (owners, line, key in fact.reads, locations.get(key))
            keys[path].add(identity)
        for key, role, line in sorted(fact.links):
            if not key.startswith(('table:', 'path:', 'storage:')):
                continue
            count, first, read, reader = groups[key].get(path, (0, None, False, None))
            if role == 'write':
                count, first = 1, first or line
            else:
                read, reader = True, reader or line
            groups[key][path] = count, first, read, reader
            keys[path].add(key)
    return signals, groups, imports, keys, recovery, candidates


def _affected(facts, changed, tests, groups, imports, keys):
    # Expand groups once, not once per writer. Tests are consumers, not origins of production risk.
    if changed is None:
        return dict.fromkeys(facts, 'inventory')
    affected = dict.fromkeys(changed & facts.keys(), 'changed')
    queue = deque(sorted(affected))
    expanded = set()
    while queue:
        source = queue.popleft()
        neighbors = set(imports[source])
        if source not in tests:
            for key in keys[source] - expanded:
                expanded.add(key)
                if any(row[0] and p not in tests for p, row in groups[key].items()):
                    neighbors.update(groups[key])
        for neighbor in sorted(p for p in neighbors if p not in affected):
            affected[neighbor] = 'import' if neighbor in imports[source] else 'shared'
            queue.append(neighbor)
    return affected


def _analysis_gaps(fact):
    # A failed host parse also prevents embedded SQL extraction and engine selection.
    # Neither consequence shows dynamic access or an unsupported language.
    if fact.engine == 'none' and 'PARSE_GAP' in fact.gaps:
        yield 'PARSE_FAILED'
        return
    if fact.engine not in ('python-ast', 'none'):
        yield 'LEXICAL_ONLY'
    for gap in fact.gaps:
        if gap in ('ANALYSIS_LIMIT', 'BINARY_OR_ENCODING'):
            yield gap
        else:
            yield _GAPS.get(gap, 'DYNAMIC_REFERENCE')


def _signals(facts, affected, tests, signals, snapshot, result, reasons):
    for path in sorted(affected):
        for code in _analysis_gaps(facts[path]):
            _gap(result, snapshot, path, code)
        if path not in tests:
            for code, line in sorted(signals[path]):
                _record(result, snapshot, code, path, line, [], reasons.get((path, code, line)))


def _links(affected, tests, groups, imports, snapshot, result):
    links = result['links']
    limit = len(links) + _MAX_LINKS
    for source in sorted(affected):
        for consumer, line in imports[source].items():
            if len(links) >= limit:
                _gap(result, snapshot, source, 'ANALYSIS_LIMIT')
                break
            links.append(dict(source=source, consumer=consumer, kind='import', line=line, snapshot=snapshot))
    for members in groups.values():
        writers = [p for p, row in members.items() if row[0] and p in affected and p not in tests]
        if not writers:
            continue
        readers = [p for p, row in members.items() if row[2] and p not in tests]
        multiple = sum(members[p][0] for p in writers) > 1
        for source in writers:
            write_line = members[source][1]
            if multiple:
                peers = [p for p in writers[:11] if p != source][:10]
                _record(result, snapshot, 'MULTIPLE_WRITERS', source, write_line, peers)
            peers = [p for p in readers[:11] if p != source][:10]
            # A single read-modify-write (x = x + 1) is not shared ownership.
            if peers:
                _record(result, snapshot, 'SHARED_STATE', source, write_line, peers)
            if len(links) >= limit:
                _gap(result, snapshot, source, 'ANALYSIS_LIMIT')
                continue
            for consumer, (_, write, read, line) in members.items():
                if consumer != source:
                    if len(links) >= limit:
                        _gap(result, snapshot, source, 'ANALYSIS_LIMIT')
                        break
                    links.append(dict(source=source, consumer=consumer, kind='shared',
                                      line=line if read else write, snapshot=snapshot))


def _test_only(name, data):
    file = PurePosixPath(name)
    if not integrity._is_test(file):
        return False
    # A discovery prefix or directory alone must not hide production code.
    # Also support bare test scripts explicitly named inside test directories.
    if (file.suffix == '.py' and file.stem.startswith('test_') and {'test', 'tests'} & set(file.parts[:-1])
            and len(data) <= 256 * 1024 and not re.search(rb'\b(?:def|class)\b', data)):
        return True
    return integrity.business_exempt(file, data)


def _snapshot(files, facts, snapshot, changed, result):
    tests = {p for p in facts if _test_only(p, files[p])}
    production = {p: f for p, f in facts.items() if p not in tests}
    signals, groups, imports, keys, recovery, candidates = _relations(files, facts, tests)
    affected = _affected(facts, changed, tests, groups, imports, keys)
    _signals(facts, affected, tests, signals, snapshot, result, recovery.resolve(affected))
    _links(affected, tests, groups, imports, snapshot, result)
    # Only production imports can establish a production cycle.
    graph = {p: Facts(imports={q: n for q, n in f.imports.items() if q in production and q in affected})
             for p, f in production.items() if p in affected}
    edges = {(p, q) for p, f in graph.items() for q in f.imports}
    for issue in architecture._dependencies(graph, {}, (), edges):
        _record(result, snapshot, issue['code'], issue['path'], issue['line'], issue['related'])
    result['affected'].update(affected)
    return production, affected, candidates


def collect(before: dict | None, after: dict, changed: set[str]) -> dict:
    """Return bounded, source-free hints. None is an inventory, not an empty base."""
    limits = {side: defaultdict(set) for side in ('base', 'current')}
    result = dict(affected=set(), evidence=[], links=[], views={}, _counts=Counter(), _limits=limits)
    old = _index(before) if before is not None else {}
    new = _index(after)
    prior = {}
    if before is not None:
        prior, reached, candidates = _snapshot(before, old, 'base', changed, result)
        result['views']['base'] = _view(old, prior, candidates, reached, limits['base'])
    current, affected, candidates = _snapshot(after, new, 'current', changed if before is not None else None, result)
    # Absolute Python imports may look external after their local provider disappears.
    for path in result['affected'] & old.keys() & new.keys():
        if new[path].gaps and path not in affected:
            _gap(result, 'current', path, 'DYNAMIC_REFERENCE')
        for source in old[path].imports:
            if source not in new and source.endswith('.py'):
                stem = source[:-3].removesuffix('/__init__')
                if {stem, stem.removeprefix('src/')} & new[path].import_names.keys():
                    _gap(result, 'current', path, 'DYNAMIC_REFERENCE')
    # A decision peer is evidence, not a new seed for the same comparison.
    peers = set()
    for issue in architecture._decision_changes(prior, current, affected):
        result['affected'].update(issue['related'])
        peers.update(issue['related'])
        _record(result, 'current', issue['code'], issue['path'], issue['line'], issue['related'])
    for path in (peers | limits['current'].keys()) - affected.keys():
        affected[path] = 'decision' if path in peers else 'prior-impact'
        for code in _analysis_gaps(new[path]):
            _gap(result, 'current', path, code)
    result['views']['current'] = _view(new, current, candidates, affected, limits['current'])
    if before is None:
        result['inventory'] = result['views']['current']['inventory']
    result['coverage'] = stacks.coverage(result['affected'], old, new)
    result['gaps'] = sorted({code for side in limits.values() for gaps in side.values() for code in gaps})
    result['gapFiles'] = sorted(limits['base'].keys() | limits['current'].keys())
    del result['_counts'], result['_limits']
    return result


def _view(facts, production, candidates, reached, limits):
    """Count the indexed snapshot once. Only identify objects in the requested review scope."""
    analyzed = {p for p, f in facts.items() if f.engine != 'none' and 'PARSE_GAP' not in f.gaps}
    tests = analyzed - production.keys()
    inventory = dict(discovered=len(facts), analyzed=len(analyzed), testsOnly=len(tests), candidates=len(candidates),
                     unknown=len(facts) - len(tests) - len(candidates))
    objects = []
    for path in sorted(reached):
        role = 'candidate' if path in candidates else 'testsOnly' if path in tests else 'unknown'
        objects.append(dict(path=path, role=role, engine=facts[path].engine, analyzed=path in analyzed,
                            via=reached[path], gaps=sorted(limits.get(path, ()))))
    return dict(inventory=inventory, objects=objects)
