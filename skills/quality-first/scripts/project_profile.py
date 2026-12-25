"""Bounded, read-only project hints. Never import, evaluate or return project text."""
import json
import os
from pathlib import Path
import re
import stat
import sys
import tomllib
from xml.etree import ElementTree

from benchmark_proof import directory

_MAX_ENTRIES = 12000
_MAX_DEPTH = 18
_MAX_MANIFESTS = 64
_MAX_BYTES = 128 * 1024
_SKIP = set('node_modules vendor build dist out target pods deriveddata venv __pycache__ '
            'coverage generated secrets credentials keys test tests __tests__ androidtest '
            'spec specs docs examples fixtures __fixtures__ testdata'.split())
_LANG = {suffix: language for language, suffixes in {
    'javascript': 'js jsx mjs cjs', 'typescript': 'ts tsx mts cts', 'python': 'py pyw',
    'kotlin': 'kt kts', 'java': 'java', 'go': 'go', 'swift': 'swift', 'rust': 'rs',
    'c': 'c', 'cpp': 'cc cpp cxx hpp', 'csharp': 'cs', 'ruby': 'rb', 'php': 'php',
    'dart': 'dart', 'scala': 'scala', 'sql': 'sql',
}.items() for suffix in suffixes.split()}
_SIGNALS = set('order payment refund subscription billing inventory checkout pricing discount auth '
               'session migration cache queue retry webhook sync upload search notification ai '
               'websocket chat export plugin'.split())
_FRAMEWORKS = set('react react-native next vue nuxt angular svelte express nestjs electron tauri '
                  'django fastapi flask sqlalchemy spring spring-boot compose room gin grpc '
                  'flutter rails laravel'.split())
_PLATFORMS = {'android', 'ios', 'macos', 'desktop', 'web', 'node'}
_STORES = {'sqlite', 'postgres', 'mysql', 'redis', 'mongodb'}
_GROUPS = dict(languages=set(_LANG.values()), frameworks=_FRAMEWORKS,
               platforms=_PLATFORMS, stores=_STORES, signals=_SIGNALS)
_MANIFESTS = {'package.json', 'pyproject.toml', 'requirements.txt', 'go.mod', 'pom.xml',
              'build.gradle', 'build.gradle.kts', 'Package.swift', 'Cargo.toml', 'composer.json',
              'Gemfile', 'pubspec.yaml'}
_DEPS = {
    'package.json': {
        'react': 'react web', 'react-dom': 'react web', 'react-native': 'react-native',
        'next': 'next web', 'vue': 'vue web', 'nuxt': 'nuxt web', '@angular/core': 'angular web',
        'svelte': 'svelte web', 'electron': 'electron desktop', '@tauri-apps/api': 'tauri desktop',
        'express': 'express node', '@nestjs/core': 'nestjs node', 'typescript': 'typescript',
        'better-sqlite3': 'sqlite', 'sqlite3': 'sqlite', 'pg': 'postgres', 'mysql2': 'mysql',
        'redis': 'redis', 'ioredis': 'redis', 'mongodb': 'mongodb', 'mongoose': 'mongodb',
    },
    'python': {
        'django': 'django', 'fastapi': 'fastapi', 'flask': 'flask', 'sqlalchemy': 'sqlalchemy',
        'psycopg': 'postgres', 'psycopg2': 'postgres', 'psycopg2-binary': 'postgres',
        'asyncpg': 'postgres', 'aiosqlite': 'sqlite', 'pymysql': 'mysql', 'mysqlclient': 'mysql',
        'redis': 'redis', 'pymongo': 'mongodb', 'grpcio': 'grpc',
    },
    'go.mod': {
        'github.com/gin-gonic/gin': 'gin', 'google.golang.org/grpc': 'grpc',
        'github.com/jackc/pgx/v5': 'postgres', 'github.com/lib/pq': 'postgres',
        'github.com/go-sql-driver/mysql': 'mysql', 'github.com/redis/go-redis/v9': 'redis',
        'modernc.org/sqlite': 'sqlite', 'github.com/mattn/go-sqlite3': 'sqlite',
        'go.mongodb.org/mongo-driver': 'mongodb',
    },
    'jvm': {
        'org.springframework.boot': 'spring-boot', 'org.springframework': 'spring',
        'com.android.application': 'android', 'com.android.library': 'android',
        'androidx.room': 'room android sqlite', 'org.jetbrains.kotlin.android': 'kotlin android',
        'org.jetbrains.kotlin.jvm': 'kotlin', 'org.postgresql': 'postgres', 'com.mysql': 'mysql',
        'org.xerial:sqlite-jdbc': 'sqlite', 'org.mongodb': 'mongodb', 'io.grpc': 'grpc',
    },
    'Cargo.toml': {'tauri': 'tauri desktop', 'rusqlite': 'sqlite', 'redis': 'redis'},
    'composer.json': {'laravel/framework': 'laravel'},
}


