"""PR-only triage. Private comparison keys never leave this module."""
from bisect import bisect_right
from collections import Counter
import ast
import re
import warnings

import privacy
from symbols import JS


_POSTFIX_TYPES = ('.kt', '.kts', '.swift')
_HOST_LANGUAGES = JS + _POSTFIX_TYPES + ('.java', '.go', '.py', '.sql')
_OP = re.compile(r'''["'`]?\s*(?::=|=>|=(?!=)|[:：]|是|为)\s*''')
_QUOTED = re.compile(r'''(?P<q>"""|'{3}|["'`])(?:\\.|(?!(?P=q))[^\\])*+(?P=q)''', re.S)
_BIND = re.compile(r'(?:\?\d*|:\w+|\$\d+|%s|%\(\w+\)s)(?=\s|[,;)"\'`]|$)')
_QUERY = re.compile(r'\s*(?:SELECT|UPDATE|DELETE|INSERT|WITH|REPLACE)\b', re.I)
_HOST = re.compile(r'''//[^\n]*|/\*.*?(?:\*/|\Z)|"(?:\\.|[^"\\])*+"|'(?:\\.|[^'\\])*+'|
                      `(?:\\.|[^`\\])*+`|[\w$]+|\S''', re.S | re.X)
_EXPR = re.compile(r'''[a-zA-Z_$][\w$]*(?:\[(?:\w+|"[\w.-]+"|'[\w.-]+')\]|
                      \(\s*(?:[\w$.]+(?:,\s*[\w$.]+)*)?\s*\)|
                      \.(?:Getenv|getenv|FormValue|PathValue|get)\(\s*(?:"[\w.-]+"|'[\w.-]+')\s*\)|\.[\w$]+)*+
                      (?=[ \t]*(?:[;,})\]]|//|$|\n))''', re.X)
_TRIVIA = re.compile(r'(?:\s++|//[^\n\u2028\u2029]*|/\*.*?\*/)*+', re.S)


def _complete_expression(text, end):
    # A comment or newline need not end an expression. A suffix can still
    # supply a fallback, concatenate data or invoke the preceding name.
    following = _TRIVIA.match(text, end).end()
    return following == len(text) or text[following] not in '+-*/%|?&.([`^<>!='


# Only recognize closed questions about state, never arbitrary text ending in '?'.
_STATE = (r'(?:已|已经|仍|还|被)?(?:为空|有效|正确|一致|过期|存在|可用|可见|启用|配置|设置|填写|'
          r'保存|泄露|安全|绑定|运行|登录|锁定|激活|失效|正常|需要重置)')
_QUESTION = re.compile(rf'''(?:是什么|(?:为什么|是否){_STATE}(?:(?:并且?|且|或){_STATE}){{0,3}})
                           [ \t]*(?=[？?。！，,；;！!"'`\n]|$)''', re.X)
_NAME = r'[a-zA-Z_$][\w$]*+(?:(?:\?\.|\.)[a-zA-Z_$][\w$]*+)*+'
_ARM = rf'''(?:{_NAME}|""|'')'''
_CHOICE = re.compile(rf'''(?:{_NAME}\s*\?\s*{_ARM}\s*:\s*{_ARM}|{_ARM}\s*(?:\?\?|\|\|)\s*{_ARM}|""|'')
                         (?=[ \t]*(?:[;,}}\]]|//|$|\n))''', re.X)


def _selection(node):
    pending = [node]
    while pending:
        value = pending.pop()
        if isinstance(value, ast.IfExp):
            pending.extend((value.test, value.body, value.orelse))
        elif isinstance(value, ast.BoolOp):
            pending.extend(value.values)
        elif isinstance(value, ast.Constant) and value.value in (None, ''):
            continue
        elif not _reference(value):
            return False
    return True


