"""Refine Python facts from snapshot bytes, never from the host import path."""
import ast
from collections import Counter, defaultdict
from hashlib import sha256
import warnings

from symbols import _receiver


def _modules(files):
    index = defaultdict(set)
    for path in files:
        if not path.endswith('.py'):
            continue
        stem = path[:-3].removesuffix('/__init__')
        index[stem].add(path)
        if stem.startswith('src/'):
            index[stem[4:]].add(path)
    return index


def _resolve(index, source, facts, line, base, names=(), level=0):
    parts = source.split('/')[:-1]
    if level:
        if level > len(parts) - int(source.startswith('src/')):
            facts.gaps.setdefault('UNRESOLVED_IMPORT', line)
            return
        prefix = parts[:len(parts) + 1 - level]
        base = '/'.join(prefix + ([base] if base else []))
    found = False
    for stem in [base, *(base + '/' + name for name in names)]:
        facts.import_names.setdefault(stem, line)
        candidates = index.get(stem, ())
        if level:
            # A relative import stays in the physical tree of its caller.
            candidates = [p for p in candidates if p in (stem + '.py', stem + '/__init__.py')]
        if len(candidates) > 1:
            facts.gaps.setdefault('AMBIGUOUS_IMPORT', line)
            for target in candidates:
                if target != source:
                    facts.possible_imports.setdefault(target, line)
            found = True
            continue
        if not candidates:
            continue
        found = True
        target = next(iter(candidates))
        if target != source:
            facts.imports.setdefault(target, line)
        if not level:
            parent = target.rpartition('/')[0]
            while parent and parent != 'src':
                init = parent + '/__init__.py'
                if init != source and init in index.get(parent, ()):
                    facts.imports.setdefault(init, line)
                parent = parent.rpartition('/')[0]
    if not found and (level or ('/' in base and base.partition('/')[0] in index)):
        facts.gaps.setdefault('UNRESOLVED_IMPORT', line)


