"""Read-only prompts for a requested change review or a whole-project checkup."""
import argparse
import ast
from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import inspection_facts
import inspection_scope
import integrity
import review
from outbound_files import path_rules
from qf_version import RELEASE


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # An invalid invocation may contain private paths or pasted content.
        raise ValueError('INVALID_SCOPE')


def options(argv):
    parser = Parser(allow_abbrev=False, description='只读线索，不执行被查项目，也不批准合并。')
    parser.add_argument('mode', choices=('daily', 'checkup'), help='日常改动复核 / 显式项目体检')
    parser.add_argument('root', type=Path)
    parser.add_argument('--worktree', action='store_true', help='本地 HEAD 与工作树')
    for flag, hint in [('before', '独立旧目录'), ('base', '预演的目标提交'), ('head', '候选提交，默认 HEAD'),
                       ('result', '实际合并提交，须同时指定两亲'), ('expect', '之前的快照标识')]:
        parser.add_argument('--' + flag, action='append', help=hint)
    parser.add_argument('--locations', action='store_true', help='本机查看安全的相对位置')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    for flag in ('before', 'base', 'head', 'result', 'expect'):
        values = getattr(args, flag)
        if values is not None:
            if len(values) != 1 or not values[0].strip():
                raise ValueError('INVALID_SCOPE')
            setattr(args, flag, values[0])
    if args.expect and not re.fullmatch('[0-9a-f]{64}', args.expect):
        raise ValueError('INVALID_SCOPE')
    return args


def _empty():
    return dict(schema='qf-inspection/1', release=RELEASE, mode=None, scope=None, subject=None,
                advisory=True, executed=False, authorized=False, complete=False, identities={},
                changed=[], affected=[], blocks=[], gaps=[], gapFiles=[], excluded={}, coverage=[], areas=[],
                evidence=[], links=[], questions=[], merge=None, objectCoverage=None)


def _labels(show):
    @lru_cache(maxsize=8192)
    def label(name):
        if (show and re.fullmatch(r'[\w ./+@-]{1,240}', name) and not path_rules(name)
                and not {'', '.', '..'}.intersection(name.split('/'))):
            return name
        return 'file-' + hashlib.sha256(name.encode()).hexdigest()[:12]
    return label


def _merge(scope, affected, against_head, label, report):
    target, topic = scope['targetChanges'], scope['topicChanges']
    overlap = (affected & target) | (against_head & topic) | (target & topic)
    resolution = scope.get('resultOnly')
    if scope['after'] is None:
        report['blocks'].append('MERGE_CONFLICT')
    elif scope['kind'] == 'result':
        if scope['identities']['previewTree'] is None:
            report['gaps'].append('REVIEW_CONFLICT_RESOLUTION')
        elif scope['identities']['previewTree'] != scope['identities']['tree']:
            report['gaps'].append('RESULT_DIFFERS_FROM_PREVIEW')
    return dict(targetChanges=sorted(map(label, target)), topicChanges=sorted(map(label, topic)),
                interactions=sorted(map(label, overlap)), conflicts=sorted(map(label, scope['conflicts'])),
                resultOnly=None if resolution is None else sorted(map(label, resolution)))


def _controls(before, after, changed, parent, report, label):
    items = integrity.analyze(before, after, changed, {'protected': ['AGENTS.md', '*/AGENTS.md',
                                                                  'SKILL.md', '*/SKILL.md']})
    for row in items['findings']:
        if row['level'] == 'block':
            report['blocks'].append(row['code'])
        elif row['level'] == 'gap':
            report['gaps'].append(row['code'])
        report['evidence'].append(dict(code=row['code'], path=label(row['path']), line=row.get('line'),
                                       related=[], snapshot='current' if row['path'] in after else parent))


