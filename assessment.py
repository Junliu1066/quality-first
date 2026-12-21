"""Offline comparison, not a gate. Run with python3 -IB assessment.py --help.

A custodian pins labels before detection. The detector gets only trial metadata
and freezes reports independently before either file goes to the scorer. Pins
bind bytes, not custody, chronology, execution or the truth of a claimed source.

Both files: {suite, items: [{id, project, industry, subject, rule, source,
differences: [{case, step, action, channel, field}]}]}. Use unique trial ids
per rule and source, subject = review fingerprint, steps start at 1. Empty
label differences mean a negative control. Reports additionally require blocked
(boolean) and state (violated iff differences, verified, uncovered, unverified).
Sources: native, ai, supplemental, manual, static. Group ordinals follow first
appearance in labels. Scores measure diagnostic claims, not proof of execution.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re


SOURCES = ('native', 'ai', 'supplemental', 'manual', 'static')
IDENTITY = ('id', 'project', 'industry', 'subject')
POINT = ('case', 'step', 'action', 'channel', 'field')
LIMIT = 4 * 1024 * 1024


def _require(valid):
    if not valid:
        raise ValueError('INVALID_ASSESSMENT')


def _name(value):
    return isinstance(value, str) and 0 < len(value) <= 256 and value.isprintable() and value == value.strip()


def _digest(value):
    return isinstance(value, str) and re.fullmatch('[a-f0-9]{64}', value)


def _point(row):
    _require(isinstance(row, dict) and row.keys() == set(POINT))
    _require(type(row['step']) is int and row['step'] > 0)
    _require(all(_name(row[k]) for k in POINT if k != 'step'))
    return tuple(row[k] for k in POINT)


def _inventory(doc, *, report):
    _require(isinstance(doc, dict) and doc.keys() == {'suite', 'items'} and _name(doc['suite']))
    _require(isinstance(doc['items'], list) and 0 < len(doc['items']) <= 10000)
    keys = {*IDENTITY, 'rule', 'source', 'differences'}
    if report:
        keys.update(('state', 'blocked'))
    result = {}
    for row in doc['items']:
        _require(isinstance(row, dict) and row.keys() == keys)
        _require(all(_name(row[k]) for k in (*IDENTITY, 'rule')) and _digest(row['subject']))
        _require(row['id'] not in result and row['source'] in SOURCES)
        points = row['differences']
        _require(isinstance(points, list))
        coords = frozenset(map(_point, points))
        _require(len(coords) == len(points))
        if report:
            _require(type(row['blocked']) is bool and row['state'] in ('violated', 'verified', 'uncovered', 'unverified'))
            _require((row['state'] == 'violated') == bool(coords))
        result[row['id']] = dict(row, differences=coords)
    return result


def prediction(review, *, id, project, industry, rule):
    """Project a trusted review JSON object without reading labels. Never infer
    native, manual or AI detections from plan provenance or passing tests.
    """
    subject = review['subject']
    _require(_digest(subject) and all(_name(v) for v in (id, project, industry, rule)))
    business = review.get('business', {})
    _require(not business or business.get('subject') == subject)
    rows = business.get('rules', [])
    _require(len({r['id'] for r in rows}) == len(rows))
    row = next((r for r in rows if r['id'] == rule), None)
    result = dict(id=id, project=project, industry=industry, subject=subject, rule=rule,
                  source='supplemental', state='uncovered', blocked=review['status'] == 'BLOCK', differences=[])
    if row is None:
        return result
    result['state'] = 'unverified'
    if (review['status'] == 'STALE' or business.get('executed') is not True
            or row.get('differencesTruncated', False) is not False
            or 'OBSERVER_INCOMPLETE' in row.get('gaps', [])
            or row['source'] not in ('contract', 'user', 'precedent')):
        return result
    if (row['state'] == 'verified' and not row['differences'] and not row['gaps']
            and row['sensitivity'] == 'distinguished'):
        result['state'] = 'verified'
    elif row['state'] == 'violated' and review['assessment']['business'] == 'violated':
        # Collapse repeat observations, not different steps or side effects.
        points = {_point({k: d[k] for k in POINT}) for d in row['differences']
                  if d['phase'] in ('candidate', 'repeat')}
        if points:
            result.update(state='violated', differences=[dict(zip(POINT, p, strict=True)) for p in sorted(points)])
    return result


def _trial(label, report):
    _require(all(label[k] == report[k] for k in IDENTITY))
    positive = bool(label['differences'])
    diagnosis = report['state'] == 'violated'
    same = label['rule'] == report['rule'] and label['differences'] == report['differences']
    attributed = label['source'] == report['source']
    hit = positive and same and attributed
    return dict(total=1, positives=positive, negatives=not positive, predictions=diagnosis,
                diagnosed=hit, missed=positive and not hit, falsePositive=not positive and diagnosis,
                correctNegative=not positive and same and attributed and report['state'] == 'verified',
                wrongAttribution=not attributed, unrelatedBlock=report['blocked'] and not (positive and same),
                wrongDiagnosis=positive and diagnosis and not same, uncovered=report['state'] == 'uncovered',
                unverified=report['state'] == 'unverified')


def _ratio(n, d):
    return dict(numerator=n, denominator=d, value=n / d if d else None)


def _summary(c):
    return dict(c, precision=_ratio(c['diagnosed'], c['predictions']), recall=_ratio(c['diagnosed'], c['positives']),
                falsePositiveRate=_ratio(c['falsePositive'], c['negatives']),
                mapped=_ratio(c['total'] - c['uncovered'], c['total']),
                coverage=_ratio(c['total'] - c['uncovered'] - c['unverified'], c['total']),
                accuracy=_ratio(c['diagnosed'] + c['correctNegative'], c['total']))


def score(labels, reports):
    """Compare already frozen documents. Misses include abstentions on positives.
    Other flags overlap, e.g. an unrelated block can also be an uncovered miss.
    """
    predictions = _inventory(reports, report=True)
    expected = _inventory(labels, report=False)
    _require(labels['suite'] == reports['suite'] and expected.keys() == predictions.keys())
    projects, industries, sources = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter)
    total = Counter()
    for key, label in expected.items():
        counts = {k: int(v) for k, v in _trial(label, predictions[key]).items()}
        for group in (total, projects[label['project']], industries[label['industry']], sources[label['source']]):
            group.update(counts)
    for source in SOURCES:
        if source not in sources:
            sources[source].update(dict.fromkeys(total, 0))
    return dict(authorized=False, complete=False, overall=_summary(total),
                byProject=[_summary(c) for c in projects.values()], byIndustry=[_summary(c) for c in industries.values()],
                bySource={s: _summary(sources[s]) for s in SOURCES})


def _unique(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs))
    return result


def _load(file, pin):
    _require(_digest(pin) and file.is_file() and not file.is_symlink())
    with file.open('rb') as stream:
        data = stream.read(LIMIT + 1)
    _require(len(data) <= LIMIT and hashlib.sha256(data).hexdigest() == pin)
    return json.loads(data.decode('utf-8'), object_pairs_hook=_unique)


def _demo():
    # Public replay matrix: expectations and claims are specified separately.
    point = dict(case='boundary', step=2, action='resume', channel='visible', field='position')
    labels, reports = [], []
    for i, (source, defect, state, blocked) in enumerate((
            ('supplemental', True, 'violated', True), ('manual', False, 'verified', False),
            ('static', False, 'violated', False), ('native', True, 'uncovered', True),
            ('ai', True, 'unverified', False), ('ai', True, 'violated', True))):
        identity = dict(id=str(i), project=str(i % 2), industry=str(i % 2), subject='a' * 64, rule='restore')
        labels.append(dict(identity, source=source, differences=[point] if defect else []))
        reports.append(dict(identity, source='native' if i == 5 else source, blocked=blocked, state=state,
                            differences=[point] if state == 'violated' else []))
    return dict(score(dict(suite='demo', items=labels), dict(suite='demo', items=reports)), demo=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                     allow_abbrev=False)
    parser.add_argument('--demo', action='store_true')
    for kind in ('labels', 'reports'):
        parser.add_argument('--' + kind, type=Path)
        parser.add_argument('--' + kind + '-sha256')
    args = parser.parse_args()
    try:
        inputs = [args.labels, args.labels_sha256, args.reports, args.reports_sha256]
        if args.demo:
            _require(not any(inputs))
            result = _demo()
        else:
            _require(all(inputs))
            reports = _load(args.reports, args.reports_sha256)
            _inventory(reports, report=True)
            result = score(_load(args.labels, args.labels_sha256), reports)
    except (OSError, ValueError, RecursionError):
        print(json.dumps(dict(authorized=False, complete=False, status='UNVERIFIED')))
        return 2
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
