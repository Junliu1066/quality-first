"""Web contract hints; only explicit trusted tools may additionally parse scripts."""
from html.parser import HTMLParser
import json
from pathlib import Path
import posixpath
import re
import subprocess
import tempfile

import symbols


_CSS_RESOURCE = re.compile(r'''/\*.*?(?:\*/|\Z)|(?:@import\s+(?:url\(\s*)?|url\(\s*)
                              (?:"([^"\n]*)"|'([^'\n]*)'|([^\s;)'"]+))|
                              "(?:\\.|[^"\\])*+"?|'(?:\\.|[^'\\])*+'?''', re.I | re.S | re.X)


def _resource(source, files, facts, value, line):
    raw = re.split('[?#]', value.strip(), maxsplit=1)[0]
    if not raw or raw.startswith('//') or ':' in raw:
        return
    target = posixpath.normpath(posixpath.join(posixpath.dirname(source), raw))
    if target in files:
        facts.imports.setdefault(target, line)
    else:
        facts.gaps.setdefault('WEB_RESOURCE_GAP', line)


class _Page(HTMLParser):
    def __init__(self, source, files, facts):
        super().__init__()
        self.source, self.files, self.facts = source, files, facts

    def handle_starttag(self, tag, attrs):
        if tag == 'base':
            self.facts.gaps.setdefault('WEB_RESOURCE_GAP', self.getpos()[0])
        if tag in ('link', 'script', 'img', 'source'):
            attribute = 'href' if tag == 'link' else 'src'
            value = dict(attrs).get(attribute)
            if value:
                _resource(self.source, self.files, self.facts, value, self.getpos()[0])


def _assets(source, files, facts):
    facts.engine = 'web-resources'
    text = files[source].decode('utf-8-sig')
    if source.endswith('.html'):
        parser = _Page(source, files, facts)
        parser.feed(text)
        parser.close()
        return
    start, line = 0, 1
    for match in _CSS_RESOURCE.finditer(text):
        if not match.lastindex:
            continue
        line += text.count('\n', start, match.start())
        start = match.start()
        _resource(source, files, facts, match[match.lastindex], line)


def _access(facts, receiver, name, write, line):
    if not name.isidentifier():
        facts.gaps.setdefault('DYNAMIC_ACCESS', line)
        return
    facts.links.add(('field:' + name, 'write' if write else 'read', line))
    if not write or ('', line) not in facts.writes.get((receiver, name), ()):
        facts.access(receiver, name, write, line)


def _dependency(source, files, facts, spec, line):
    if spec.startswith(('./', '../')):
        target = symbols._js_target(source, spec, files)
        if target:
            facts.imports.setdefault(target, line)
        else:
            facts.gaps.setdefault('UNRESOLVED_IMPORT', line)
    elif spec.startswith(('@/', '~/', '#')):
        facts.gaps.setdefault('UNRESOLVED_IMPORT', line)


def _literal(word):
    if len(word) >= 2 and word[0] in "'\"`" and word[-1] == word[0] and '${' not in word:
        return word[1:-1]
    return ''


def _tokens(text, line):
    words, lines = [], []
    start = 0
    for match in symbols._LEXEME.finditer(text):
        word = match.group()
        if word.startswith(('//', '/*')):
            continue
        line += text.count('\n', start, match.start())
        start = match.start()
        words.append(word)
        lines.append(line)
    return words + [''] * 6, lines


def _bindings(words, lines, facts):
    # Only claim top-level keys of a simple object pattern, never its aliases/default values.
    braces = []
    for i, line in enumerate(lines):
        if words[i] == '{':
            braces.append(i)
        elif words[i] == '}' and braces:
            start = braces.pop()
            if words[i + 1] == '=' and words[i + 2].isidentifier():
                receiver = words[i + 2]
            elif words[start - 1] == '(' and words[i + 1] in (')', ':', ','):
                receiver = ''  # Parameter or inline object: link by field, not by owner.
            else:
                continue
            for j in range(start + 1, i):
                if words[j] in ('{', '(', '['):
                    facts.gaps.setdefault('DYNAMIC_ACCESS', lines[j])
                    break
                if words[j - 1] in ('{', ',') and words[j].isidentifier():
                    _access(facts, receiver, words[j], False, lines[j])