def _literal(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _load(call, source, facts, index):
    name = _literal(call.args[0]) if call.args else None
    if name:
        bare = name.lstrip('.')
        level = len(name) - len(bare)
        package = call.args[1] if len(call.args) > 1 else next(
            (kw.value for kw in call.keywords if kw.arg == 'package'), None)
        relative = isinstance(package, ast.Name) and package.id == '__package__'
        if (not level or relative) and all(part.isidentifier() for part in bare.split('.')):
            _resolve(index, source, facts, call.lineno, bare.replace('.', '/'), level=level)
            return
    facts.gaps.setdefault('DYNAMIC_ACCESS', call.lineno)


def _link(facts, key, direction, line):
    if key and key.isidentifier():
        facts.links.add(('field:' + key, direction, line))


def _mapping(call, facts):
    # Method names cannot establish type or ownership. Only expand impact.
    method = call.func.attr
    if method in ('get', 'pop', 'setdefault') and call.args:
        key = _literal(call.args[0])
        _link(facts, key, 'read' if method == 'get' else 'write', call.lineno)
        if method != 'get' and not isinstance(call.args[0], ast.Constant):
            facts.gaps.setdefault('DYNAMIC_ACCESS', call.lineno)
    elif method == 'update':
        for kw in call.keywords:
            if kw.arg:
                _link(facts, kw.arg, 'write', kw.lineno)
        # update(data) also belongs to hashes and sets; **data implies keys.
        dictionaries = [arg for arg in call.args if isinstance(arg, ast.Dict)]
        for arg in [*dictionaries, *(kw.value for kw in call.keywords if not kw.arg)]:
            if not isinstance(arg, ast.Dict):
                facts.gaps.setdefault('DYNAMIC_ACCESS', arg.lineno)
                continue
            for key in arg.keys:
                if not isinstance(key, ast.Constant):
                    facts.gaps.setdefault('DYNAMIC_ACCESS', arg.lineno)
                _link(facts, _literal(key), 'write', arg.lineno)


def _function(node, scope, public, facts):
    if public:
        binding = [d.id for d in node.decorator_list if isinstance(d, ast.Name)
                   and d.id in ('staticmethod', 'classmethod', 'property')]
        returns = ast.dump(node.returns) if node.returns else ''
        shape = (type(node).__name__, ast.dump(node.args), returns, binding)
        digest = sha256(repr(shape).encode()).hexdigest()
        facts.signals['PY_SIGNATURE', scope + '|' + digest] = node.lineno
    args = node.args
    positional = args.posonlyargs + args.args
    defaults = zip(positional[len(positional) - len(args.defaults):], args.defaults)
    for param, value in [*defaults, *zip(args.kwonlyargs, args.kw_defaults)]:
        if isinstance(value, (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)) or (
                isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
                and value.func.id in ('list', 'dict', 'set', 'bytearray')):
            facts.signals['PY_MUTABLE_DEFAULT', scope + '|' + param.arg] = value.lineno


def _swallowed(node):
    if node.type is not None and not (isinstance(node.type, ast.Name)
                                      and node.type.id in ('Exception', 'BaseException')):
        return False
    if len(node.body) != 1:
        return False
    stmt = node.body[0]
    if not isinstance(stmt, ast.Return):
        return isinstance(stmt, ast.Pass)
    value = stmt.value
    return (value is None or isinstance(value, ast.Constant)
            or (isinstance(value, ast.Dict) and not value.keys)
            or (isinstance(value, (ast.List, ast.Tuple)) and not value.elts))


def _scan(tree, source, facts, index):
    # Replace the root-only extraction: retaining its first match on ambiguity
    # would turn an uncertain dependency into a policy violation.
    facts.imports.clear()
    facts.gaps.pop('DYNAMIC_ACCESS', None)
    loaders = {'__import__'}
    libraries = {'importlib'}
    swallowed = Counter()
    pending = [(tree, '', True)]
    while pending:
        node, scope, public = pending.pop()
        if isinstance(node, ast.AnnAssign) and node.value is None:
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            name = getattr(node, 'name', '<lambda>')
            scope += '.' + name
            public = public and not name.startswith('_')
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _function(node, scope[1:], public, facts)
            public = public and isinstance(node, ast.ClassDef)
        pending.extend((child, scope, public) for child in reversed(list(ast.iter_child_nodes(node))))
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == 'importlib':
                    libraries.add(alias.asname or alias.name)
                _resolve(index, source, facts, node.lineno, alias.name.replace('.', '/'))
        elif isinstance(node, ast.ImportFrom):
            if node.module == 'importlib' and not node.level:
                loaders.update(a.asname or a.name for a in node.names if a.name == 'import_module')
            _resolve(index, source, facts, node.lineno, (node.module or '').replace('.', '/'),
                     [a.name for a in node.names], node.level)
        elif isinstance(node, ast.ExceptHandler) and _swallowed(node):
            swallowed[scope] += 1
            facts.signals['PY_SWALLOWED_EXCEPTION', f'{scope}|{swallowed[scope]}'] = node.lineno
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Subscript):
            _link(facts, _literal(node.target.slice), 'read', node.lineno)
        elif isinstance(node, ast.Subscript):
            write = not isinstance(node.ctx, ast.Load)
            _link(facts, _literal(node.slice), 'write' if write else 'read', node.lineno)
            if write and not isinstance(node.slice, ast.Constant):
                facts.gaps.setdefault('DYNAMIC_ACCESS', node.lineno)
        elif isinstance(node, ast.Call):
            fn = node.func
            call = getattr(fn, 'id', None) or getattr(fn, 'attr', None)
            if (isinstance(fn, ast.Name) and call in loaders) or (
                    call == 'import_module' and isinstance(fn, ast.Attribute)
                    and isinstance(fn.value, ast.Name) and fn.value.id in libraries):
                _load(node, source, facts, index)
            elif isinstance(fn, ast.Name) and call in ('setattr', 'delattr', 'getattr'):
                key = _literal(node.args[1]) if len(node.args) >= 2 else None
                if key and key.isidentifier():
                    write = call != 'getattr'
                    facts.access(_receiver(node.args[0], source), key, write, node.lineno, scope)
                    _link(facts, key, 'write' if write else 'read', node.lineno)
                else:
                    facts.gaps.setdefault('DYNAMIC_ACCESS', node.lineno)
            elif call in ('exec', 'eval', 'setattr', 'delattr', 'import_module', '__import__'):
                facts.gaps.setdefault('DYNAMIC_ACCESS', node.lineno)
            elif isinstance(fn, ast.Attribute):
                _mapping(node, facts)


def enrich(files, facts):
    index = _modules(files)
    for path, fact in facts.items():
        if not path.endswith('.py') or 'PARSE_GAP' in fact.gaps:
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('ignore')
                tree = ast.parse(files[path].decode('utf-8-sig'))
            _scan(tree, path, fact, index)
            fact.engine = 'python-ast'
        except (ValueError, SyntaxError, RecursionError, OverflowError) as error:
            fact.gaps['PARSE_GAP'] = max(1, getattr(error, 'lineno', None) or 1)
