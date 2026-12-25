"""Extract local dependency and state hints without importing repository code."""
import ast
from dataclasses import dataclass, field
import posixpath as path
import re
import warnings


JS = ('.js', '.jsx', '.ts', '.tsx', '.mjs', '.cjs', '.mts', '.cts')
OTHER = ('.go', '.java', '.kt', '.kts', '.swift', '.rs', '.rb', '.php', '.scala', '.cs',
         '.c', '.cpp', '.h', '.hpp', '.m', '.mm', '.vue', '.svelte', '.lua', '.sql', '.sh')


@dataclass
class Facts:
    imports: dict = field(default_factory=dict)  # local path -> first line
    possible_imports: dict = field(default_factory=dict)  # ambiguous paths only expand impact
    import_names: dict = field(default_factory=dict)  # normalized Python modules, including unresolved
    reads: set = field(default_factory=set)      # (receiver spelling, field), not object identity
    writes: dict = field(default_factory=dict)
    decisions: dict = field(default_factory=dict)
    mixed: dict = field(default_factory=dict)
    gaps: dict = field(default_factory=dict)
    links: set = field(default_factory=set)  # private contract key, direction, line
    signals: dict = field(default_factory=dict)  # (code, private semantic identity) -> line
    engine: str = 'none'

    def access(self, receiver, name, write, line, scope=''):
        if not isinstance(name, str) or not name.isidentifier():
            if write and name is None:
                self.gaps.setdefault('DYNAMIC_ACCESS', line)
            return
        key = (receiver, name)
        if write:
            self.writes.setdefault(key, []).append((scope, line))
        elif receiver:
            self.reads.add(key)


def _python_import(node, source, files, facts):
    if isinstance(node, ast.Import):
        names = [a.name.replace('.', '/') for a in node.names]
    else:
        parts = source.split('/')[:-1]
        if node.level > len(parts):
            facts.gaps.setdefault('UNRESOLVED_IMPORT', node.lineno)
            return
        prefix = parts[:len(parts) + 1 - node.level] if node.level else []
        base = '/'.join(prefix + (node.module.split('.') if node.module else []))
        names = [base] + [base + '/' + a.name for a in node.names]
    found = False
    for name in names:
        if not getattr(node, 'level', 0):
            parent = path.dirname(name)
            while parent:
                initializer = parent + '/__init__.py'
                if initializer in files and initializer != source:
                    facts.imports.setdefault(initializer, node.lineno)
                parent = path.dirname(parent)
        for candidate in (name + '/__init__.py', name + '.py'):
            if candidate in files:
                found = True
                if candidate != source:
                    facts.imports.setdefault(candidate, node.lineno)
                break
    if not found and getattr(node, 'level', 0):
        facts.gaps.setdefault('UNRESOLVED_IMPORT', node.lineno)


def _receiver(node, source):
    parts = []
    while isinstance(node, ast.Attribute) and len(parts) < 16:
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ''
    # Unrelated classes often have the same private fields.
    root = source if node.id in ('self', 'cls') else node.id
    return '.'.join([root, *reversed(parts)])


_MIRROR = {ast.Lt: ast.Gt, ast.LtE: ast.GtE, ast.Gt: ast.Lt, ast.GtE: ast.LtE,
           ast.Eq: ast.Eq, ast.NotEq: ast.NotEq}


@dataclass(frozen=True)
class Threshold:
    shape: tuple[str, type, type]
    value: int | float


def _decision_key(test):
    """Group simple numeric guards without reordering calls or boolean expressions."""
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and type(test.ops[0]) in _MIRROR:
        operand, literal, op = test.left, test.comparators[0], type(test.ops[0])
        if isinstance(operand, ast.Constant):
            operand, literal, op = literal, operand, _MIRROR[op]
        if (isinstance(operand, (ast.Name, ast.Attribute)) and isinstance(literal, ast.Constant)
                and type(literal.value) in (int, float)):
            return Threshold((ast.dump(operand), op, type(literal.value)), literal.value)
    return ast.dump(test)


