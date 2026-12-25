"""How to use a reference, independently of how well it matched a query."""
from collections import Counter, defaultdict
from datetime import date
import re

from practice_catalog import LICENSES, RECHECK_DAYS


HOW_TO_USE = ('用 ask 核对本项目的对象、时点和失败语义，按 avoid 排除不适用情形。'
              '沿 source 查实现，沿 test 查断言，位置不代表已运行。把 probe 改成本项目的反例，另验正常与拒绝，独立读回结果。')


def _gaps(card, today):
    age = (today - date.fromisoformat(card['checked'])).days
    if age < 0:
        yield 'futureCheck'
    elif age > RECHECK_DAYS:
        yield 'expired'
    if not re.fullmatch('[a-f0-9]{40}', card['ref']):
        yield 'movingRef'
    if not card.get('test'):
        yield 'missingTest'
    if card['license'] not in LICENSES or not card.get('licenseUrl'):
        yield 'licenseUnverified'


def usage(card, *, today):
    if card.get('kind') == 'synthetic-comparison':
        return dict(mode='counterexample-only', note='本地推演；source 只指向灵感来源，不是上游行为或测试。')
    gaps = list(_gaps(card, today))
    if card['crossStack']:
        return dict(mode='counterexample-only', gaps=gaps, note='跨栈只借失败机制，在本项目重建实验。')
    if card['level'] not in ('verified', 'practice') or gaps:
        return dict(mode='verify-first', gaps=gaps, note='先核对固定版本、实现、配对测试和许可；缺项不作样板。')
    return dict(mode='reference-position', note='可参照已静态核读的实现和测试位置；迁移仍须本项目实证。')


def _sample(rows):
    return dict(count=len(rows), examples=rows[:3])


def _overlaps(cards):
    topics, lessons, questions = defaultdict(dict), defaultdict(list), defaultdict(dict)
    for card in cards:
        key, ask, probe, avoid = card['id'], card['ask'], card['probe'], card['avoid']
        # Sample distinct variants, not three copies of the first one.
        topics[card['topic']].setdefault(avoid, key)
        lessons[ask, probe, avoid].append(key)
        questions[ask].setdefault((probe, avoid), key)

    boundaries = []
    for topic, group in sorted(topics.items()):
        if len(group) > 1:
            boundaries.append(dict(topic=topic, cards=[dict(id=k, avoid=a) for a, k in list(group.items())[:3]]))
    duplicates = [ids[:3] for ids in lessons.values() if len(ids) > 1]
    conflicts = [list(group.values())[:3] for group in questions.values() if len(group) > 1]
    return dict(differentBoundaries=_sample(boundaries), duplicates=_sample(duplicates),
                potentialConflicts=_sample(conflicts),
                criteria='按组计数：同 topic 不同 avoid 分开看；ask/probe/avoid 全同查重复；同 ask 不同 probe 或 avoid 待复核。只比原文，不判语义冲突。')


def audit(cards, comparisons, *, today):
    """Only installed, validated material belongs here. Comparisons have no upstream test of their own."""
    levels = Counter(c['level'] for c in cards)
    issues = defaultdict(list)
    for card in cards:
        for gap in _gaps(card, today):
            issues[gap].append(card['id'])
    guides = sum(c['inspiredBy'].startswith('guide:') for c in comparisons)
    return dict(asOf=today.isoformat(), checked=cards[0]['checked'], recheckDays=RECHECK_DAYS,
                upstream=dict(projects=len({c['repo'].lower() for c in cards}), cards=len(cards),
                              levels={level: levels[level] for level in ('navigation', 'verified', 'practice')},
                              families=dict(Counter(c['family'] for c in cards)),
                              pinned=len(cards) - len(issues['movingRef']), withTest=len(cards) - len(issues['missingTest'])),
                comparisons=dict(cards=len(comparisons), fromGuides=guides, fromUpstream=len(comparisons) - guides),
                gaps={key: _sample(issues[key]) for key in
                      ('expired', 'futureCheck', 'movingRef', 'missingTest', 'licenseUnverified')},
                scope='缺口按上游卡计，可重叠；非固定提交可能移动，缺测试位置不等于上游没有测试。推演另计；未联网、未执行测试。',
                **_overlaps(cards + comparisons))
