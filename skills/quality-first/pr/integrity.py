"""Compare review controls against the base, never against candidate receipts."""
from collections import Counter
from fnmatch import fnmatchcase
import json
from pathlib import PurePosixPath
import re
import tomllib

import testguard


_DEPENDENCIES = ('package.json', 'package-lock.json', 'pnpm-lock.yaml', 'yarn.lock',
                 'go.mod', 'go.sum', 'requirements*.txt', 'pyproject.toml', 'setup.py',
                 'poetry.lock', 'uv.lock', 'Pipfile*', 'Cargo.toml', 'Cargo.lock',
                 'pom.xml', '*.gradle', '*.gradle.kts', 'Gemfile*', 'composer.*',
                 'Package.swift', 'Package.resolved', 'pubspec.*', '*.csproj')
_CONTROLS = ('verify.*', 'check.*', 'validator.*', 'policy.*', 'Makefile', 'Jenkinsfile',
             '.gitlab-ci.yml', 'pytest.ini', 'conftest.py', 'tox.ini', 'setup.cfg',
             'jest.config.*', 'vitest.config.*', 'playwright.config.*', 'ruff.toml',
             '.eslintrc*', 'eslint.config.*', 'tsconfig*.json', '.coverage*', '.coveragerc')
_MASK = re.compile(rb'\|\|\s*(?:true\b|:|exit\s+0\b)|(?:continue-on-error|allow_failure):\s*true\b'
                   rb'|\bexit(?:\s+0\b|\(0\))|\bset\s+\+e\b')
_JS = {'.js', '.jsx', '.ts', '.tsx', '.mjs', '.cjs', '.mts', '.cts'}


def _is_test(file):
    if file.suffix not in _JS | {'.py', '.go', '.rs', '.java', '.kt', '.swift', '.rb',
                                '.cs', '.php', '.cpp', '.c', '.scala', '.dart'}:
        return False
    return (file.suffix == '.py' and file.name.startswith('test')
            or bool({'test', 'tests', '__tests__', 'spec'} & set(file.parts[:-1]))
            or bool(re.search(r'(^test(?:_|$)|[._](?:test|spec)$|Tests?$|Spec$)', file.stem)))


def business_exempt(file: PurePosixPath, data: bytes) -> bool:
    """Broad test discovery alone cannot remove an affected business path."""
    if not _is_test(file):
        return False
    if file.suffix == '.py':
        return testguard.python_suite(data)
    if file.suffix == '.go':
        return file.name.endswith('_test.go')
    # A directory named tests/spec can contain production modules too.
    return bool(re.search(r'[._](?:test|spec)$|Tests?$|Spec$', file.stem))


def _embedded_rules(name, data):
    if not data:
        return {}
    if name == 'package.json':
        config = json.loads(data.decode('utf-8-sig'))
        keys = ('scripts', 'jest', 'eslintConfig', 'nyc')
    elif name == 'pyproject.toml':
        config = tomllib.loads(data.decode('utf-8-sig')).get('tool', {})
        keys = ('pytest', 'coverage', 'ruff', 'mypy', 'tox')
    else:
        return {}
    if not isinstance(config, dict):
        raise ValueError('INVALID_CONTROL')
    return {key: config[key] for key in keys if key in config}


def _controls(path, old, new, protected):
    name = PurePosixPath(path).name
    dependency = any(fnmatchcase(name, pattern) for pattern in _DEPENDENCIES)
    if dependency:
        yield dict(code='DEPENDENCY_CHANGED', level='warn', detail='依赖声明或锁文件变化，需核对实际安装结果')
    try:
        embedded = _embedded_rules(name, old) != _embedded_rules(name, new)
    except (ValueError, RecursionError, OverflowError):
        embedded = True
    control = (embedded or path.startswith(('.github/workflows/', '.github/actions/', '.circleci/', 'ci/'))
               or any(fnmatchcase(name, pattern) for pattern in _CONTROLS)
               or any(fnmatchcase(path, pattern) for pattern in protected))
    if control:
        yield dict(code='CONTROL_CHANGED', level='gap', detail='验证器、规则或保护路径变化，需用外部基线复核')
    if (control or dependency or name.endswith('.sh')) and (
            Counter(_MASK.findall(new)) - Counter(_MASK.findall(old))):
        yield dict(code='EXIT_MASKED', level='gap', detail='疑似新增忽略失败或强制成功的处理')


def _inventory(data):
    if data is None:
        return set(), True
    try:
        lines = data.decode('utf-8-sig').splitlines()
    except UnicodeDecodeError:
        return None, False
    names = {line for line in lines if line.strip() and '\0' not in line}
    return names, bool(names) and len(names) == len(lines)


def analyze(before, after, changed, policy):
    findings = []
    manifest = policy.get('cases', 'cases.txt')
    old, valid_old = _inventory(before.get(manifest))
    new, valid_new = _inventory(after.get(manifest))
    explicit = policy.get('requireManifest', False)
    if ((explicit and (manifest not in before or manifest not in after))
            or ((manifest in changed or explicit) and (not valid_old or not valid_new))):
        findings.append(dict(path=manifest, code='CASE_LIST_INVALID', level='gap',
                             detail='清单无法读取、为空或含重复项，请核对受信版本'))
    removed = sorted(old - new) if old is not None and new is not None else []
    if removed:
        findings.append(dict(path=manifest, code='CASE_REMOVED', level='block',
                             detail='基线必测项被移除，请先独立核准迁移映射'))
    touched = []
    for path in sorted(changed):
        file = PurePosixPath(path)
        base, candidate = before.get(path, b''), after.get(path, b'')
        for row in _controls(path, base, candidate, policy.get('protected', [])):
            findings.append(dict(path=path, **row))
        if not (_is_test(file) or testguard.supplemental_path(file, file.suffix in _JS)):
            continue
        touched.append(path)
        if path not in after:
            findings.append(dict(path=path, code='TEST_REMOVED', level='gap',
                                 detail='测试文件被移除，需核对迁移和替代证据'))
            continue
        rows = testguard.delta(file, base, candidate, file.suffix in _JS, existed=path in before)
        findings.extend(dict(path=path, **row) for row in rows)
    return dict(findings=findings, removedCases=removed,
                addedCases=sorted(new - old) if valid_old and valid_new else [], touchedTests=touched)
