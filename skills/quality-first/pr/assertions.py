"""Static test deltas. Never import a test or treat its presence as a receipt."""
import ast
from collections import Counter
import re

import node_checks


_SKIP = {'skip', 'skipif', 'skipIf', 'skipUnless', 'skipTest', 'SkipTest', 'xfail',
         'expectedFailure', 'importorskip'}
_JS_SKIP = re.compile(r'\b(?:x(?:it|test|describe)|(?:it|test|describe)\s*\.\s*'
                      r'(?:only|skip|todo|fixme))\s*\(\s*(?:[\'"`][^\'"`\n]*[\'"`])?')


def _name(node):
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ''


def _vacuous(node):
    if isinstance(node, ast.Pass):
        return True
    if isinstance(node, ast.Return):
        return node.value is None or isinstance(node.value, ast.Constant)
    if isinstance(node, ast.Expr):
        call = node.value
        if (isinstance(call, ast.Call) and not call.keywords and call.args
                and all(isinstance(arg, ast.Constant) for arg in call.args)):
            if _name(call) == 'assertEqual' and len(call.args) == 2:
                return call.args[0].value == call.args[1].value
            if _name(call) in ('assertTrue', 'assertFalse') and len(call.args) == 1:
                return bool(call.args[0].value) == (_name(call) == 'assertTrue')
        return isinstance(node.value, ast.Constant)
    if not isinstance(node, ast.Assert):
        return False
    test = node.test
    if isinstance(test, ast.Constant):
        return bool(test.value)
    return (isinstance(test, ast.Compare) and len(test.ops) == 1
            and isinstance(test.ops[0], ast.Eq) and isinstance(test.left, ast.Constant)
            and isinstance(test.comparators[0], ast.Constant)
            and test.left.value == test.comparators[0].value)


def _empty(body):
    for statement in body:
        if not _vacuous(statement):
            return False
        if isinstance(statement, ast.Return):
            break
    return True


def _tests(data):
    tree = ast.parse(data.decode('utf-8-sig'))
    tests = {}
    for owner in [tree, *(n for n in tree.body if isinstance(n, ast.ClassDef))]:
        for node in owner.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not node.name.startswith('test'):
                continue
            key = (getattr(owner, 'name', ''), node.name)
            if key in tests:
                raise ValueError('AMBIGUOUS_TEST')
            decorators = getattr(owner, 'decorator_list', []) + node.decorator_list
            skips = Counter(ast.dump(d) for d in decorators if _name(d) in _SKIP)
            checks = Counter()
            trivial = Counter()
            for item in ast.walk(node):
                if (isinstance(item, ast.Assert) or (isinstance(item, ast.Expr)
                        and isinstance(item.value, ast.Call))) and _vacuous(item):
                    trivial[ast.dump(item)] += 1
                if isinstance(item, ast.Call) and _name(item) in _SKIP:
                    skips[ast.dump(item)] += 1
                if isinstance(item, ast.Assert) or (
                        isinstance(item, ast.Call) and _name(item).startswith('assert')):
                    checks[ast.dump(item)] += 1
            tests[key] = (node.lineno, _empty(node.body), skips, checks, trivial)
    return tests, tree


def _plain_addition(node, owner, added):
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    if (getattr(owner, 'name', ''), node.name) not in added:
        return False
    # Defaults, annotations and decorators can run while the old suite is loading.
    args = node.args
    parameters = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
    return not (node.decorator_list or args.defaults or any(args.kw_defaults) or node.returns
                or getattr(node, 'type_params', None) or any(p and p.annotation for p in parameters))


def _independent_additions(original, added):
    # A plain def still binds its name at import time. Keep additions visible
    # if old code binds or reads that name, including through a class attribute.
    if not added:
        return set()
    used = set()
    for node in ast.walk(original):
        if isinstance(node, ast.alias):
            if node.name == '*':
                return set()
            used.add(node.asname or node.name.partition('.')[0])
        elif isinstance(node, ast.Name):
            used.add(node.id)
        elif isinstance(node, ast.Attribute):
            used.add(node.attr)
        elif isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            used.add(node.name)
    return {key for key in added if key[1] not in used}


def _existing_code(tree, added):
    # Additive tests are fine. Compare all other code, including fixtures, guards,
    # input preparation and early returns, not just the spelling of each assertion.
    for owner in [tree, *(n for n in tree.body if isinstance(n, ast.ClassDef))]:
        owner.body = [n for n in owner.body if not _plain_addition(n, owner, added)]
    return ast.dump(tree)


def python_delta(before, after):
    try:
        old, original = _tests(before)
        new, candidate = _tests(after)
        independent = _independent_additions(original, new.keys() - old.keys())
        changed = before and _existing_code(original, set()) != _existing_code(candidate, independent)
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        yield dict(code='TEST_PARSE_FAILED', level='gap', detail='无法可靠解析或区分测试定义')
        return
    if changed:
        yield dict(code='TEST_BEHAVIOR_CHANGED', level='gap',
                   detail='已有测试或夹具的执行逻辑有变，核对原断言能否实际触发')
    for key in sorted(old.keys() - new.keys()):
        yield dict(code='TEST_REMOVED', level='gap', line=old[key][0],
                   detail='基线测试定义消失，需核对迁移和替代证据')
    for key, (line, empty, skips, checks, trivial) in new.items():
        _, was_empty, old_skips, old_checks, old_trivial = old.get(
            key, (0, False, Counter(), Counter(), Counter()))
        if empty and not was_empty:
            yield dict(code='TEST_EMPTY', level='block', line=line, detail='新增空测试体或恒真断言')
        elif not empty and trivial - old_trivial:
            yield dict(code='ASSERTION_TRIVIAL', level='gap', line=line, detail='新增恒真断言，需核对实际业务结果')
        if skips - old_skips:
            yield dict(code='TEST_SKIPPED', level='gap', line=line, detail='新增跳过或预期失败标记')
        if old_checks - checks:
            yield dict(code='ASSERTION_CHANGED', level='gap', line=line,
                       detail='原断言被删除或替换，需独立核验等价性')


def other_delta(before, after, javascript):
    yield dict(code='TEST_ANALYSIS_LIMITED', level='gap',
               detail='仅比对常见跳过、断言和早退，未核验语义' if javascript else '仅识别测试路径，未核验用例和断言')
    if javascript:
        yield from node_checks.delta(before, after)
        old = Counter(_JS_SKIP.findall(before.decode('utf-8', 'replace')))
        new = Counter(_JS_SKIP.findall(after.decode('utf-8', 'replace')))
        if new - old:
            yield dict(code='TEST_SKIPPED', level='gap', detail='疑似新增跳过或只运行部分测试')
