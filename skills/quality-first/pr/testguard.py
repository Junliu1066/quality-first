"""Supplement assertion deltas without executing either snapshot."""
import ast
import re

import assertions
import golang
import node_checks


def python_suite(data):
    """Only plain suites qualify; mixed modules still need business evidence."""
    try:
        tree = ast.parse(data.decode('utf-8-sig'))
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return False
    found = False
    for owner in [tree, *(n for n in tree.body if isinstance(n, ast.ClassDef))]:
        for node in owner.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                continue
            if isinstance(node, ast.ClassDef) and owner is tree:
                continue
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or not node.name.startswith('test_'):
                return False
            found = True
    return found


def supplemental_path(file, javascript):
    # Extra review coverage must not exclude production paths from obligations.
    folders = set(file.parts[:-1])
    if javascript and (file.stem.endswith(('-test', '-spec')) or file.stem.startswith('test-')):
        return True
    if file.suffix in {'.kt', '.java'} and 'androidTest' in folders:
        return True
    if file.name == 'conftest.py' or folders & {'testdata', '__snapshots__'}:
        return True
    return bool(folders & {'test', 'tests', '__tests__', 'spec'}
                and folders & {'fixtures', '__fixtures__', 'data', 'snapshots'})


def _early_returns(data):
    tree = ast.parse(data.decode('utf-8-sig'))
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    for owner in [tree, *(n for n in tree.body if isinstance(n, ast.ClassDef))]:
        for case in owner.body:
            if not isinstance(case, functions) or not case.name.startswith('test'):
                continue
            checks, exits = {}, []
            pending = list(case.body)
            while pending:
                node = pending.pop()
                if isinstance(node, (*functions, ast.ClassDef, ast.Lambda)):
                    continue
                if isinstance(node, ast.Return):
                    exits.append((node.lineno, node.col_offset))
                    continue
                if isinstance(node, ast.Assert) or (
                        isinstance(node, ast.Call) and assertions._name(node).startswith('assert')):
                    key = ast.dump(node)
                    checks[key] = max(checks.get(key, (0, 0)), (node.lineno, node.col_offset))
                pending.extend(ast.iter_child_nodes(node))
            direct = next((n for n in case.body if isinstance(n, ast.Return)), None)
            yield (getattr(owner, 'name', ''), case.name), (checks, exits, direct)


def python_exits(before, after):
    # Lexical hint only. Compare within one class and case, not file-wide counts.
    old = dict(_early_returns(before))
    for key, (checks, exits, direct) in _early_returns(after):
        if not exits:
            continue
        if key not in old:
            if direct and any(pos >= (direct.end_lineno, direct.end_col_offset) for pos in checks.values()):
                yield dict(code='TEST_EARLY_RETURN', level='gap', line=direct.lineno,
                           detail='新增测试直接返回，后面的断言不会执行')
            continue
        prior, previous, _ = old[key]
        shared = checks.keys() & prior.keys()
        if not shared:
            continue
        last = max(checks[check] for check in shared)
        original = max(prior[check] for check in shared)
        early = [position for position in exits if position < last]
        if len(early) > sum(position < original for position in previous):
            yield dict(code='TEST_EARLY_RETURN', level='gap', line=min(early)[0],
                       detail='原测试断言之前出现更多返回路径，需核对断言是否仍会触发')


def _go_checks(data):
    # Only direct calls on the named *testing.T parameter. Strings and comments
    # cannot stand in for an assertion. Never combine counts across functions.
    if len(data) > 1_048_576:
        return None
    words = [m.group() for m in golang._LEXEME.finditer(data.decode('utf-8-sig', 'replace'))
             if not m.group().startswith(('//', '/*'))]
    cases = {}
    depth = 0
    active = None
    for i, word in enumerate(words):
        if word == 'func' and depth == 0 and i + 9 < len(words):
            if (words[i + 1].startswith('Test') and words[i + 2] == '('
                    and words[i + 4:i + 10] == ['*', 'testing', '.', 'T', ')', '{']):
                active, receiver = words[i + 1], words[i + 3]
                if active in cases:
                    return None
                cases[active] = 0
        elif word == '{':
            depth += 1
        elif word == '}':
            depth -= 1
            if depth == 0:
                active = None
        elif (active and depth and word == receiver and words[i - 1] != '.'
              and i + 3 < len(words) and words[i + 1] == '.' and words[i + 3] == '('
              and words[i + 2] in {'Error', 'Errorf', 'Fatal', 'Fatalf', 'Fail', 'FailNow'}):
            cases[active] += 1
    return cases if depth == 0 else None


