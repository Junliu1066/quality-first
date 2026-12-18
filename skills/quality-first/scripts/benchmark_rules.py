"""Screen a documented comparison. No path grants adoption or execution rights."""
import re

from benchmark_proof import collect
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


def blank_axes():
    return {k: {'status': 'unknown', 'evidence': label + '：待核'} for k, label in AXES.items()}


def build_index(entry, evidence_dir):
    require(entry.get('axes') == blank_axes())
    return reconstruct(entry, evidence_dir)


def reconstruct(entry, evidence_dir):
    scope = {key: value for key, value in entry.items() if key != 'axes'}
    require(PIN.fullmatch(scope['target']))
    return collect(scope, AXES, evidence_dir)


def validate(card, entry, digest, decision):
    require(isinstance(entry, dict) and set(entry) == {
        'id', 'baseline', 'decision', 'target', 'goal', 'preserve', 'stack', 'topic', 'axes'})
    require(entry['id'] == card['id'])
    require(all(text(entry[k]) for k in entry if k != 'axes'))
    require(PIN.fullmatch(entry['target']) and re.fullmatch('[0-9a-f]{64}', entry['baseline']))
    require(text(decision) and entry['decision'] == decision and entry['baseline'] == digest)
    require(entry['stack'] == card['stack'] and entry['topic'] == card['topic'])
    axes = entry['axes']
    require(isinstance(axes, dict) and set(axes) == set(AXES))
    for item in axes.values():
        require(isinstance(item, dict) and set(item) == {'status', 'evidence'})
        require(item['status'] in ('match', 'conflict', 'unknown'))


def verified_axes(entry, evidence_dir, index_sha256):
    if not evidence_dir or not index_sha256:
        return {}
    try:
        report = reconstruct(entry, evidence_dir)
    except (OSError, ValueError, RecursionError):
        return {}
    if report['indexSha256'] != index_sha256:
        return {}
    return report['comparison']['axes']


def compare(card, entry, digest, decision, *, evidence_dir=None, index_sha256=None):
    validate(card, entry, digest, decision)
    verified = verified_axes(entry, evidence_dir, index_sha256)
    conflicts, gaps = [], []
    for key, item in entry['axes'].items():
        if item['status'] == 'conflict':
            conflicts.append(key)
        elif item != verified.get(key):
            gaps.append(key)
    if card['license'] == 'NOASSERTION':
        gaps.append('upstream-license')
    if conflicts:
        return 1, {'status': 'REJECT', 'conflicts': conflicts, 'missing': gaps}
    if gaps:
        return 2, {'status': 'NEEDS_EVIDENCE', 'missing': gaps}
    return 0, {'status': 'READY_FOR_REVIEW', 'missing': []}