def _tokens(stem):
    split = re.sub(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])', ' ', stem)
    return set(re.findall('[a-z]+', split.lower()))


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _table(value):
    if not isinstance(value, dict):
        raise ValueError
    return value


def _python_deps(text, name):
    if name == 'requirements.txt':
        lines = text.splitlines()
    else:
        config = tomllib.loads(text)
        lines = _table(config.get('project', {})).get('dependencies', [])
        if not isinstance(lines, list):
            raise ValueError
        poetry = _table(_table(config.get('tool', {})).get('poetry', {}))
        lines.extend(_table(poetry.get('dependencies', {})))
    for line in lines:
        if not isinstance(line, str):
            raise ValueError
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        dep = re.match(r'([\w.-]+)\s*(?=$|[\[<>=!~@;#(])', line)
        if not dep:
            raise ValueError
        yield dep[1].lower().replace('_', '-')


def _go_deps(text):
    block = False
    module = False
    for raw in text.splitlines():
        words = raw.partition('//')[0].split()
        if not words:
            continue
        if block and words == [')']:
            block = False
        elif not block and words == ['require', '(']:
            block = True
        elif block or words[0] == 'require':
            dep = words if block else words[1:]
            if len(dep) != 2 or not dep[1].startswith('v'):
                raise ValueError
            yield dep[0]
        elif words[0] == 'module' and len(words) == 2:
            module = True
    if not module or block:
        raise ValueError


def _without_comments(text):
    # Consume even a broken comment to EOF once, rather than retrying every opener.
    def strip(match):
        if match[0].startswith('/*') and not match[0].endswith('*/'):
            raise ValueError
        return ' '

    return re.sub(r'/\*.*?(?:\*/|\Z)|//[^\n]*', strip, text, flags=re.S)


def _jvm_deps(text, name):
    if name == 'pom.xml':
        if '<!DOCTYPE' in text:
            raise ValueError
        project = ElementTree.fromstring(text)
        if project.tag.split('}')[-1] != 'project':
            raise ValueError
        for item in project.findall('./{*}dependencies/{*}dependency') + project.findall('./{*}parent'):
            group = item.findtext('{*}groupId', '').strip()
            artifact = item.findtext('{*}artifactId', '').strip()
            if group and artifact:
                yield group + ':' + artifact
    else:
        # Only literal dependency/plugin declarations, not general Gradle code.
        clean = _without_comments(text)
        yield from re.findall(r'''(?:^|[;{\n])[ \t]*(?:implementation|api|runtimeOnly|id)[ \t]*(?:\([ \t]*)?["']([^"'\n]+)["']''', clean)