def _compare(before, after, changed, parent, report, label, views):
    facts = inspection_facts.collect(before, after, changed)
    if before is None:
        report['inventory'] = facts['inventory']
    else:
        _controls(before, after, changed, parent, report, label)
    report['gaps'].extend(facts['gaps'])
    report['gapFiles'].extend(map(label, facts['gapFiles']))
    report['coverage'].extend(dict(c, against=parent) for c in facts['coverage'])
    if views is not None:
        for snapshot, view in facts['views'].items():
            objects = view['objects']
            for item in objects:
                item['path'] = label(item['path'])
            views.append(dict(snapshot=parent if snapshot == 'base' else 'current', against=parent,
                              affected=len(objects) if parent else None, **view))
    for row in facts['evidence']:
        side = parent if row['snapshot'] == 'base' else 'current'
        item = dict(code=row['code'], path=label(row['path']), snapshot=side,
                    line=row.get('line'), related=sorted(map(label, row['related'])))
        if 'recoveryReason' in row:
            item['recoveryReason'] = row['recoveryReason']
        report['evidence'].append(item)
    for edge in facts['links']:
        side = parent if edge.get('snapshot') == 'base' else 'current'
        report['links'].append(dict(source=label(edge['source']), consumer=label(edge['consumer']),
                                    kind=edge['kind'], line=edge.get('line'), snapshot=side))
    return facts['affected']


def _unique(rows):
    return list({json.dumps(row, sort_keys=True): row for row in rows}.values())


# Ask about observable consequences, not the presence of a preferred pattern.
PROMPTS = {
    'merge': ('即使两边分别可用，合并后一个入口的输出也可能不再满足另一端的约定。',
              '在双方与合并树回放相同输入，对比类型、写入次数、旧调用方和手工解决的差异。'),
    'recovery': ('保护或等待可能影响其他入口；到期不等于恢复。没有新请求时，谁负责核实或通知？',
                 '确认读写是否针对同一限制。停流至核实与升级期限，查独立邻项、越权派发和迟到成功；重开后核实原业务能继续，交付不明不重放。'),
    'state': ('多处访问同名状态。先确认是否为同一对象，旧结果是否可能覆盖新决定？',
              '暂停先发请求，依次让后发成功和失败，再放开旧结果，独立读回目标和另一个对象。'),
    'decision': ('相似判断可能是同一规则遗漏了入口，也可能是应当独立变化的两项承诺。',
                 '只改一项条件，用边界前、等于、之后的样本对照各入口和历史结果；不因同值就合并。'),
    'structure': ('依赖形成回路。只替换一个实现，调用方是否也被迫修改？',
                  '沿依赖边确认返回路径，单独构建相关模块并替换一个依赖；仅凭导入环不要求拆分。'),
    'checks': ('验证条件或依赖发生变化，原有检查可能不再覆盖同一行为。',
               '对照外部固定清单、输入和实际断言，用原故障确认仍会在预期位置失败。'),
}
CATEGORIES = {'RECOVERY': 'recovery', 'TIME_BOUND': 'recovery', 'FAILURE_GUARD': 'recovery',
              'MULTIPLE_WRITERS': 'state', 'SHARED_STATE': 'state', 'DUPLICATE_DECISION': 'decision',
              'DECISION_DIVERGENCE': 'decision', 'DEPENDENCY_CYCLE': 'structure'}


def _same_python(before, after, changed):
    # Suppress ordinary suggestions for comment-only patches. Never suppress
    # protected test/control findings, the inventory, or review of directives.
    if not changed or not all(p.endswith('.py') and p in before and p in after for p in changed):
        return False
    try:
        def tree(raw):
            return ast.dump(ast.parse(raw.decode('utf-8-sig'), type_comments=True))
        return all(len(before[p]) <= 262144 and len(after[p]) <= 262144 and tree(before[p]) == tree(after[p])
                   for p in changed)
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return False


def _questions(report, quiet):
    groups = {}
    if report['merge']:
        merge = report['merge']
        paths = merge['conflicts'] or merge['resultOnly'] or merge['interactions']
        if paths:
            groups['merge'] = paths[:3]
    for row in report['evidence']:
        key = CATEGORIES.get(row['code'], 'checks')
        if quiet and key != 'checks':
            continue
        if key == 'recovery' and not row.get('recoveryReason'):
            continue
        locations = groups.setdefault(key, [])
        side = '' if row['snapshot'] == 'current' else row['snapshot'] + ' · '
        name = side + row['path'] + (':' + str(row['line']) if row['line'] else '')
        if name not in locations and len(locations) < 3:
            locations.append(name)
    return [dict(topic=k, where=groups[k], why=why, probe=probe)
            for k, (why, probe) in PROMPTS.items() if k in groups]


