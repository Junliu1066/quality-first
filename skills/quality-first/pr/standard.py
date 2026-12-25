"""Render a portable draft from an explicitly scoped project and reviewed examples."""
import argparse
from hashlib import sha256
from pathlib import Path, PurePosixPath
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import inspection_facts
import inspection_scope
import integrity
from boundary import load, require
from outbound_files import path_rules, safe_name
from project_profile import inspect_project
from privacy import classify


def _line(text):
    require(isinstance(text, str) and text.strip() and len(text) <= 240 and text.isprintable())
    require(not classify(text) and not any(mark in text for mark in '`[]<>|'))
    return text


def _example(row, files):
    example = row.get('example')
    if not example:
        return '无合格样板，先核实本项目行为。'
    source, test = example['source'], example['test']
    for path in (source, test):
        require(re.fullmatch(r'[\w./+-]{1,200}', path) and not path_rules(path))
        safe_name(path)
        if not files.get(path) or sha256(files[path]).hexdigest() != example['pins'][path]:
            return '样板缺失或已变，重新核验。'
    if (source == test or inspection_facts._test_only(source, files[source])
            or not integrity._is_test(PurePosixPath(test)) or example['decision'] != 'reviewed'
            or not re.fullmatch('[0-9a-f]{64}', example['evidence'])):
        return '样板未核实或与承诺冲突，不采纳。'
    return (f"已审材料指向 `{source}` 与 `{test}`（本次未运行）；依据 `{example['evidence']}`。"
            f"可借鉴：{_line(example['reuse'])}；不适用：{_line(example['avoid'])}。")


def draft(root, context=None):
    profile = inspect_project(root, strict_root=True)
    scope = inspection_scope.capture(root, 'checkup')
    files = scope['after']
    snapshot = scope['identities']['tree']
    facts = inspection_facts.collect(None, files, set(files))
    counts = facts['inventory']
    lines = ['# 项目质量约定（草案，未经批准）', '',
             '沿用项目现行规范；缺项参照技能 `references/QUALITY.md`，由宿主核实业务依据和原生测试。',
             '技术线索：' + '、'.join(profile['languages'] + profile['frameworks']) if profile['languages'] else '未确认技术栈。',
             f"发现 {counts['discovered']} 项；实现候选 {counts['candidates']}，仅测试 {counts['testsOnly']}。"]
    for path in ('docs/quality/QUALITY.md', 'QUALITY.md', 'AGENTS.md', 'CONTRIBUTING.md', 'Makefile',
                 'pyproject.toml', 'package.json', 'go.mod'):
        if path in files:
            lines.append(f'- 先对照 `{path}`，沿用适用规范和必测项。')
    if profile['partial'] or scope['gaps'] or facts['gaps'] or scope['excluded']:
        lines.append('有未覆盖对象，不能据此排除旁路。')
    if not counts['candidates']:
        lines.append('未识别业务实现；只记录目标，不推断架构或推荐样板。')
    elif not context:
        lines.append('待补：业务依据、入口及旁路、决策、写入、读回、拒绝与正常邻项。')
    else:
        require(context['snapshot'] == snapshot)
        rules = context['rules']
        require(isinstance(rules, list) and 0 < len(rules) <= 128)
        seen = set()
        for row in rules:
            key = row['id']
            require(re.fullmatch(r'[A-Z][A-Z0-9-]{1,39}', key) and key not in seen)
            seen.add(key)
            lines.extend(['', f"## {key} · {_line(row['revision'])} · 依据：{_line(row['basis'])}",
                          ' → '.join(_line(row[k]) for k in ('entry', 'decision', 'writer', 'readback')),
                          f"- 另一入口：{_line(row['alternate'])}；例外：{_line(row['except'])}",
                          f"- 目标：{_line(row['target'])}；保持：{_line(row['neighbor'])}",
                          f"- 拒绝：{_line(row['negative'])}；禁止：{_line(row['forbid'])}",
                          '- ' + _example(row, files)])
    require(inspection_scope.fresh(scope, root, 'checkup'))
    lines.append(f"\n核对快照：`{snapshot}`。正式保存前另核授权和原有约定。")
    return '\n'.join(lines)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('root', type=Path)
    parser.add_argument('--context', type=Path)
    parser.add_argument('--sha256')
    args = parser.parse_args()
    try:
        context = None
        if args.context:
            require(not args.context.resolve().is_relative_to(args.root.resolve()))
            context, digest = load(args.context)
            require(context and digest == args.sha256)
        print(draft(args.root, context))
    except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError):
        sys.exit('草案未生成：核对授权目录、外部材料、指纹与快照。')