def _route(words, i, line, facts):
    verb, _, arg, end = words[i:i + 4]
    route = re.split('[?#]', _literal(arg), maxsplit=1)[0]
    if end not in (')', ',') or not re.fullmatch(r'/[\w./-]+', route):
        if verb == 'fetch' and (not route or end not in (')', ',')):
            facts.gaps.setdefault('DYNAMIC_ACCESS', line)
        return
    if verb == 'fetch' and end == ',':
        if words[i + 4] != '{':
            facts.gaps.setdefault('DYNAMIC_ACCESS', line)
            return
        for j in range(i + 5, min(len(words) - 2, i + 128)):
            if words[j] == '}':
                break
            if (words[j] == 'method' or _literal(words[j]) == 'method') and words[j + 1] == ':':
                verb = _literal(words[j + 2]).lower()
                break
        else:
            verb = ''
    if verb in ('fetch', 'get', 'head'):
        direction = 'read'
    elif verb in ('post', 'put', 'delete', 'patch'):
        direction = 'write'
    else:
        facts.gaps.setdefault('DYNAMIC_ACCESS', line)
        return
    facts.links.add(('path:' + route, direction, line))


def _scan(text, line, source, files, facts):
    words, lines = _tokens(text, line)
    _bindings(words, lines, facts)
    for i, line in enumerate(lines):
        name, op, arg, end, following, after = words[i:i + 6]
        if name in ('import', 'from', 'require'):
            spec = _literal(arg if op == '(' else op)
            if op == '(' and (not spec or end not in (')', ',')):
                facts.gaps.setdefault('DYNAMIC_ACCESS', line)
            elif spec:
                _dependency(source, files, facts, spec, line)
        if name in ('fetch', 'get', 'put', 'post', 'patch', 'delete') and op == '(':
            _route(words, i, line, facts)
        if op == '|' and arg == '|' and re.fullmatch('[1-9][0-9]*', end):
            key = _literal(words[i - 1]) if name == ']' else name
            if key.isidentifier():
                facts.signals.setdefault(('WEB_ZERO_FALLBACK', key), line)
        if not name.isidentifier():
            continue
        if words[i - 1] in ('{', ';', ',') and (op == ':' or (op == '?' and arg == ':')):
            facts.links.add(('field:' + name, 'read', line))
        if op not in ('.', '?.', '['):
            continue
        if op == '?.' and arg == '[':
            op, arg, end, following = arg, end, following, after
        if op == '[':
            if end == ']' and (arg.isdecimal() or not arg):
                continue
            if end != ']' or not _literal(arg):
                facts.gaps.setdefault('DYNAMIC_ACCESS', line)
                continue
            arg, end = _literal(arg), following
        if not arg.isidentifier():
            continue
        write = end in ('=', '++', '--', '+=', '-=', '*=', '/=', '%=', '|=', '&=', '^=')
        write |= words[i - 1] in ('++', '--', 'delete')
        _access(facts, source if name == 'this' else name, arg, write, line)