def _manifest(name, text):
    if '\x00' in text:
        raise ValueError
    mapping = _DEPS.get(name, {})
    if name in ('package.json', 'composer.json'):
        obj = _table(json.loads(text, object_pairs_hook=_unique))
        keys = ('dependencies', 'devDependencies', 'peerDependencies', 'optionalDependencies')
        if name == 'composer.json':
            keys = ('require',)
            yield 'php'
        packages = set()
        for key in keys:
            for dep, version in _table(obj.get(key, {})).items():
                if not isinstance(version, str):
                    raise ValueError
                packages.add(dep)
        for dep in packages:
            if dep == 'react' and 'react-native' in packages:
                yield 'react'
            else:
                yield from mapping.get(dep, '').split()
    elif name in ('pyproject.toml', 'requirements.txt'):
        yield 'python'
        for dep in _python_deps(text, name):
            yield from _DEPS['python'].get(dep, '').split()
    elif name == 'go.mod':
        yield 'go'
        for dep in _go_deps(text):
            yield from mapping.get(dep, '').split()
    elif name == 'Cargo.toml':
        yield 'rust'
        for dep in _table(tomllib.loads(text).get('dependencies', {})):
            yield from mapping.get(dep, '').split()
    elif name == 'Gemfile':
        yield 'ruby'
        if re.search(r'''(?m)^[ \t]*gem[ \t]+["']rails["']''', text):
            yield 'rails'
    elif name == 'pubspec.yaml':
        yield 'dart'
        if re.search(r'(?m)^ +flutter: *\r?\n +sdk: *flutter\b', text):
            yield 'flutter'
    elif name == 'Package.swift':
        yield 'swift'
        clean = _without_comments(text)
        for platforms in re.findall(r'\bplatforms\s*:\s*\[([^\]]*)\]', clean):
            for platform in re.findall(r'\.(iOS|macOS)\b', platforms):
                yield platform.lower()
    else:
        if name == 'pom.xml':
            yield 'java'
        if name.endswith('.kts'):
            yield 'kotlin'
        for dep in _jvm_deps(text, name):
            group, _, artifact = dep.partition(':')
            if group.startswith('androidx.compose.'):
                yield from ('compose', 'android')
            yield from _DEPS['jvm'].get(group, '').split()
            yield from _DEPS['jvm'].get(group + ':' + artifact.partition(':')[0], '').split()


def _read_manifest(parent, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _MAX_BYTES:
            raise ValueError
        data = stream.read(_MAX_BYTES + 1)
        if len(data) != info.st_size:
            raise ValueError
        return set(_manifest(name, data.decode('utf-8-sig')))


def _signals(tokens):
    return (tokens | {t.removesuffix('s') for t in tokens}) & _SIGNALS


def _filename(name):
    stem, _, suffix = name.rpartition('.')
    tokens = _tokens(stem)
    if tokens & {'test', 'tests', 'spec', 'mock', 'fixture', 'generated'}:
        return set()
    tags = {'AndroidManifest.xml': {'android'}, 'Gemfile': {'ruby'},
            'tauri.conf.json': {'tauri', 'desktop'}, 'tsconfig.json': {'typescript'}}.get(name, set())
    if suffix in _LANG:
        tags.add(_LANG[suffix])
    if suffix in ('vue', 'svelte'):
        tags.update((suffix, 'web'))
    if suffix in ('html', 'css'):
        tags.add('web')
    if tags:
        tags.update(_signals(tokens))
    return tags


def physical_name(path: Path) -> Path:
    """Accept macOS system aliases, not links chosen by an inspected project."""
    path = path.absolute()
    if sys.platform == 'darwin' and path.parts[1:2] in (('var',), ('tmp',)):
        path = Path('/private').joinpath(*path.parts[1:])
    return path


def inspect_project(root: Path, *, strict_root=False) -> dict:
    """Inspect just the selected directory; fail closed on incomplete observations."""
    tags = set()
    entries = manifests = 0
    partial = False

    def visit(path, parent, depth):
        nonlocal entries, manifests, partial
        if depth > _MAX_DEPTH:
            partial = True
            return
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            with os.scandir(fd) as children:
                for child in children:
                    if entries >= _MAX_ENTRIES:
                        partial = True
                        return
                    entries += 1
                    name = child.name
                    if name.startswith('.') or name.lower() in _SKIP:
                        continue
                    try:
                        if child.is_dir(follow_symlinks=False):
                            tags.update(_signals(_tokens(name)))
                            visit(name, fd, depth + 1)
                        elif not child.is_file(follow_symlinks=False):
                            partial = True
                        elif name in _MANIFESTS:
                            if manifests >= _MAX_MANIFESTS:
                                partial = True
                                continue
                            manifests += 1
                            tags.update(_read_manifest(fd, name))
                        else:
                            tags.update(_filename(name))
                    except (OSError, ValueError, RecursionError, OverflowError, ElementTree.ParseError):
                        partial = True
        finally:
            os.close(fd)

    try:
        with directory(physical_name(root)) as selected:
            visit('.', selected, 0)
    except (OSError, ValueError, NotImplementedError, AttributeError):
        if strict_root:
            raise ValueError('unavailable module') from None
        partial = True
    return {key: sorted(tags & values) for key, values in _GROUPS.items()} | {'partial': partial}