def _python(text, source, files, facts):
    with warnings.catch_warnings():
        # Syntax warnings can include excerpts of the candidate on stderr.
        warnings.simplefilter('ignore')
        tree = ast.parse(text)
    pending = [(tree, None, '')]
    roles = {}
    while pending:
        node, scope, owner = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            scope = node
            owner += '.' + getattr(node, 'name', '<lambda>')
            roles[scope] = set()
        flags = roles.get(scope)
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            _python_import(node, source, files, facts)
        elif isinstance(node, (ast.Attribute, ast.Subscript)):
            name = node.attr if isinstance(node, ast.Attribute) else (
                node.slice.value if isinstance(node.slice, ast.Constant) else None)
            write = isinstance(node.ctx, (ast.Store, ast.Del))
            facts.access(_receiver(node.value, source), name, write, node.lineno, owner)
            if write and flags is not None:
                flags.add('write')
        elif isinstance(node, ast.Call):
            call = getattr(node.func, 'id', None) or getattr(node.func, 'attr', None)
            if call in ('__import__', 'import_module', 'eval', 'exec', 'setattr', 'delattr'):
                facts.gaps.setdefault('DYNAMIC_ACCESS', node.lineno)
            if flags is not None and call in ('write', 'write_text', 'write_bytes', 'save',
                                               'commit', 'execute', 'send', 'post', 'publish'):
                flags.add('effect')
        elif isinstance(node, (ast.If, ast.IfExp, ast.While)):
            if flags is not None:
                flags.add('decision')
            if isinstance(node.test, (ast.Compare, ast.BoolOp)):
                facts.decisions.setdefault(_decision_key(node.test), {})[owner] = node.lineno
        if isinstance(node, ast.AnnAssign) and node.value is None:
            continue  # A bare annotation does not assign the field.
        pending.extend((child, scope, owner) for child in ast.iter_child_nodes(node))
    for scope, flags in roles.items():
        if len(flags) == 3 and isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
            facts.mixed[scope.name] = scope.lineno


# Keep string literals whole so examples inside strings/comments are not assignments.
_LEXEME = re.compile(r'''//[^\n]*|/\*.*?(?:\*/|\Z)|"(?:\\.|[^"\\])*+"?|'(?:\\.|[^'\\])*+'?|
                        `(?:\\.|[^`\\])*+`?|[\w$]+|\+\+|--|===?|=>|\?\.|[+*/%&|^-]=|\S''',
                    re.S | re.X)


def _js_target(source, spec, files):
    base = path.normpath(path.join(path.dirname(source), spec))
    stem, ext = path.splitext(base)
    if base in files:
        return base
    for suffix in {'.js': ('.ts', '.tsx'), '.jsx': ('.tsx',),
                   '.mjs': ('.mts',), '.cjs': ('.cts',)}.get(ext, ()):
        if stem + suffix in files:
            return stem + suffix
    for prefix in (base, base + '/index'):
        for suffix in JS:
            if prefix + suffix in files:
                return prefix + suffix
    return None


def _javascript(text, source, files, facts):
    tokens = []
    lines = []
    start, line = 0, 1
    for match in _LEXEME.finditer(text):
        word = match.group()
        if word.startswith(('//', '/*')):
            continue
        line += text.count('\n', start, match.start())
        start = match.start()
        lines.append(line)
        tokens.append(word)
    tokens.extend([''] * 5)
    for i, line in enumerate(lines):
        token, op, key, end, following = tokens[i:i + 5]
        if token in ('import', 'from', 'require'):
            spec = key if op == '(' else op
            if spec.startswith(("'./", "'../", '"./', '"../')):
                target = _js_target(source, spec[1:-1], files)
                if target:
                    facts.imports.setdefault(target, line)
                else:
                    facts.gaps.setdefault('UNRESOLVED_IMPORT', line)
            elif op == '(' and not spec.startswith(("'", '"')):
                facts.gaps.setdefault('DYNAMIC_ACCESS', line)
        if not token.isidentifier() or op not in ('.', '?.', '['):
            continue
        if op == '[':
            if end != ']':
                continue
            key = key[1:-1] if key.startswith(("'", '"')) else None
            end = following
        write = end in ('=', '++', '--', '+=', '-=', '*=', '/=', '%=', '|=', '&=', '^=')
        write |= i > 0 and tokens[i - 1] in ('++', '--', 'delete')
        facts.access(source if token == 'this' else token, key, write, line)


def extract(source, files):
    facts = Facts()
    if source.endswith(OTHER):
        facts.gaps['UNSUPPORTED_SOURCE'] = 1
    if not source.endswith(('.py', *JS)):
        return facts
    try:
        text = files[source].decode('utf-8-sig')
        parser = _python if source.endswith('.py') else _javascript
        parser(text, source, files, facts)
    except (ValueError, RecursionError, SyntaxError, OverflowError) as error:
        facts.gaps['PARSE_GAP'] = max(1, getattr(error, 'lineno', None) or 1)
    return facts