def _python_values(text, static):
    # AST positions are UTF-8 byte offsets. Only complete RHS expressions may
    # qualify: accepting a reference prefix would hide a literal fallback.
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError):
            return {}
    raw = text.encode()
    offsets = [0] + [m.end() for m in re.finditer(b'\n', raw)]
    values = {}
    is_reference = _selection if static else _reference
    for node in ast.walk(tree):
        if isinstance(node, (ast.arg, ast.AnnAssign)) and node.annotation:
            annotation = node.annotation
            start = offsets[annotation.lineno - 1] + annotation.col_offset
            values[start] = None  # An annotation may have a separate default to check.
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.keyword, ast.NamedExpr)):
            candidates = [node.value]
        elif isinstance(node, ast.Dict):
            candidates = node.values
        elif isinstance(node, ast.arguments):
            candidates = node.defaults + node.kw_defaults
        else:
            continue
        for value in candidates:
            if is_reference(value):
                start = offsets[value.lineno - 1] + value.col_offset
                end = offsets[value.end_lineno - 1] + value.end_col_offset
                values[start] = raw[start:end].decode()
    return values


def _reference(node):
    pending = [node]
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Name):
            continue
        if isinstance(node, (ast.Attribute, ast.Subscript)):
            pending.append(node.value)
            if isinstance(node, ast.Subscript) and not isinstance(node.slice, ast.Constant):
                pending.append(node.slice)
            continue
        if not isinstance(node, ast.Call) or node.keywords:
            return False
        pending.append(node.func)
        # Only direct lookup keys and regex patterns may be literal arguments.
        if len(node.args) == 1 and isinstance(node.args[0], ast.Constant):
            if isinstance(node.func, ast.Attribute) and node.func.attr in ('get', 'getenv'):
                continue
            if (isinstance(node.func, ast.Attribute) and node.func.attr == 'compile' and
                    isinstance(node.func.value, ast.Name) and node.func.value.id == 're'):
                continue
        pending.extend(node.args)
    return True


_TYPE = re.compile(r'\w+(?:\.\w+)*(?:\[[\w., ]+\])?\s*(?:=(?!=)\s*|(?=[,)\n]|$))')
_CONTINUE = re.compile(r'(?:\\\n\s*|\(\s*)*')
_UNQUOTED = re.compile(r'[^\n,;]*')


def _contexts(path, text, static):
    refs, sql = {}, set()
    if path.endswith('.py'):
        values = _python_values(text, static)
        cursor = byte_offset = 0
        for field in privacy.FIELD.finditer(text):
            op = _OP.match(text, field.end())
            if not op:
                continue
            start = _CONTINUE.match(text, op.end()).end()
            byte_offset += len(text[cursor:start].encode())
            cursor = start
            if byte_offset not in values:
                continue
            expr = values[byte_offset]
            if expr is None:
                annotation = _TYPE.match(text, start)
                if not annotation:
                    continue
                expr = annotation[0]
                if '=' in expr:
                    rhs = byte_offset + len(expr.encode())
                    expr = values.get(rhs)
                    if not expr:
                        continue
            refs[op.end()] = expr
    if path.endswith(_HOST_LANGUAGES):
        pattern = _HOST if not path.endswith('.sql') else re.compile(r'''--[^\n]*|/\*.*?(?:\*/|\Z)|'(?:''|[^'])*+'|\w+|\S''', re.S)
        for token in pattern.finditer(text):
            word = token[0]
            if word.startswith(('//', '/*', '--')):
                continue
            if word[0] in '\'"`' and _QUERY.match(word[1:]):
                sql.update(token.start() + m.start() for m in _BIND.finditer(word))
            elif path.endswith('.sql'):
                if _BIND.match(text, token.start()):
                    sql.add(token.start())
            elif not path.endswith('.py') and (word.isidentifier() or word[0] in '\'"`'):
                op = _OP.match(text, token.end())
                if not op:
                    continue
                start = op.end()
                if path.endswith(_POSTFIX_TYPES) and ':' in op[0]:
                    annotation = _TYPE.match(text, start)
                    if annotation and '=' in annotation[0]:
                        start = annotation.end()
                expr = None
                if static and path.endswith(JS + ('.java', '.swift')):
                    expr = _CHOICE.match(text, start)
                if not expr:
                    expr = _EXPR.match(text, start)
                if expr and _complete_expression(text, expr.end()):
                    refs[op.end()] = expr[0]
    return refs, sql


