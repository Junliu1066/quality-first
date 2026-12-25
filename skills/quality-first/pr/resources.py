"""Static local load sites. Never resolve a path on the host or run a package."""
from collections import defaultdict, deque
import posixpath
import re

import frontend
import symbols


_MAX_BYTES = 256 * 1024
_MAX_LINKS = 8192
_NODE = {'spawn', 'spawnSync', 'execFile', 'execFileSync'}
_READ = {'readFile', 'readFileSync', 'createReadStream', 'openAsBlob'}


def _safe(path):
    return (isinstance(path, str) and path not in ('.', '..') and not path.startswith(('/', '../'))
            and re.fullmatch(r'[\w ./+@-]{1,240}', path) and posixpath.normpath(path) == path)


def _target(consumer, raw, root=False):
    if not raw or raw.startswith('/'):
        return None
    path = posixpath.normpath(posixpath.join('' if root else posixpath.dirname(consumer), raw))
    return path if _safe(path) else None


def _argument(words, i, consumer, root, *, standalone=False):
    if i < 0 or i >= len(words) - 1:
        return None
    if words[i:i + 3] == ['new', 'URL', '(']:
        if words[i + 4:i + 11] != [',', 'import', '.', 'meta', '.', 'url', ')']:
            return None
        if not standalone and words[i + 11] not in (')', ',', ']'):
            return None
        raw = re.split('[?#]', frontend._literal(words[i + 3]), maxsplit=1)[0]
        return _target(consumer, raw)
    if words[i:i + 2] == ['path', '.']:
        i += 2
    if i + 2 < len(words) and words[i] in ('join', 'resolve') and words[i + 1:i + 3] == ['(', '__dirname']:
        parts = []
        i += 3
        while words[i] == ',':
            part = frontend._literal(words[i + 1])
            if not part or part.startswith('/'):
                return None
            parts.append(part)
            i += 2
        if words[i] == ')' and words[i + 1] in (')', ',', ']'):
            return _target(consumer, '/'.join(parts))
        return None
    if i + 1 < len(words) and words[i + 1] in (')', ',', ']'):
        return _target(consumer, frontend._literal(words[i]), root)
    return None


def _switch(condition):
    """Only permit optional cuts behind a simple feature flag, not arbitrary expressions."""
    if len(condition) >= 3 and condition[-2] in ('===', '==') and frontend._literal(condition[-1]):
        condition = condition[:-2]
    return (len(condition) % 2 == 1 and condition[0] not in {'true', 'false', 'null', 'undefined', 'this'}
            and all(k.isidentifier() for k in condition[::2]) and all(k == '.' for k in condition[1::2]))


def _read_bindings(words):
    """Bounded local evidence only. Ambiguous names don't establish consumption."""
    reads = {}
    declarations = defaultdict(list)
    for i, name in enumerate(words[:-6]):
        if name in ('var', 'let', 'const'):
            declarations[words[i + 1]].append(i)
        if name in _READ and words[i + 1] == '(' and words[i + 3] in (')', ','):
            reads[words[i + 2]] = i
    result = {}
    for name, sites in declarations.items():
        i = sites[0]
        if len(sites) != 1 or words[i] != 'const' or words[i + 2] != '=' or reads.get(name, -1) <= i:
            continue
        start = i + 3
        wrapped = words[start:start + 2] == ['fileURLToPath', '(']
        if wrapped:
            start += 2
        if words[start:start + 3] == ['new', 'URL', '(']:
            result[start + 1] = wrapped
    return result


def _binding_end(words, lines, close, wrapped):
    if wrapped:
        close += 1
        if words[close] != ')':
            return False
    following = words[close + 1]
    if following in (';', ',', '', '}'):
        return True
    # ASI before a fresh statement, not before +, [, (, ., ?. or a tagged template.
    return (lines[close + 1] > lines[close] and following.isidentifier()
            and following not in ('in', 'instanceof', 'as', 'satisfies'))


