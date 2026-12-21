"""Snapshot-local lexical hints. Never promote a spelling match to a dependency."""
from collections import defaultdict, deque
from dataclasses import dataclass, field
import re


_LANG = {'java': 'java', 'kt': 'kotlin', 'kts': 'kotlin', 'swift': 'swift'}
_TYPES = {'class', 'struct', 'object', 'record', 'enum', 'interface', 'protocol', 'typealias', 'actor'}
_LEXEME = re.compile(r'''//[^\n]*|/\*.*?(?:\*/|\Z)|""".*?(?:"""|\Z)|"(?:\\.|[^"\\])*+"?|
                       '(?:\\.|[^'\\])*+'?|[\w$]+|\S''', re.S | re.X)


@dataclass
class _Unit:
    language: str
    package: str = ''
    declarations: set = field(default_factory=set)
    aliases: dict = field(default_factory=dict)
    wildcards: set = field(default_factory=set)
    references: dict = field(default_factory=dict)
    receivers: dict = field(default_factory=dict)
    extensions: set = field(default_factory=set)
    calls: dict = field(default_factory=dict)


def _tokens(data):
    if len(data) > 256 * 1024:
        raise ValueError('PARSE_GAP')
    text = data.decode('utf-8-sig')
    line, start = 1, 0
    words = []
    for match in _LEXEME.finditer(text):
        word = match.group()
        if word.startswith(('//', '/*', '"', "'")):
            continue
        line += text.count('\n', start, match.start())
        start = match.start()
        if len(words) >= 65536 or len(word) > 256:
            raise ValueError('PARSE_GAP')
        words.append((word, line))
    return words + [('', line)] * 3


def _swift_module(path):
    parts = path.split('/')[:-1]
    for i, part in enumerate(parts[:-1]):
        if part in ('Sources', 'Tests'):
            return parts[i + 1]
    return ''  # A directory by itself is not a Swift module boundary.


def _scan(path, language, data):
    unit = _Unit(language)
    if language == 'swift':
        unit.package = _swift_module(path)
    words = _tokens(data)
    extension = None
    depth = i = 0
    while i < len(words) - 3:
        word, line = words[i]
        i += 1
        if word in ('{', '}'):
            depth += 1 if word == '{' else -1
            if not depth:
                extension = None
            continue
        if not word.isidentifier():
            continue
        if language == 'swift' and word == 'extension' and not depth:
            extension = words[i][0]
            continue
        binding = words[i][0] == ':' or (words[i][0] == '=' and words[i - 2][0] in ('var', 'val', 'let'))
        if language != 'java' and binding and words[i + 1][0].isidentifier():
            receiver = words[i + 1][0]
            if unit.receivers.setdefault(word, receiver) != receiver:
                unit.receivers[word] = None  # No scope proof for shadowed bindings.
            continue
        directive = word in ('package', 'import') and not depth
        if directive:
            if word == 'import' and words[i][0] in _TYPES | {'func', 'static', 'var', 'let'}:
                i += 1
            name = words[i][0]
            i += 1
        elif word in _TYPES or word in ('fun', 'func'):
            name = words[i][0]
            if name.isidentifier():
                if word == 'fun' and not depth and words[i + 1][0] == '.':
                    unit.extensions.add((name, words[i + 2][0]))
                    unit.references.setdefault((False, (name,)), line)
                    i += 2
                elif word == 'func' and extension and depth == 1:
                    unit.extensions.add((extension, name))
                elif not depth:
                    unit.declarations.add(name)
                i += 1
            continue
        else:
            name = word
        # Consume each qualified chain once, including unresolved or malformed input.
        parts = [name]
        while words[i][0] == '.' and (words[i + 1][0].isidentifier() or words[i + 1][0] == '*'):
            parts.append(words[i + 1][0])
            i += 2
            if len(parts) > 32:
                raise ValueError('PARSE_GAP')
        if directive:
            if word == 'package':
                unit.package = '.'.join(parts)
            elif language == 'swift' and len(parts) == 1:
                unit.wildcards.add(name)
            elif parts[-1] == '*':
                unit.wildcards.add('.'.join(parts[:-1]))
                unit.references.setdefault((True, tuple(parts[:-1])), line)
            else:
                alias = parts[-1]
                if words[i][0] == 'as':
                    alias = words[i + 1][0]
                    i += 2
                unit.aliases[alias] = tuple(parts)
                unit.references.setdefault((True, tuple(parts)), line)
        else:
            if len(parts) == 2 and words[i][0] == '(':
                unit.calls.setdefault(tuple(parts), line)
            if name not in unit.receivers:
                unit.references.setdefault((False, tuple(parts)), line)
    if len(unit.wildcards) > 64:
        raise ValueError('PARSE_GAP')
    return unit


