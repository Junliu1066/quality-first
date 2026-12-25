"""Go syntax facts for snapshot paths; never run a candidate package or its tools."""
import atexit
from base64 import b64encode
from collections import defaultdict
from functools import lru_cache
import json
import os
from pathlib import Path
import posixpath
import re
import subprocess
from tempfile import TemporaryDirectory


@lru_cache(maxsize=1)
def _build(tool):
    # One fixed binary per CLI process. Neither snapshot enters this directory.
    if not tool.is_absolute():
        raise ValueError('absolute tool required')
    private = TemporaryDirectory(prefix='go-review-', dir='/tmp' if os.name == 'posix' else None)
    atexit.register(private.cleanup)
    root = Path(private.name)
    env = dict(HOME=str(root), TMPDIR=str(root), GOCACHE=str(root / 'cache'),
               GOENV='off', GOWORK='off', GOTOOLCHAIN='local', GO111MODULE='off',
               GOPROXY='off', GOSUMDB='off', CGO_ENABLED='0', PATH=os.defpath)
    helper = root / 'main.go'
    helper.write_bytes(Path(__file__).resolve().with_name('go_facts.go').read_bytes())
    binary = root / 'parser'
    subprocess.run([tool, 'build', '-buildvcs=false', '-o', binary, helper], cwd=root,
                   env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=90, check=True)
    return binary


def _native(tool, sources):
    binary = _build(tool)
    data = json.dumps([b64encode(src).decode('ascii') for src in sources]).encode('ascii')
    result = subprocess.run([binary], input=data, cwd=binary.parent, env={'GOMEMLIMIT': '256MiB'},
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=15)
    return json.loads(result.stdout)


_LEXEME = re.compile(r'''//[^\n]*|/\*.*?(?:\*/|\Z)|`[^`]*`?|"(?:\\.|[^"\\])*+"?|'(?:\\.|[^'\\])*+'?|
                       \w+|\+\+|--|<<=|>>=|&\^=|[+*/%&|^-]=|==|\S''', re.X | re.S)


def _lexical(data):
    """Only hints: simple declarations and selectors outside comments and strings."""
    words, lines = [], []
    line, offset = 1, 0
    text = data.decode('utf-8-sig', 'replace')
    for match in _LEXEME.finditer(text):
        if match.group().startswith(('//', '/*')):
            continue
        line += text.count('\n', offset, match.start())
        offset = match.start()
        lines.append(line)
        words.append(match.group())
    words.extend([''] * 3)
    out = dict(Package='', Imports={}, Defs={}, Refs={}, Fields=[], Access=[], Skips={}, Dynamic=0)
    scope = owner = ''
    grouped = False
    field_start = 0
    receiver_start = None
    method_name_index = None
    groups = []
    for i, line in enumerate(lines):
        word, name, kind = words[i:i + 3]
        if not i or lines[i-1] != line or words[i-1] in (';', '{'):
            field_start = i
        if word == '(':
            groups.append(i)
        elif word == ')' and groups:
            groups.pop()
        if word == 'package':
            out['Package'] = name
        if word == 'import':
            grouped = name == '('
            if not grouped:
                spec = name if name.startswith(('"', '`')) else kind
                out['Imports'][spec[1:-1]] = line
        elif grouped and word.startswith(('"', '`')):
            out['Imports'][word[1:-1]] = line
        elif word == ')':
            grouped = False
        if word == 'func' and name == '(':
            receiver_start = i + 1
        if receiver_start is not None and word == ')':
            if name.isidentifier() and kind == '(':
                out['Defs']['.' + name] = line
                method_name_index = i + 1
                scope = ''.join(words[receiver_start + 1:i]) + '.' + name
            receiver_start = None
        if word in ('func', 'type', 'var', 'const') and name.isidentifier():
            out['Defs'][name] = line
            if word == 'func':
                scope = name
            if kind == 'struct':
                owner = name
        if word == '}':
            owner = ''
        if owner and word.startswith('`'):
            field = words[field_start]
            match = re.search(r'(?:^|\s)json:"([^"]*)"', word[1:-1])
            if match and field.isidentifier() and field[0].isupper():
                out['Fields'].append(dict(Owner=owner, Name=field, Tag=match[1], Line=line))
        if word.isidentifier() and words[i-1] != '.' and i != method_name_index:
            out['Refs'].setdefault(word, line)
        if word == '.' and i and name.isidentifier():
            end = i + 2
            for opening in reversed(groups):
                if words[end] != ')':
                    break
                # In *lookup(s.Key) = value the selector is a read, not the target.
                if opening and lines[opening - 1] == lines[opening] and (
                        words[opening - 1].isidentifier() or words[opening - 1] in (')', ']')):
                    break
                end += 1
            write = words[end] in ('=', '++', '--', '+=', '-=', '*=', '/=', '%=', '&=', '|=', '^=',
                                   '<<=', '>>=', '&^=')
            start = i - 1
            while (start >= 2 and i - start < 32 and words[start-1] == '.'
                   and words[start-2].isidentifier()):
                start -= 2
            base = ''.join(words[start:i]) if words[start].isidentifier() else ''
            out['Access'].append(dict(Receiver=base, Name=name, Scope=scope,
                                      Write=write, Line=line))
            if name in ('Skip', 'Skipf', 'SkipNow') and kind == '(':
                out['Skips'][scope] = line
    return out