def _sites(consumer, files, package):
    data = files[consumer]
    if len(data) > _MAX_BYTES:
        yield 'limit', None, 1
        return
    try:
        words, lines = frontend._tokens(data.decode('utf-8-sig'), 1)
    except UnicodeError:
        yield 'unknown', None, 1
        return
    # Only brace-delimited if bodies qualify for an externally declared optional cut.
    parens, braces = [], []
    bindings = _read_bindings(words) if 'URL' in words else {}
    guarded = False
    for i, line in enumerate(lines):
        name, op, arg, end = words[i:i + 4]
        if name == '(':
            parens.append(i if words[i - 1] == 'if' else None)
        elif name == ')' and parens:
            start = parens.pop()
            guarded = start is not None and op == '{' and i - start < 32 and _switch(words[start + 1:i])
        elif name == '{':
            braces.append(guarded or bool(braces and braces[-1]))
            guarded = False
        elif name == '}' and braces:
            braces.pop()
        if name in ('require', 'import', 'from') and words[i - 1] not in ('.', '?.'):
            if name == 'import' and op == '.':
                continue
            spec = frontend._literal(arg if op == '(' else op)
            if op == '(' and (not spec or end not in (')', ',')):
                yield 'unknown', None, line
            elif spec.startswith(('./', '../')):
                target = _target(consumer, spec)
                if target and not package:
                    target = symbols._js_target(consumer, spec, files) or target
                kind = 'conditional' if op == '(' and braces and braces[-1] else 'import'
                yield kind, target, line
            elif package and spec and not spec.startswith('node:'):
                yield 'unknown', None, line
            continue
        if op != '(':
            continue
        if name == 'URL' and words[i - 1] == 'new':
            if words[i - 3] in ('Worker', 'SharedWorker', 'fork') and words[i - 2] == '(':
                continue
            # URL construction alone is usually a network route, not a package dependency.
            # Keep module-relative URLs, including computed operands we cannot resolve.
            if any(words[j:j + 6] == [',', 'import', '.', 'meta', '.', 'url']
                   for j in range(i + 3, min(len(lines), i + 40))
                   if ';' not in words[i + 3:j] and 'URL' not in words[i + 3:j]):
                if not re.match(r'^(?:https?:|//|data:)', frontend._literal(arg), re.I):
                    direct = words[i - 3] in _READ and words[i - 2] == '('
                    kind = 'read' if direct or i in bindings else 'url'
                    target = _argument(words, i - 1, consumer, False, standalone=not direct)
                    if target and i in bindings and not _binding_end(words, lines, i + 9, bindings[i]):
                        target = None
                    yield kind, target, line
        elif name in ('Worker', 'SharedWorker') and words[i - 1] == 'new':
            yield 'worker', _argument(words, i + 2, consumer, False), line
        elif name == 'fork':
            yield 'script', _argument(words, i + 2, consumer, True), line
        elif name in _NODE:
            start = i + 2
            if words[start:start + 3] == ['process', '.', 'execPath']:
                start += 3
            elif frontend._literal(arg) in ('node', 'nodejs'):
                start += 1
            else:
                continue
            if words[start:start + 2] == [',', '[']:
                yield 'script', _argument(words, start + 2, consumer, True), line
            else:
                yield 'unknown', None, line


def _gap(reason, consumer, line, target=None):
    item = dict(code='RUNTIME_RESOURCE_' + reason, level='gap', path=consumer, line=line, snapshot='candidate')
    if target:
        item['related'] = [target]
    return item


def scan(files, snapshot, entries=None, optional=(), *, prior=None):
    """Walk forward only for package queries. PR impact instead uses the reverse index."""
    package = entries is not None
    pending = deque(sorted(entries if package else files))
    seen, links, findings = set(), [], []
    reverse = defaultdict(list)
    while pending:
        consumer = pending.popleft()
        if consumer in seen:
            continue
        seen.add(consumer)
        if consumer not in files:
            findings.append(_gap('MISSING', consumer, 1))
            continue
        if not consumer.endswith(symbols.JS):
            continue
        for kind, target, line in _sites(consumer, files, package):
            if len(links) + len(findings) >= _MAX_LINKS:
                findings.append(_gap('LIMIT', consumer, line))
                return links, findings, reverse, seen
            if not target:
                findings.append(_gap('LIMIT' if kind == 'limit' else 'UNKNOWN', consumer, line))
                continue
            links.append(dict(snapshot=snapshot, source=target, consumer=consumer, kind=kind, line=line))
            reverse[target].append((consumer, kind, line))
            if kind == 'conditional' and target in optional:
                continue
            if target not in files:
                # Merely spelling a URL can select an output location or a path
                # to reject. Keep its reverse link. A removed asset, a direct
                # read or an explicit minimum-package inventory is stronger.
                if kind == 'url' and not package and (prior is None or target not in prior):
                    continue
                findings.append(_gap('MISSING', consumer, line, target))
            elif package:
                pending.append(target)
    return links, findings, reverse, seen


def slice_package(files, entries, *, optional=()):
    """Inspect an exported JS package from trusted roots. No candidate-supplied exemptions."""
    if (not isinstance(entries, (list, tuple, set)) or not entries or not isinstance(optional, (list, tuple, set))
            or not all(_safe(p) for p in (*entries, *optional))):
        raise ValueError('INVALID_RUNTIME_ROOT')
    links, findings, _, required = scan(files, 'candidate', entries, set(optional))
    return dict(required=sorted(required), runtimeLinks=links, findings=findings, authorized=False, complete=False)
