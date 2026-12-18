"""Recognize literal contract candidates, not runtime identities or data flow."""
from bisect import bisect_right
import re


WEB = {'.js', '.jsx', '.mjs', '.cjs', '.ts', '.tsx', '.vue'}
SOURCES = WEB | {'.java', '.kt', '.kts', '.go', '.swift', '.py', '.sql'}
STRING = (r'"""[\s\S]*?"""|' + r"'''[\s\S]*?'''|"
          r'''"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`[^`]*`''')
COMMENTS = {'.py': r'#[^\n]*', '.sql': r'--[^\n]*|/\*[\s\S]*?\*/'}
CALL = re.compile(r'\b((?:opt|get|put)(?:String|Boolean|Double|Long|Int|JSONObject|JSONArray|Item)?'
                  r'|setItem|removeItem|set|remove|has|fetch|post|delete|patch|HandleFunc|Handle|route|'
                  r'GET|POST|PUT|DELETE|query|insert|update|replace)\s*\(')
SQL = re.compile(r'\b(delete\s+from|from|join|update|(?:insert(?:\s+or\s+\w+)?|replace)\s+into|'
                 r'create\s+table(?:\s+if\s+not\s+exists)?)\s+[`"\[]?([a-z_]\w*)', re.I)
PROPERTY = re.compile(r'\b\w+\??\.([a-zA-Z_]\w*)\b(?!\s*\()')
OBJECT_KEY = re.compile(r'[{,]\s*([a-zA-Z_]\w*)\s*:')
WRITE = re.compile(r'\s*(?:[+*/-]?=(?!=|>)|\+\+|--)')
SPACE = re.compile(r'\s*')
ARG_END = re.compile(r'\s*[,)]')


def sql_keys(text, start):
    for match in SQL.finditer(text):
        access = 'read' if match[1].lower() in ('from', 'join') else 'write'
        yield start + match.start(2), 'table:' + match[2].lower(), access


def keys(text, suffix):
    comments = COMMENTS.get(suffix, r'//[^\n]*|/\*[\s\S]*?\*/|<!--[\s\S]*?-->')
    tokens = re.compile(f'(?P<comment>{comments})|{STRING}')
    # Keep offsets and newlines stable while excluding method calls in comments and strings.
    masked = list(text)
    literals = {}
    hits = set()
    for token in tokens.finditer(text):
        start, end = token.span()
        masked[start:end] = ' ' * (end - start)
        if token.lastgroup:
            continue
        raw = token[0]
        if suffix == '.sql':
            if raw[0] in ('"', '`'):
                masked[start:end] = raw
            continue
        quotes = 3 if raw.startswith(('"""', "'''")) else 1
        value = raw[quotes:-quotes]
        masked[start] = '@'
        literals[start] = value
        if re.match(r'\s*(?:SELECT|INSERT|UPDATE|DELETE|REPLACE|CREATE|WITH)\b', value, re.I):
            hits.update(sql_keys(value, start + quotes))
        if suffix == '.go':
            for tag in re.finditer(r'\bjson:"([\w.-]+)', value):
                if tag[1] != '-':
                    hits.add((start, 'field:' + tag[1], 'read'))
        before = text[max(0, start - 120):start].rstrip()
        after = text[end:end + 64].lstrip()
        if before.endswith('[') and after.startswith(']'):
            mode = 'write' if WRITE.match(after, 1) else 'read'
            hits.add((start, 'field:' + value, mode))
        elif after.startswith(':') and before.endswith(('{', ',', '[')):
            hits.add((start, 'field:' + value, 'write'))
        elif before.endswith(('forKey:', 'forKeyPath:')):
            mode = 'write' if re.search(r'\.(set|removeObject)\s*\(', before) else 'read'
            hits.add((start, 'field:' + value, mode))
        elif re.search(r'\btableName\s*=$', before):
            hits.add((start, 'table:' + value.lower(), 'read'))
        elif re.search(r'@ColumnInfo\(\s*name\s*=$|\bcase\s+\w+\s*=$', before):
            hits.add((start, 'field:' + value, 'read'))

    code = ''.join(masked)
    if suffix == '.sql':
        hits.update(sql_keys(code, 0))
    if suffix in WEB:
        for match in PROPERTY.finditer(code):
            mode = 'write' if WRITE.match(code, match.end()) else 'read'
            hits.add((match.start(1), 'field:' + match[1], mode))
        for match in OBJECT_KEY.finditer(code):
            hits.add((match.start(1), 'field:' + match[1], 'write'))
    for call in CALL.finditer(code):
        pos = SPACE.match(code, call.end()).end()
        value = literals.get(pos)
        method = call[1].lower()
        if suffix == '.swift' and method == 'set':
            # UserDefaults.set takes the value first; only forKey: names the contract.
            continue
        if not value or not ARG_END.match(code, pos + 1):
            hits.add((call.start(), '', 'dynamic'))
            continue
        if value.startswith('/'):
            key = 'path:' + value
        elif method in ('query', 'insert', 'update', 'replace', 'delete'):
            key = 'table:' + value.lower()
        else:
            key = 'field:' + value
        write = method.startswith(('put', 'set', 'remove', 'post', 'patch', 'delete',
                                   'insert', 'update', 'replace'))
        hits.add((pos, key, 'write' if write else 'read'))
    breaks = [m.start() for m in re.finditer('\n', text)]
    for pos, key, access in sorted(hits):
        yield bisect_right(breaks, pos) + 1, key, access