def _go_delta(before, after):
    old, new = _go_checks(before), _go_checks(after)
    if old is None or new is None:
        return
    if old.keys() - new.keys():
        yield dict(code='TEST_REMOVED', level='gap', detail='原 Go 测试签名消失，需核对迁移或改名')
    if any(old[key] > new[key] for key in old.keys() & new.keys()):
        yield dict(code='ASSERTION_REMOVED', level='gap',
                   detail='原 Go 测试中的直接失败调用减少，需核对替代断言及故障敏感性')


def _comment_lines(text):
    # Accept only plain prose, never build constraints or tool directives.
    return [line for line in text.split('\n')
            if not re.fullmatch(r'[ \t]*//[ \t]++[\w \t,.，。]+\r?', line)]


def _single_append(old, extra, javascript):
    parsed = node_checks._tokens(extra)
    if not parsed:
        return False
    words, _, ends = parsed
    if javascript:
        if (len(words) < 9 or words[0] not in ('test', 'it') or words[1] != '('
                or words[2][0] not in "'\"" or '\\' in words[2] or words[3:7] != [',', '(', ')', '=>']
                or words[ends[1] + 1:] not in ([], [';'])):
            return False
        # A separate registration argument can change old inputs immediately.
        i = 7
        while i < ends[1]:
            if words[i] == ',':
                return False
            i = ends.get(i, i) + 1
        cases = node_checks._cases(old)
        return bool(cases and words[2][1:-1] not in cases and node_checks._cases(extra))
    if (len(words) < 11 or words[0] != 'func' or not re.fullmatch(r'Test[A-Z_]\w*', words[1])
            or words[2] != '(' or words[4:10] != ['*', 'testing', '.', 'T', ')', '{']
            or ends[9] != len(words) - 1):
        return False
    cases = _go_checks(old)
    return bool(cases and words[1] not in cases)


def _review_hint(before, after, javascript):
    # Scope hints, not semantic equivalence. Even a new callback can mutate
    # shared state, so neither hint is exempt from the execution gate.
    if max(len(before), len(after)) > 1_048_576:
        return None
    try:
        old, new = before.decode(), after.decode()
    except UnicodeDecodeError:
        return None
    if any(marker in new or marker in old for marker in ('`', '/*', '\\\n', '\\\r', '\0')):
        return None
    if _comment_lines(old) == _comment_lines(new):
        return dict(code='TEST_COMMENT_REVIEW', level='gap',
                    detail='仅发现整行注释变化，仍需核对测试工具指令及执行范围')
    if old.endswith('\n') and new.startswith(old):
        extra = after[len(before):]
        if b'//' not in extra and _single_append(before, extra, javascript):
            return dict(code='TEST_ADDITION_REVIEW', level='gap',
                        detail='原文保留，末尾疑似独立新增用例，需核对共享状态及旧用例执行')
    return None


def delta(file, before, after, javascript, *, existed):
    if existed and not before and after:
        yield dict(code='TEST_BEHAVIOR_CHANGED', level='gap', detail='原空测试或夹具新增内容，核对初始化及输入变化')
    if file.suffix == '.py':
        rows = list(assertions.python_delta(before, after))
        yield from rows
        if not any(row['code'] == 'TEST_PARSE_FAILED' for row in rows):
            yield from python_exits(before, after)
        return
    yield from assertions.other_delta(before, after, javascript)
    # TEST_ANALYSIS_LIMITED permits managed execution. Changes to an existing
    # test input must remain a separate, non-exempt finding even without a parser.
    if before and before != after:
        if file.name.endswith('_test.go'):
            yield from _go_delta(before, after)
        if javascript or file.name.endswith('_test.go'):
            hint = _review_hint(before, after, javascript)
            if hint:
                yield hint
                return
        yield dict(code='TEST_BEHAVIOR_CHANGED', level='gap',
                   detail='已有测试或夹具内容变化，需核对原输入、执行路径及断言是否保留')
