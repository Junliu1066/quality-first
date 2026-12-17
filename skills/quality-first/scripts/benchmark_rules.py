"""Screen a documented comparison. No path grants adoption or execution rights."""
import re

from boundary import require
from memory_learning import PIN

AXES = {
    'origin': '来源、许可与维护',
    'fit': '用户目标、运行约束和失败语义',
    'boundary': '决策归属、依赖方向和写入所有者',
    'behavior': '反例、正常对照和邻接行为',
    'evolution': '变更范围、迁移代价及简单替代方案',
    'risk': '权限、并发、失败恢复及副作用',
}


def text(value):
    return isinstance(value, str) and value.isprintable() and 0 < len(value.strip()) <= 512


def compare(card, entry, digest, decision):
    require(isinstance(entry, dict) and set(entry) == {
        'id', 'baseline', 'decision', 'target', 'goal', 'preserve', 'stack', 'topic', 'axes'})
    require(entry['id'] == card['id'])
    require(all(text(entry[k]) for k in entry if k != 'axes'))
    require(PIN.fullmatch(entry['target']) and re.fullmatch('[0-9a-f]{64}', entry['baseline']))
    require(text(decision) and entry['decision'] == decision and entry['baseline'] == digest)
    require(entry['stack'] == card['stack'] and entry['topic'] == card['topic'])
    axes = entry['axes']
    require(isinstance(axes, dict) and set(axes) == set(AXES))
    conflicts, gaps = [], []
    for key, item in axes.items():
        require(isinstance(item, dict) and set(item) == {'status', 'evidence'})
        require(item['status'] in ('match', 'conflict', 'unknown') and text(item['evidence']))
        if item['status'] != 'unknown':
            require(not item['evidence'].strip().endswith('待核'))
        if item['status'] == 'conflict':
            conflicts.append(key)
        elif item['status'] == 'unknown':
            gaps.append(key)
    if card['license'] == 'NOASSERTION':
        gaps.append('upstream-license')
    if conflicts:
        return 1, {'status': 'REJECT', 'conflicts': conflicts, 'missing': gaps}
    if gaps:
        return 2, {'status': 'NEEDS_EVIDENCE', 'missing': gaps}
    return 0, {'status': 'READY_FOR_REVIEW', 'missing': []}