def inspect(args, report):
    opts = dict(before=Path(args.before) if args.before else None, worktree=args.worktree,
                base=args.base, head=args.head, result=args.result)
    scope = inspection_scope.capture(args.root, args.mode, **opts)
    label = _labels(args.locations)
    report.update(mode=args.mode, scope=scope['kind'], identities=scope['identities'],
                  excluded=scope['excluded'], gaps=list(scope['gaps']), changed=sorted(map(label, scope['changed'])))
    report['build'] = review._build()
    identity = [report['schema'], report['build'], args.mode, scope['kind'], scope['identities'],
                scope['rootStamp'], scope.get('indexStamp'),
                sorted(scope['gaps']), scope['excluded']]
    report['subject'] = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    if args.expect and args.expect != report['subject']:
        report['gaps'].append('SUBJECT_CHANGED')
        return
    affected, other = set(), set()
    views = [] if args.json else None
    after = scope['after']
    if after is not None:
        if args.mode == 'checkup' and not after:
            report['gaps'].append('EMPTY_PROJECT')
        parent = None if args.mode == 'checkup' else 'base'
        affected = _compare(scope['before'], after, scope['changed'], parent, report, label, views)
        if args.mode == 'checkup' and after:
            counts = report['inventory']
            if not counts['analyzed']:
                report['gaps'].append('NO_ANALYZED_CODE')
            elif not counts['candidates'] and any(integrity._is_test(PurePosixPath(p)) for p in after):
                report['gaps'].append('NO_PRODUCTION_CODE')
        if scope['topicFiles'] is not None:
            other = _compare(scope['topicFiles'], after, scope['topicDelta'], 'head', report, label, views)
            report['againstHead'] = sorted(map(label, other))
        if 'originalFiles' in scope:
            _controls(scope['originalFiles'], after, scope['originalDelta'], 'ancestor', report, label)
        folders = Counter(p.partition('/')[0] if '/' in p else '.' for p in affected)
        report['areas'] = [dict(area=label(k) if k != '.' else '.', files=v) for k, v in sorted(folders.items())]
        report['affected'] = sorted(map(label, affected))
    if scope['kind'] in ('preview', 'result'):
        report['merge'] = _merge(scope, affected, other, label, report)
    if 'INDEX_CONFLICT' in report['gaps']:
        report['blocks'].append('INDEX_CONFLICT')
    if not inspection_scope.fresh(scope, args.root, args.mode, **opts):
        report['gaps'].append('SUBJECT_CHANGED')
        return
    if views:
        report['objectCoverage'] = dict(unit='file', basis='static-only', businessEvidence=False,
                                        excluded=scope['excluded'], views=views,
                                        note='inventory 按快照清点；日常只列变动与关联，via 为首个纳入依据。'
                                             '体检不推断变动影响。排除按根计；静态线索不代表业务实证。')
    report['evidence'] = _unique(report['evidence'])
    report['links'] = _unique(report['links'])
    quiet = scope['kind'] in ('export', 'worktree') and _same_python(scope['before'], after, scope['changed'])
    report['questions'] = _questions(report, quiet)


