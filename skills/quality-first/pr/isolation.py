"""Validate a reviewer-exported, closed Python package. Never construct a partial export."""
import ast
import os
from pathlib import PurePosixPath
import sys
import unicodedata

from boundary import load, require
import contract
import evidence
import impact
import resources
import stacks


FIELDS = {'package', 'parentBase', 'parentTree', 'scopeBase', 'scopeTree', 'basis', 'policy',
          'dependencies', 'environment', 'conditions'}
CONDITIONS = {'offline', 'synthetic', 'credentialFree', 'bounded'}
LOCAL_GAPS = {'UNRESOLVED_IMPORT', 'RUNTIME_RESOURCE_MISSING'}


def _local_gap(path, code):
    return code in LOCAL_GAPS and path.endswith(('.js', '.mjs', '.cjs'))


def _missing_sibling(path, files):
    # `from . import child` may resolve only the initializer in the static index.
    # Do not assume the initializer provides an attribute in lieu of a module.
    if not path.endswith('.py') or b'import' not in files[path]:
        return False
    tree = ast.parse(files[path].decode('utf-8-sig'))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level and node.module is None:
            base = PurePosixPath(path).parents[node.level - 1]
            for alias in node.names:
                stem = str(base / alias.name)
                if stem + '.py' not in files and stem + '/__init__.py' not in files:
                    return True
    return False


def _pure_source(raw):
    # Absence of an import edge is not evidence of closure: open() can read a sibling,
    # and a package initializer may hide an unresolved `from . import name`.
    try:
        compile(raw, '<isolated>', 'exec', dont_inherit=True)
        tree = ast.parse(raw)
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return False
    allowed = (ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.Return, ast.If, ast.IfExp,
               ast.Assign, ast.AugAssign, ast.Expr, ast.Pass, ast.Name, ast.Constant, ast.Load, ast.Store,
               ast.List, ast.Tuple, ast.Dict, ast.Subscript, ast.Slice, ast.BinOp, ast.BoolOp, ast.UnaryOp,
               ast.Compare, ast.operator, ast.boolop, ast.unaryop, ast.cmpop)
    for node in ast.walk(tree):
        if not isinstance(node, allowed):
            return False
        if isinstance(node, ast.FunctionDef) and (node.decorator_list or node.name.startswith('__')):
            return False
        if isinstance(node, ast.Name) and node.id.startswith('__'):
            return False
    return True


def roots(args):
    paths = [args.root, args.before, args.scope_before, args.scope_after]
    resolved = [p.resolve(strict=True) for p in paths]
    if (any(p.is_symlink() for p in paths) or len(set(resolved)) != len(paths)
            or any(p.is_relative_to(q) for p in resolved for q in resolved if p != q)):
        raise ValueError('ISOLATION_BOUNDARY')
    return resolved


def _read(args, directories):
    source = args.isolation_plan
    target = source.resolve(strict=True)
    require(not source.is_symlink() and target.is_file() and target.stat().st_nlink == 1)
    require(not any(target.is_relative_to(root) for root in directories))
    plan, stamp = load(target)
    require(isinstance(plan, dict) and plan.keys() == FIELDS)
    require(isinstance(plan['package'], str) and plan['package'].isidentifier())
    contract.identifier(plan['environment'])
    if stamp != os.environ.get('QF_TRUSTED_ISOLATION_SHA256'):
        raise ValueError('ISOLATION_UNTRUSTED')
    conditions = plan['conditions']
    if (plan['environment'] != os.environ.get('QF_ISOLATION_ENVIRONMENT')
            or not isinstance(conditions, dict) or conditions.keys() != CONDITIONS
            or not all(value is True for value in conditions.values())):
        raise ValueError('ISOLATION_ENVIRONMENT')
    return plan, stamp


def _closed(files, selected, graph, prefix, policy):
    return _closure_gap(files, selected, graph, prefix, policy) is None


def _closure_gap(files, selected, graph, prefix, policy):
    # Treat the protected graph as an upper bound on authority, not a substitute for checking both trees.
    if not isinstance(graph, dict) or graph.keys() != selected.keys():
        return '依赖清单与导出文件不一致。'
    # A namespace package can acquire modules outside the export; a cached stdlib
    # module can win even if the observer inserts the export first on sys.path.
    package = prefix[:-1]
    if (unicodedata.normalize('NFKC', package) != package
            or package.casefold() in {name.casefold() for name in sys.stdlib_module_names}
            or any(str(parent / '__init__.py') not in selected for path in selected
                   for parent in PurePosixPath(path).parents if parent.parts)):
        return '仅支持有初始化文件、名称规范且不与标准库重名的 Python 包。'
    facts = stacks.index(files, {})
    for path, item in facts.items():
        if path not in selected:
            if (selected.keys() & (item.imports.keys() | item.possible_imports.keys())
                    or any(not _local_gap(path, code) for code in item.gaps)
                    or _missing_sibling(path, files)):
                return '包外依赖存在跨界引用或分析缺口，无法证明独立性。'
            continue
        if not path.endswith('.py') or not _pure_source(files[path]):
            return '隔离仅支持简单 Python 源码，不支持导入、调用、属性访问等语法或其他文件类型。'
        if (item.gaps or item.possible_imports
                or not item.imports.keys() <= selected.keys() or graph[path] != sorted(item.imports)
                or any(name != prefix[:-1] and not name.startswith(prefix) for name in item.import_names)):
            return '包内依赖不明确、越界或与清单不一致。'
    links, gaps, runtime, _ = resources.scan(files, 'candidate')
    if (any(edge['source'].startswith(prefix) for edge in links)
            or any(not _local_gap(gap['path'], gap['code']) for gap in gaps)):
        return '运行时资源存在跨界引用或分析缺口。'
    if impact.crosses_boundary(files, selected, policy, facts, runtime):
        return '发现跨包依赖、共享数据或契约关联。'
    return None


