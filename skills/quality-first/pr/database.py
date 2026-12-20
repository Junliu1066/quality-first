"""Lexical SQL impact hints, never a dialect validator or an execution engine."""
import ast
import hashlib
import re
import warnings

from symbols import JS


_SQL = re.compile(r'''--[^\n]*|/\*.*?(?:\*/|\Z)|'(?:''|[^'])*+'|"(?:""|[^"])*+"|
                     `(?:``|[^`])*+`|\[[^\]]*\]|\$\$.*?\$\$|[\w]+|\S''', re.S | re.X)
_HOST = re.compile(r'''//[^\n]*|/\*.*?(?:\*/|\Z)|"(?:\\.|[^"\\])*+"|'(?:\\.|[^'\\])*+'|
                      `(?:\\.|[^`\\])*+`|[\w$]+|\S''', re.S | re.X)
_CALLS = {'execute', 'executescript', 'executemany', 'query', 'queryrow', 'exec', 'prepare'}
_SQL_NAME = re.compile(r'(?:^|_)(?:sql|query|stmt|statement)(?:_|$)|(?:SQL|Query|Stmt|Statement)$')
_DB_RECEIVERS = {'db', 'database', 'conn', 'connection', 'tx', 'pool', 'client', 'sqlite'}
_START = re.compile(r'\s*(?:--|/\*|(?:select|with|insert|replace|update|delete|truncate|'
                    r'alter|create|drop|execute|exec|prepare)\b)', re.I)


def _tokens(pattern, text, line):
    pos = 0
    for match in pattern.finditer(text):
        line += text.count('\n', pos, match.start())
        pos = match.start()
        lexeme = match.group()
        if not lexeme.startswith(('//', '--', '/*')):
            yield lexeme, line
        elif lexeme.startswith('/*') and not lexeme.endswith('*/'):
            raise ValueError('unfinished comment')


def _sql_name(name):
    return _SQL_NAME.search(name.lower()) or _SQL_NAME.search(name)


def _python(text, facts):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')  # candidate syntax diagnostics can include source
        tree = ast.parse(text)
    for node in ast.walk(tree):
        # Only SQL-bearing positions count. Labels, docstrings and CLI options can
        # be syntactically indistinguishable from destructive statements.
        if isinstance(node, ast.Call):
            method = getattr(node.func, 'attr', '')
            if method not in _CALLS or not node.args:
                continue
            value = node.args[0]
            if not isinstance(value, ast.Constant):
                facts.gaps.setdefault('SQL_DYNAMIC', node.lineno)
                continue
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if not any(_sql_name(getattr(t, 'id', '') or getattr(t, 'attr', '')) for t in targets):
                continue
            value = node.value
            if isinstance(value, (ast.JoinedStr, ast.BinOp)) or (
                    isinstance(value, ast.Call) and getattr(value.func, 'attr', '') == 'format'):
                facts.gaps.setdefault('SQL_DYNAMIC', node.lineno)
        else:
            continue
        if isinstance(value, ast.Constant) and isinstance(value.value, str) and _START.match(value.value):
            yield value.value, value.lineno


def _sql_assignment(words, i):
    if words[i - 1] != '=':
        return words[i - 1] == 'sql'  # tagged template
    if words[i - 2] == ':':  # Go :=
        return _sql_name(words[i - 3])
    if words[i - 3:i - 1] == [':', 'string']:  # TypeScript annotation
        return _sql_name(words[i - 4])
    return _sql_name(words[i - 2])