def summary(data):
    title = {'daily': '日常开发复核', 'checkup': '项目体检'}.get(data['mode'], '未受理')
    print(f"{title} · {data['status']}｜只读静态线索，未运行项目，不代表验收或合并许可。")
    print(f"范围：{data['scope'] or '未确定'}，改动 {len(data['changed'])} 项，覆盖或关联 {len(data['affected'])} 项。")
    if counts := data.get('inventory'):
        print('发现 {discovered} 个文件，静态分析 {analyzed} 个。按归属：仅测试 {testsOnly}，'
              '实现候选 {candidates}，未确认 {unknown}。'.format(**counts))
        if not counts['candidates']:
            print('未识别到业务实现，不能评价业务行为。')
    if data['merge']:
        scope = data['merge']
        print('实际合并提交' if data['scope'] == 'result' else '仅预演，未合并',
              f"｜目标变更 {len(scope['targetChanges'])} 项，候选变更 {len(scope['topicChanges'])} 项，"
              f"可能相互影响 {len(scope['interactions'])} 项。")
    elif data['mode'] == 'checkup' and data['areas']:
        print('目录分组：' + '、'.join(f"{r['area']} {r['files']}" for r in data['areas'][:5])
              + ('，其余见 --json。' if len(data['areas']) > 5 else '。'))
    if data['mode'] == 'checkup' or data['scope'] in ('worktree', 'export'):
        print('Git 目录不含被忽略的新文件；动态调用、实际部署和用户结果需另验。')
    for field, name in [('blocks', '阻断'), ('gaps', '待核实')]:
        if data[field]:
            print(name + '：' + '、'.join(data[field]))
    if data['excluded']:
        print('排除：' + '、'.join(f'{k} {v}' for k, v in sorted(data['excluded'].items())))
    if data['gapFiles']:
        print('分析受限：' + '、'.join(data['gapFiles'][:3]) + f"（共 {len(data['gapFiles'])} 项）")
    if data['gaps']:
        print('下一步：' + data['next'])
    for q in data['questions'][:3]:
        print(f"- {q['why']} {'、'.join(q['where'])}\n  验证：{q['probe']}")
    if len(data['questions']) > 3:
        print('其余线索见 --json。')
    if not data['questions'] and not data['blocks']:
        if data['evidence'] or data['links']:
            print(f"保留 {len(data['evidence'])} 条线索、{len(data['links'])} 条关联，尚未形成优先问题；详见 --json。")
        else:
            print('未提取到可用线索；不能据此排除风险。')
    if data['subject']:
        print('快照：' + data['subject'])


def main(argv):
    report = _empty()
    try:
        args = options(argv)
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', SyntaxWarning)
            inspect(args, report)
    except (KeyError, TypeError, OSError, ValueError, RuntimeError, OverflowError) as error:
        known = {'INVALID_SCOPE', 'PRIVATE_TREE', 'RESULT_PARENT_MISMATCH', 'TREE_LIMIT', 'SCAN_LIMIT',
                 'NO_BASELINE', 'INVALID_SNAPSHOT', 'UNSAFE_TREE_PATH', 'UNSUPPORTED_TREE_ENTRY',
                 'SNAPSHOT_LIMIT', 'NOT_ROOT', 'SHALLOW_REPOSITORY', 'NO_COMMON_ANCESTOR', 'INVALID_REF',
                 'GIT_UNVERIFIED', 'UNSUPPORTED_REPOSITORY', 'AMBIGUOUS_ANCESTOR', 'UNSAFE_WORKTREE'}
        report['gaps'].append(str(error) if str(error) in known else 'INSPECTION_INCOMPLETE')
    report['blocks'] = sorted(set(report['blocks']))
    report['gaps'] = sorted(set(report['gaps']))
    report['gapFiles'] = sorted(set(report['gapFiles']))
    if report['gaps']:
        guidance = {'INVALID_SCOPE': '日常选一种基线：--worktree、--before 或 --base；体检只给项目根。',
                    'SUBJECT_CHANGED': '检查对象已变，请重新固定快照并复查。',
                    'NO_ANALYZED_CODE': '没有可解析的项目代码。请核对所选目录和技术栈，另查实际业务入口。',
                    'NO_PRODUCTION_CODE': '可复核测试本身；请补充被测实现，或核实未确认文件中的业务入口。',
                    'RESULT_PARENT_MISMATCH': '请提供真实合并提交及其有序双亲。变基或压缩合并请另核差异。',
                    'RESULT_DIFFERS_FROM_PREVIEW': '核对实际合并与预演不同的位置，重跑组合场景。',
                    'REVIEW_CONFLICT_RESOLUTION': '从实际结果逐项核实两边原意，不沿用冲突前的结果。',
                    'NO_BASELINE': '未找到提交。请指定独立导出作为基线，不自动改做全项目检查。'}
        report['next'] = next((v for k, v in guidance.items() if k in report['gaps']),
                              '核实可读范围与缺证位置，必要时分模块提供脱敏副本，跨模块调用需另验。')
    code = 1 if report['blocks'] else 3 if 'SUBJECT_CHANGED' in report['gaps'] else 2 if report['gaps'] else 0
    report['status'] = ('OBSERVED', 'BLOCK', 'UNVERIFIED', 'STALE')[code]
    if '--json' in argv:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        summary(report)
    return code


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