def _validate(args, directories, pair, policy, result, bundle):
    if evidence.unsafe_snapshot(pair, False, both=True):
        raise ValueError('UNSAFE_SNAPSHOT')
    child = contract.exports(*directories[2:])
    for row in result['isolated']:
        row['scopeTree'] = child['tree']
    if evidence.unsafe_snapshot(child, False, both=True):
        raise ValueError('UNSAFE_SNAPSHOT')
    plan, stamp = _read(args, directories)
    if (plan['parentBase'] != pair['base'] or plan['parentTree'] != pair['tree']
            or plan['scopeBase'] != child['base'] or plan['scopeTree'] != child['tree']
            or plan['basis'] != os.environ.get('QF_TRUSTED_BASIS_SHA256') or plan['policy'] != result['policy']):
        raise ValueError('ISOLATION_STALE')
    prefix = plan['package'] + '/'
    graph = plan['dependencies']
    if not isinstance(graph, dict) or graph.keys() != {'before', 'after', 'shared'} or graph['shared'] != []:
        raise ValueError('ISOLATION_DEPENDENCY')
    for version, mode in [('before', 'base'), ('after', 'merged')]:
        files, selected = pair[version], child[version]
        expected = {name for name in files if name.startswith(prefix)}
        if (not expected or selected.keys() != expected or any(selected[p] != files[p] for p in expected)
                or child['executables'][mode] != pair['executables'][mode] & expected):
            raise ValueError('ISOLATION_BOUNDARY')
        reason = _closure_gap(files, selected, graph[version], prefix, policy)
        if reason:
            result['_isolationDetail'] = reason
            raise ValueError('ISOLATION_DEPENDENCY')
    for rule in bundle[0]['rules']:
        path = rule['fault']['path']
        baseline = rule['fault']['op'] == 'baseline'
        if (not {rule['entry'], path, *rule['covers']} <= child['after'].keys()
                or baseline and path not in child['before']):
            raise ValueError('ISOLATION_BOUNDARY')
        # The fault round swaps a single file, not its dependency closure.
        if baseline and graph['before'][path] != graph['after'][path]:
            raise ValueError('ISOLATION_DEPENDENCY')
    result['isolationStamp'] = stamp
    return child


def prepare(args, directories, pair, policy, result, scope, bundle):
    result['isolated'] = [dict(behaviorId=item['id'], parentTree=pair['tree'], scopeTree=None,
                               state='unresolved', blockedBy=[]) for item in scope[0].values()]
    try:
        return _validate(args, directories, pair, policy, result, bundle)
    except (OSError, ValueError, TypeError, RecursionError, OverflowError) as exc:
        code = str(exc)
        if code not in {'ISOLATION_UNTRUSTED', 'ISOLATION_ENVIRONMENT', 'ISOLATION_STALE', 'ISOLATION_DEPENDENCY',
                        'ISOLATION_BOUNDARY', 'UNSAFE_SNAPSHOT'}:
            code = 'INVALID_ISOLATION'
        raise ValueError(code) from exc


def fresh(args, directories, child, result):
    try:
        return (roots(args) == directories and _read(args, directories)[1] == result['isolationStamp']
                and contract.directory(directories[2])[2] == child['base']
                and contract.directory(directories[3])[2] == child['tree'])
    except (OSError, ValueError, TypeError, RecursionError, OverflowError) as exc:
        raise ValueError('ISOLATION_STALE') from exc


def permits(item, child):
    return (item['level'] == 'warn' or item['level'] == 'gap' and _local_gap(item.get('path', ''), item['code'])
            and item['path'] not in child['before'] and item['path'] not in child['after'])


def finish(result):
    detail = result.pop('_isolationDetail', '依赖清单不完整、存在共享项或故障变体的依赖不一致。')
    for finding in result['findings']:
        if finding['code'] == 'ISOLATION_DEPENDENCY':
            finding['detail'] = detail + '请核对两版依赖，在受控离线环境用完整项目执行原生验证。'
    ids = result.get('_behaviorIds', {})
    assessment = result.get('scopeAssessment', {})
    if assessment.get('overall') == 'verified':
        assessment['overall'] = 'unresolved'
    stale = any(f['level'] == 'stale' for f in result['findings'])
    for row in result['isolated']:
        if not stale and row['behaviorId'] in assessment.get('verified', []):
            row['state'] = 'verified'
        elif not stale and row['behaviorId'] in assessment.get('violated', []):
            row['state'] = 'violated'
        else:
            row['blockedBy'] = sorted({f['code'] for f in result['findings'] if f['level'] != 'warn'
                                       and not (f['level'] == 'gap' and _local_gap(f.get('path', ''), f['code']))
                                       and ('rule' not in f or ids.get(f['rule']) == row['behaviorId'])})
    result['findings'].append(dict(code='ISOLATED_ONLY', level='gap'))
