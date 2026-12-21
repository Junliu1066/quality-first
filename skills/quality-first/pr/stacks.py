"""Build a per-snapshot index without loading a project, its plugins or its configuration."""
from collections import Counter
import hashlib
import os
from pathlib import Path

from benchmark_match import STACKS
import database
import frontend
import golang
import python_facts
import relations
from symbols import extract


LANGUAGES = STACKS | {
    '.sql': 'sql', '.ddl': 'sql', '.tsx': 'typescript', '.jsx': 'javascript',
    '.kts': 'kotlin', '.dart': 'dart', '.ex': 'elixir', '.exs': 'elixir',
    '.rb': 'ruby', '.cs': 'csharp', '.php': 'php', '.scala': 'scala', '.lua': 'lua',
    '.c': 'c', '.cpp': 'cpp', '.h': 'c', '.hpp': 'cpp', '.m': 'objc', '.mm': 'objc',
    '.svelte': 'svelte', '.sh': 'shell', '.bash': 'shell', '.r': 'r', '.pl': 'perl',
    '.html': 'html', '.css': 'css', '.scss': 'css', '.graphql': 'graphql', '.proto': 'protobuf',
}
DOCS = {'.md', '.rst', '.adoc'}
# The optional library is executable code. A path or version string alone isn't a trust pin.
TS_593 = '3ae902c92cc44dace175c0e69e13a4b0899f6983c6121d76b9ab8dd5795e7675'


def language(path):
    suffix = Path(path).suffix.lower()
    if suffix in DOCS:
        return None
    if suffix in {'.json', '.yml', '.yaml', '.toml', '.ini', '.xml', '.lock', '.mod', '.sum', '.txt'}:
        return 'configuration'
    return LANGUAGES.get(suffix, 'other')


def _outside(path, roots):
    try:
        actual = path.resolve(strict=True)
        if (path.is_absolute() and actual.is_file() and actual.stat().st_nlink == 1
                and not any(actual.is_relative_to(root) for root in roots)):
            return actual
    except (OSError, RuntimeError):
        pass
    raise ValueError('UNTRUSTED_TOOL')


def _system(name, roots):
    # Never search PATH, the candidate's node_modules, a shell shim or a project-specific SDK.
    for parent in ('/usr/bin', '/opt/homebrew/bin', '/usr/local/bin', '/usr/local/go/bin'):
        path = Path(parent) / name
        if path.is_file() and os.access(path, os.X_OK):
            return _outside(path, roots)
    return None


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def tools(args, roots):
    if not args.deep:
        return {}
    result = {name: _system(name, roots) for name in ('go', 'node')}
    if args.typescript:
        compiler = _outside(args.typescript, roots)
        if compiler.name != 'typescript.js' or digest(compiler) != TS_593:
            raise ValueError('UNTRUSTED_TOOL')
        result['typescript'] = compiler
    return result


def index(files, tools):
    facts = {p: extract(p, files) for p in sorted(files)}
    python_facts.enrich(files, facts)
    golang.enrich(files, facts, tools.get('go'))
    frontend.enrich(files, facts, tools.get('node'), tools.get('typescript'))
    database.enrich(files, facts)
    relations.enrich(files, facts)
    for path, item in facts.items():
        if 'node' in tools and not tools['node'] and item.engine == 'web-static':
            item.gaps.setdefault('WEB_NATIVE_UNAVAILABLE', 1)
        if 'go' in tools and not tools['go'] and path.endswith('.go'):
            item.gaps.setdefault('GO_TOOL_GAP', 1)
        if item.engine == 'none' and language(path) not in (None, 'configuration'):
            item.gaps.setdefault('UNSUPPORTED_SOURCE', 1)
    return facts


def coverage(affected, old, new):
    counts = Counter((language(p), item.engine) for p in affected if language(p)
                     for item in [new.get(p) or old[p]])
    embedded = sum(language(p) != 'sql' and any(key.startswith('table:')
                   for index in (old, new) if p in index for key, _, _ in index[p].links) for p in affected)
    if embedded:
        counts['sql', 'embedded-sql'] += embedded
    return [dict(stack=stack, engine=engine, files=count) for (stack, engine), count in sorted(counts.items())]


def differences(name, prior, current):
    previous = prior.signals if prior else {}
    signals = current.signals if current else {}
    if prior and not current and name.lower().endswith(('.sql', '.ddl')):
        yield dict(code='SQL_CHANGE_REMOVED', level='gap', path=name, snapshot='base')
    # An added function has no old callers to migrate. Removal and signature changes do.
    for (code, key), line in previous.items():
        if code == 'PY_SIGNATURE' and (code, key) not in signals:
            yield dict(code=code, level='warn', path=name, line=line, snapshot='base')
    for (code, key), line in signals.items():
        if code == 'PY_SIGNATURE' or (code, key) in previous:
            continue
        level = 'gap' if code in {'SQL_DESTRUCTIVE', 'SQL_FULL_WRITE', 'TEST_SKIPPED'} else 'warn'
        yield dict(code=code, level=level, path=name, line=line, snapshot='candidate')
    if prior and current and prior.gaps.keys() - current.gaps.keys():
        yield dict(code='BASE_ANALYSIS_GAP', level='gap', path=name, snapshot='base')