def _host(text, facts, go):
    tokens = list(_tokens(_HOST, text, 1))
    words = [word for word, _ in tokens] + [''] * 5
    # A context argument may itself contain calls or commas. Track the first
    # comma of each *Context call without rescanning the remainder of the file.
    contexts = set()
    depth = 0
    argument = -1
    for i, (word, line) in enumerate(tokens):
        if word in ('(', '{', '['):
            depth += 1
        elif word in (')', '}', ']'):
            contexts.discard(depth)
            depth -= 1
        elif word == ',' and depth in contexts:
            contexts.remove(depth)
            argument = i + 1
        if i and words[i - 1] == '.' and words[i + 1] == '(':
            name = word.lower()
            if not go and name == 'exec' and words[i - 2].lower() not in _DB_RECEIVERS:
                continue  # RegExp.exec is not a database call.
            if name.removesuffix('context') in _CALLS:
                if go and name.endswith('context'):
                    contexts.add(depth + 1)
                else:
                    argument = i + 2
        if i == argument and not word.startswith(('"', "'", '`', ')')):
            facts.gaps.setdefault('SQL_DYNAMIC', line)
        if not word.startswith(('"', "'", '`')) or not _START.match(word[1:-1]):
            continue
        if i != argument and not _sql_assignment(words, i):
            continue
        if (words[i + 1] == '+' or words[i - 1] == '+' or '${' in word
                or words[i - 2:i] == ['Sprintf', '(']):
            facts.gaps.setdefault('SQL_DYNAMIC', line)
            continue
        value = word[1:-1]
        if not (go and word.startswith('`')):
            value = re.sub(r'''\\(["'`\\])''', r'\1', value)
        yield value, line


def _table(words, i, facts, line, role):
    if words[i:i + 3] == ['if', 'not', 'exists']:
        i += 3
    elif words[i:i + 2] == ['if', 'exists']:
        i += 2
    if words[i:i + 1] == ['only']:
        i += 1
    while i + 1 < len(words) and words[i + 1] == '.':
        i += 2  # qualified and unqualified references share a conservative impact key
    name = words[i] if i < len(words) else ''
    if name.startswith(('"', '`', '[')):
        name = name[1:-1]
    if words[i + 1:i + 2] in (['$'], ['{']) or '{' in name:
        facts.gaps.setdefault('SQL_DYNAMIC', line)
        return
    if not name.isidentifier():
        code = 'SQL_DYNAMIC' if name in ('$', '{', '?', '%', ':') else 'SQL_PARSE_GAP'
        facts.gaps.setdefault(code, line)
        return
    facts.links.add(('table:' + name, role, line))


def _outer_clause(words):
    # A subquery's WHERE does not limit the rows changed by its parent.
    depth = 0
    outer = []
    for i, word in enumerate(words):
        if not depth:
            outer.append(i)
        depth += (word == '(') - (word == ')')
        if depth < 0:
            raise ValueError('unmatched closing parenthesis')
    if depth:
        raise ValueError('unmatched opening parenthesis')
    if words[0] == 'with':
        for index, i in enumerate(outer):
            if words[i] in ('select', 'update', 'delete', 'insert'):
                return outer[index:]
        return []
    return outer


def _always_true(terms):
    # Only prove explicit constants. Each alternative must stand on its own:
    # `TRUE AND id=?` is filtered, while `id=? OR TRUE` is not.
    conjunction = True
    start = 0
    for i, op in enumerate(terms + ['or']):
        if op not in ('and', 'or'):
            continue
        atom = terms[start:i]
        constant = (atom == ['true'] or (len(atom) == 3 and atom[1] == '='
                                        and atom[0].isdecimal() and atom[0] == atom[2]))
        conjunction = conjunction and constant
        if op == 'or':
            if conjunction:
                return True
            conjunction = True
        start = i + 1
    return False


def _unconditional(words, outer, top):
    if 'where' not in top:
        return True
    start = outer[top.index('where')] + 1
    # Reduce parentheses bottom-up rather than recursing on untrusted nesting.
    groups = [[]]
    for word in words[start:]:
        if len(groups) == 1 and word in ('returning', 'order', 'limit'):
            break
        if word == '(':
            groups.append([])
        elif word == ')':
            value = _always_true(groups.pop())
            groups[-1].append('true' if value else '?')
        else:
            groups[-1].append(word)
    return _always_true(groups[0])