def _record(path, facts, row):
    for field in row['Fields'] or ():
        name, tag, line = field['Name'], field['Tag'], field['Line']
        if tag == '-':
            continue
        key, *options = tag.split(',')
        key = key or name
        facts.links.add(('field:' + key, 'write', line))
        if 'omitempty' in options or 'omitzero' in options:
            identity = field['Owner'] + '.' + name + ':' + key
            facts.signals['GO_JSON_OMIT', identity] = line
    for use in row['Access'] or ():
        facts.access(use['Receiver'], use['Name'], use['Write'], use['Line'], use['Scope'])
        # Without type checking a selector can refer to any same-package method
        # of this name, but never to the package's unqualified function.
        if not use['Write']:
            row['Refs'].setdefault('.' + use['Name'], use['Line'])
    if row['Dynamic']:
        facts.gaps['DYNAMIC_ACCESS'] = row['Dynamic']
    if path.endswith('_test.go'):
        for scope, line in row['Skips'].items():
            facts.signals['TEST_SKIPPED', scope] = line
    elif row.get('Decisions'):
        for decision in row['Decisions']:
            key = (posixpath.dirname(path), row['Package'], decision['Shape'])
            facts.decisions.setdefault(key, {}).setdefault(decision['Scope'], decision['Line'])


def _module_root(folder, modules):
    while folder and folder not in modules:
        folder = posixpath.dirname(folder)
    return folder


def _connect(files, facts, rows):
    modules = {}
    for path, data in files.items():
        if posixpath.basename(path) == 'go.mod':
            match = re.search(rb'(?m)^[ \t]*module[ \t]+"?([^"\s]+)', data)
            modules[posixpath.dirname(path)] = match[1].decode('utf8', 'replace') if match else ''
    packages = defaultdict(list)
    definitions = defaultdict(list)
    for path, row in rows.items():
        folder = posixpath.dirname(path)
        if not path.endswith('_test.go'):
            packages[folder].append(path)
        for name in row['Defs']:
            definitions[folder, row['Package'], name].append(path)
    for path, row in rows.items():
        folder, f = posixpath.dirname(path), facts[path]
        for name, line in row['Refs'].items():
            for peer in definitions.get((folder, row['Package'], name), ()):
                if peer != path and (path.endswith('_test.go') or not peer.endswith('_test.go')):
                    f.imports.setdefault(peer, line)
        root = _module_root(folder, modules)
        module = modules.get(root)
        if not module:
            continue
        for spec, line in row['Imports'].items():
            if spec != module and not spec.startswith(module + '/'):
                continue
            relative = spec[len(module) + 1:]
            if relative and any(part in ('', '.', '..') for part in relative.split('/')):
                f.gaps['UNRESOLVED_IMPORT'] = line
                continue
            target = posixpath.join(root, relative) if relative else root
            peers = packages.get(target, ())
            if not peers or _module_root(target, modules) != root:
                f.gaps['UNRESOLVED_IMPORT'] = line
                continue
            for peer in peers:
                if peer != path:
                    f.imports.setdefault(peer, line)


def enrich(files, facts, tool=None):
    paths = [p for p in files if p.endswith('.go')]
    if not paths:
        return
    native = {}
    if tool is not None:
        try:
            results = _native(tool, (files[p] for p in paths))
            native = dict(zip(paths, results, strict=True))
        except (OSError, ValueError, subprocess.SubprocessError):
            for path in paths:
                facts[path].gaps['GO_TOOL_GAP'] = 1
    rows = {}
    for path in paths:
        f = facts[path]
        if native.get(path) is not None:
            f.engine = 'go/parser'
            f.gaps.pop('UNSUPPORTED_SOURCE', None)
            rows[path] = native[path]
        else:
            f.engine = 'go-lexical'
            if path in native:
                f.gaps['PARSE_GAP'] = 1
            rows[path] = _lexical(files[path])
        _record(path, f, rows[path])
    _connect(files, facts, rows)