def _occurrences(path, data, static):
    if data is None:
        return []
    # Match Python's universal-newline parser before computing byte/line offsets.
    text = data.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
    refs, sql = _contexts(path, text, static)
    prompts = set()
    breaks = [i for i, ch in enumerate(text) if ch == '\n']
    rows, parts = [], []
    cursor = 0
    for field in privacy.FIELD.finditer(text):
        op = _OP.match(text, field.end())
        if not op or (not static and op.end() == len(text)):
            continue
        if static and _QUESTION.match(text, field.end()):
            prompts.add(field.lastgroup)
            parts.extend((text[cursor:field.start()], ' '))
            cursor = field.end()
            continue
        start = op.end()
        annotation = _TYPE.match(text, start) if path.endswith('.py') and ':' in op[0] else None
        if annotation and '=' in annotation[0] and start not in refs:
            start = annotation.end()
        if start in sql:
            kind, value = 'placeholder', _BIND.match(text, start)[0]
        elif start in refs:
            kind, value = 'reference', refs[start]
        elif quoted := _QUOTED.match(text, start):
            kind, value = 'literal', quoted[0]
        elif not path.endswith(_HOST_LANGUAGES) and (env := privacy.ENV.match(text, start)):
            kind, value = 'reference', env[0]
        else:
            kind, value = 'uncertain', _UNQUOTED.match(text, start)[0]
        if value in ('', "''", '""', '``') and kind != 'reference':
            if not static or not path.endswith(_HOST_LANGUAGES):
                continue
            # An empty prefix can precede an unsafe default or concatenation.
            kind, value = 'uncertain', _UNQUOTED.match(text, start)[0]
        rows.append((1 + bisect_right(breaks, field.start()), (field.lastgroup, kind, value)))
        # Remove only the classified label, never its value or the rest of a
        # line: independent signatures and normalized data must still block.
        parts.extend((text[cursor:field.start()], ' '))
        cursor = field.end()
    parts.append(text[cursor:])
    rest = ''.join(parts)
    residual = privacy.classify(rest) | (privacy.classify(text) - prompts - {key[0] for _, key in rows})
    if residual:
        located = set()
        for number, line in enumerate(rest.split('\n'), 1):
            for category in sorted(privacy.classify(line) & residual):
                signature = privacy.SIGNATURES.get(category)
                matches = list(signature.finditer(line)) if signature else []
                if not matches:
                    rows.append((number, (category, 'uncertain', line)))
                for match in matches:
                    start = match.start()
                    if category == 'EMAIL':
                        while start and re.match(r'[\w.+%-]', line[start - 1]):
                            start -= 1
                    rows.append((number, (category, 'literal', line[start:match.end()])))
                located.add(category)
        for category in sorted(residual - located):
            rows.append((1, (category, 'uncertain', rest)))
    return sorted(rows, key=lambda row: row[0])


def analyze(path: str, before: bytes | None, after: bytes | None) -> list[dict]:
    return _analyze(path, before, after, static=True)


def analyze_execution(path: str, before: bytes | None, after: bytes | None) -> list[dict]:
    """Snapshot checks must not inherit PR-only reductions in severity."""
    return _analyze(path, before, after, static=False)


def _analyze(path, before, after, *, static):
    old = _occurrences(path, before, static)
    remaining = Counter(key for _, key in old)
    findings = []
    for line, key in _occurrences(path, after, static):
        category, kind, _ = key
        origin = 'introduced'
        if remaining[key]:
            remaining[key] -= 1
            origin = 'retained'
        reference = kind in ('reference', 'placeholder')
        findings.append(dict(path=path, line=line, category=category, kind=kind, origin=origin,
                             code='SOURCE_REFERENCE' if reference else 'SENSITIVE_CONTENT',
                             level='warn' if reference else 'block'))
    for line, key in reversed(old):
        if remaining[key]:
            remaining[key] -= 1
            findings.append(dict(path=path, line=line, category=key[0], kind=key[1],
                                 origin='removed', code='SENSITIVE_REMOVED', level='warn'))
    return findings