def _qualified(index, parts):
    # A static import may end in a member rather than the declaring type.
    for end in range(len(parts), 1, -1):
        targets = index.get(('.'.join(parts[:end - 1]), parts[end - 1]))
        if targets:
            return targets
    return ()


def _resolve(unit, index, explicit, parts):
    if explicit:
        return _qualified(index, parts)
    head = parts[0]
    if head in unit.aliases:
        return _qualified(index, unit.aliases[head])
    if len(parts) > 1:
        qualified = _qualified(index, parts)
        if qualified:
            return qualified
    local = index.get((unit.package, head))
    if local:
        return local
    targets = set()
    for package in unit.wildcards:
        targets.update(index.get((package, head), ()))
        if len(targets) > 2048:
            raise ValueError('RELATION_LIMIT')
    return targets


def _references(unit, index):
    for (explicit, parts), line in unit.references.items():
        yield line, _resolve(unit, index, explicit, parts)
    for (receiver, method), line in unit.calls.items():
        owner = unit.receivers.get(receiver, receiver)
        if owner:
            yield line, index.get((unit.package, owner, method), ())


def enrich(files, facts):
    units, indexes = {}, defaultdict(lambda: defaultdict(set))
    remaining = 262144  # Bound retained names and total expansion, not just unique edges.
    for path, fact in facts.items():
        language = _LANG.get(path.rpartition('.')[2].lower())
        if not language:
            continue
        fact.gaps.setdefault('UNSUPPORTED_SOURCE', 1)
        fact.engine = language + '-lexical'
        try:
            unit = _scan(path, language, files[path])
        except ValueError:
            fact.gaps.setdefault('PARSE_GAP', 1)
            continue
        size = len(unit.references) + len(unit.declarations) + len(unit.receivers) + len(unit.extensions)
        if size > remaining:
            fact.gaps.setdefault('PARSE_GAP', 1)
            continue
        remaining -= size
        index = indexes[language == 'swift']  # Java and Kotlin share package names.
        for name in unit.declarations:
            index[unit.package, name].add(path)
        for owner, method in unit.extensions:
            index[unit.package, owner, method].add(path)
        units[path] = unit

    for path, unit in units.items():
        fact = facts[path]
        index = indexes[unit.language == 'swift']
        budget = 65536
        for line, targets in _references(unit, index):
            budget -= len(targets) + 1
            if budget < 0 or remaining < len(targets):
                fact.gaps.setdefault('PARSE_GAP', line)
                break
            remaining -= len(targets)
            if len(targets) > 1:
                fact.gaps.setdefault('AMBIGUOUS_IMPORT', line)
            for target in targets:
                if target != path:
                    fact.possible_imports.setdefault(target, line)
                    if len(fact.possible_imports) > 2048:
                        raise ValueError('RELATION_LIMIT')


def context(snapshot, seeds):
    """Follow each direction independently, never turning at a shared dependency."""
    upstream, downstream = defaultdict(dict), defaultdict(dict)
    for consumer, fact in snapshot.items():
        for kind, edges in (('possible-import', fact.possible_imports), ('import', fact.imports)):
            for source, line in edges.items():
                if source in snapshot and source != consumer:
                    edge = (source, consumer, line, kind)
                    upstream[consumer][source] = downstream[source][consumer] = edge
    roots = set(seeds) & snapshot.keys()
    result = set()
    for graph in (upstream, downstream):
        seen = roots.copy()
        queue = deque(roots)
        while queue:
            for neighbor, edge in graph.get(queue.popleft(), {}).items():
                result.add(edge)
                if len(result) > 2048:
                    raise ValueError('RELATION_LIMIT')
                if neighbor not in seen:
                    seen.add(neighbor)
                    queue.append(neighbor)
    return [dict(source=a, consumer=b, line=line, kind=kind) for a, b, line, kind in sorted(result)]