class _Vue(HTMLParser):
    def __init__(self, source, files, facts):
        super().__init__()
        self.source, self.files, self.facts = source, files, facts
        self.scripts = []
        self.block = None

    def _expression(self, text, line, model=False):
        words, lines = _tokens(text, line)
        if lines and words[0].isidentifier() and words[1] in ('', '|', '?'):
            self.facts.links.add(('field:' + words[0], 'read', lines[0]))
            if model:
                self.facts.links.add(('field:' + words[0], 'write', lines[0]))
        _scan(text + (' = undefined' if model else ''), line, self.source, self.files, self.facts)

    def handle_starttag(self, tag, attrs):
        line = self.getpos()[0]
        if tag in ('script', 'style'):
            self.block = tag
            options = dict(attrs)
            self.lang = options.get('lang') or 'js'
            if tag == 'script' and options.get('src'):
                _dependency(self.source, self.files, self.facts, options['src'], line)
            return
        if tag == 'template':
            self.facts.gaps.setdefault('WEB_TEMPLATE_STATIC', line)
        for key, value in attrs:
            if value and key.startswith((':', '@', 'v-')):
                if '[' in key:
                    self.facts.gaps.setdefault('DYNAMIC_ACCESS', line)
                self._expression(value, line, key.startswith('v-model'))

    def handle_endtag(self, tag):
        if tag == self.block:
            self.block = None

    def handle_data(self, data):
        line = self.getpos()[0]
        if self.block == 'script':
            self.scripts.append((self.lang, data, line))
        elif not self.block:
            start = 0
            for match in re.finditer(r'{{(.*?)}}', data, re.S):
                line += data.count('\n', start, match.start())
                start = match.start()
                self._expression(match[1], line)


def _native(tool, compiler, scripts):
    helper = Path(__file__).resolve().with_name('web_facts.cjs')
    if not tool.is_absolute():
        return None
    if compiler and (not compiler.is_absolute() or compiler.name != 'typescript.js'
                     or not compiler.is_file()):
        return None
    args = [tool, '--experimental-vm-modules', helper]
    if compiler:
        args.append(compiler)
    payload = [(lang, text) for _, lang, text, _ in scripts]
    try:
        with tempfile.TemporaryDirectory() as work:
            result = subprocess.run(args, cwd=work, env={}, input=json.dumps(payload).encode(),
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    check=True, timeout=15)
        rows = json.loads(result.stdout)
        if isinstance(rows, list) and len(rows) == len(scripts):
            return rows
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def enrich(files, facts, tool=None, compiler=None):
    scripts = []
    for source, f in facts.items():
        if source.endswith(('.html', '.css')):
            try:
                _assets(source, files, f)
            except (ValueError, AssertionError, RecursionError):
                f.gaps.setdefault('PARSE_GAP', 1)
            continue
        if not source.endswith((*symbols.JS, '.vue')):
            continue
        f.engine = 'web-static'
        try:
            text = files[source].decode('utf-8-sig')
        except UnicodeError:
            f.gaps.setdefault('PARSE_GAP', 1)
            continue
        if source.endswith('.vue'):
            vue = _Vue(source, files, f)
            try:
                vue.feed(text)
                vue.close()
            except (AssertionError, ValueError):
                f.gaps.setdefault('PARSE_GAP', 1)
                continue
            if vue.block:
                f.gaps.setdefault('PARSE_GAP', 1)
            elif vue.scripts or 'WEB_TEMPLATE_STATIC' in f.gaps:
                f.gaps.pop('UNSUPPORTED_SOURCE', None)
            parts = vue.scripts
        else:
            parts = [(source.rsplit('.', 1)[1], text, 1)]
        for lang, body, line in parts:
            _scan(body, line, source, files, f)
            scripts.append((source, lang, body, line))
    if not scripts or not tool:
        return
    results = _native(tool, compiler, scripts)
    failed = set()
    for i, (source, _, _, line) in enumerate(scripts):
        f = facts[source]
        row = results[i] if results else {}
        engine = row.get('engine')
        if engine not in ('node-syntax', 'typescript-ast'):
            code = row.get('gap')
            if code not in ('PARSE_GAP', 'WEB_COMPILER_REQUIRED'):
                code = 'WEB_NATIVE_UNAVAILABLE'
            f.gaps.setdefault(code, line + row.get('offset', 0))
            failed.add(source)
            f.engine = 'web-static'
            continue
        if source not in failed:
            f.engine = engine
        for spec, offset in row.get('imports', []):
            _dependency(source, files, f, spec, line + offset)
        for owner, name, write, offset in row.get('fields', []):
            _access(f, source if owner == 'this' else owner, name, write, line + offset)