def _statement(tokens, facts, host):
    words = [word if word.startswith("'") else word.lower() for word, _ in tokens]
    outer = _outer_clause(words)
    if not outer:
        if not host:
            facts.gaps.setdefault('SQL_PARSE_GAP', tokens[0][1])
        return
    start = outer[0]
    top = [words[i] for i in outer]
    verb, line = top[0], tokens[start][1]
    second = top[1] if len(top) > 1 else ''
    if verb in ('exec', 'execute', 'prepare', 'do'):
        facts.gaps.setdefault('SQL_DYNAMIC', line)
        return
    if host and ((verb == 'select' and 'from' not in words) or
                 (verb == 'update' and 'set' not in top) or
                 (verb in ('drop', 'alter', 'create') and second not in ('table', 'unique', 'index'))):
        return  # e.g. user-facing prose starting with "Update"

    def signal(code):
        # Compare statement identities without retaining literals or logging their contents.
        key = hashlib.sha256('\0'.join(words).encode()).hexdigest()
        facts.signals.setdefault((code, key), line)

    target = None
    if verb in ('alter', 'create', 'drop') and second == 'table':
        target = start + 2
        constrained = (set(words) & {'constraint', 'unique', 'check', 'references', 'primary', 'foreign'}
                       or any(pair == ('not', 'null') for pair in zip(words, words[1:])))
        if verb == 'drop' or (verb == 'alter' and ('drop' in top or 'rename' in top
                                                  or ('add' not in top and not constrained))):
            signal('SQL_DESTRUCTIVE')
        if verb != 'drop' and constrained:
            signal('SQL_CONSTRAINT')
        if verb == 'alter' and 'rename' in top:
            rename = top.index('rename')
            if top[rename + 1:rename + 2] == ['to']:
                _table(words, outer[rename] + 2, facts, line, 'write')
    elif verb == 'drop' and second == 'index':
        signal('SQL_DESTRUCTIVE')
        if 'on' in top:
            target = outer[top.index('on')] + 1
    elif verb == 'create' and 'index' in top and 'on' in top:
        target = outer[top.index('on')] + 1
        if second == 'unique':
            signal('SQL_CONSTRAINT')
    elif verb == 'truncate':
        target = start + 1 + (second == 'table')
        signal('SQL_DESTRUCTIVE')
    elif verb in ('insert', 'replace') and 'into' in top:
        target = outer[top.index('into')] + 1
    elif verb == 'update' or (verb == 'delete' and second == 'from'):
        target = start + (2 if verb == 'delete' else 1)
        if _unconditional(words, outer, top):
            signal('SQL_FULL_WRITE')
    elif verb not in ('select', 'begin', 'commit', 'rollback'):
        if not host:
            facts.gaps.setdefault('SQL_PARSE_GAP', line)
        return
    if target is not None:
        _table(words, target, facts, line, 'write')
    for i, (_, source_line) in enumerate(tokens):
        if words[i] not in ('from', 'join', 'references') or i + 1 == target:
            continue
        if words[i + 1:i + 2] != ['(']:
            _table(words, i + 1, facts, source_line, 'read')


def _scan(text, line, facts, host):
    statement = []
    for word, current in _tokens(_SQL, text, line):
        if word in ("'", '"', '`', '['):
            raise ValueError('unfinished quote')
        if word == ';':
            if statement:
                _statement(statement, facts, host)
                statement = []
        else:
            statement.append((word, current))
    if statement:
        _statement(statement, facts, host)


def enrich(files, facts):
    for path, data in files.items():
        if not path.endswith(('.sql', '.py', '.go', *JS)):
            continue
        result = facts[path]
        sql = path.endswith('.sql')
        if sql:
            result.engine = 'sql-lexical'
            result.gaps.pop('UNSUPPORTED_SOURCE', None)
        try:
            text = data.decode('utf-8-sig')
            if sql:
                _scan(text, 1, result, False)
                continue
            chunks = (_python(text, result) if path.endswith('.py')
                      else _host(text, result, path.endswith('.go')))
            for value, line in chunks:
                try:
                    _scan(value, line, result, True)
                except ValueError:
                    result.gaps.setdefault('SQL_PARSE_GAP', line)
        except (ValueError, SyntaxError, RecursionError, OverflowError):
            result.gaps.setdefault('SQL_PARSE_GAP', 1)
