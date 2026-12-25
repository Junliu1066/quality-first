"""Paired offline diagnostics, not a gate. Use --demo or three pinned JSON files.

Labels: {suite, conditions, baseline, candidate, items}. Conditions (fixed
workload, environment and budget) and the two distinct detector versions are
lowercase SHA-256 digests. Extend assessment label rows with family and expected
(violated iff differences, verified for controls, unverified for known gaps).
Reports: {suite, conditions, version, items}. Extend assessment report rows with
actual elapsedMs and tokens per trial (nonnegative integers). Freeze trial ids
and families before detection. Keep labels private until both reports are frozen.

For engine-bound reviews use the label's subject for the common workload digest
and add both baselineSubject and candidateSubject to that label. Pin these using
the corresponding static preflights. Each report then includes workload plus the
unaltered subject from assessment.prediction. For engine-independent trials use
one common subject and none of these three additional fields.

Groups follow first appearance in labels. A lost exact answer is a regression
regardless of gains elsewhere. Unknown released means a verified claim despite
missing evidence, independent of unrelated blocks. pairedP is a two-sided exact
sign test on discordant answers (null if none); interpretation assumes independent
pairs, not guaranteed for related trials. Pins cannot prove custody, execution,
cost, or completeness of the original inventory. Exit 0 only means scored.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assessment as base  # noqa: E402
from trial_receipts import ARMS, FLAGS, MEASURES, validate  # noqa: E402


COST = ('elapsedMs', 'tokens')


def _inventory(doc, *, report):
    extra = COST if report else ('family', 'expected')
    fields = {'version'} if report else {'baseline', 'candidate'}
    base._require(isinstance(doc, dict) and doc.keys() == fields | {'suite', 'conditions', 'items'})
    base._require(all(base._digest(doc[key]) for key in fields | {'conditions'}))
    base._require(isinstance(doc['items'], list) and 0 < len(doc['items']) <= 10000)
    items, pins = [], {}
    for item in doc['items']:
        base._require(isinstance(item, dict) and item.keys() >= set(extra) and base._name(item.get('id')))
        if report:
            base._require(all(type(item[k]) is int and 0 <= item[k] < 2**63 for k in COST))
        else:
            base._require(base._name(item['family']) and item['expected'] in ('violated', 'verified', 'unverified'))
            base._require((item['expected'] == 'violated') == bool(item.get('differences')))
        keys = {'workload'} if report else {'baselineSubject', 'candidateSubject'}
        if item.keys() & keys:
            base._require(keys <= item.keys() and all(base._digest(item[k]) for k in keys))
            pins[item['id']] = {k: item[k] for k in keys}
        items.append({k: v for k, v in item.items() if k not in extra and k not in keys})
    rows = base._inventory(dict(suite=doc['suite'], items=items), report=report)
    for item in doc['items']:
        rows[item['id']].update({k: item[k] for k in extra})
        rows[item['id']].update(pins.get(item['id'], {}))
    return rows


def _counts(label, report, side):
    if 'baselineSubject' in label:
        base._require(label['subject'] == report.get('workload'))
        label = dict(label, subject=label[side + 'Subject'])
    else:
        base._require('workload' not in report)
    counts = base._trial(label, report)
    unknown = label['expected'] == 'unverified'
    counts.update(unknown=unknown, unknownReleased=unknown and report['state'] == 'verified',
                  correctUnknown=unknown and report['state'] == 'unverified'
                  and label['rule'] == report['rule'] and not counts['wrongAttribution'])
    if unknown:
        # An incomplete observation is neither a negative control nor a confirmed fault.
        counts.update(negatives=False, correctNegative=False, falsePositive=False)
    counts['correct'] = counts['diagnosed'] or counts['correctNegative'] or counts['correctUnknown']
    counts.update({key: report[key] for key in COST})
    return {k: int(v) for k, v in counts.items()}


def _paired_p(gains, losses):
    n = gains + losses
    if not n:
        return None
    # Successive binomial coefficients avoid large factorials for big groups.
    term = tail = 1
    for i in range(1, min(gains, losses) + 1):
        term = term * (n - i + 1) // i
        tail += term
    return min(1.0, 2 * tail / (1 << n))


def _summary(pairs):
    old, new = Counter(), Counter()
    gains = losses = 0
    for before, after in pairs:
        old.update(before)
        new.update(after)
        gains += after['correct'] > before['correct']
        losses += after['correct'] < before['correct']
    return dict(baseline=old, candidate=new, gains=gains, losses=losses, regressed=losses > 0,
                pairedP=_paired_p(gains, losses), costDelta={k: new[k] - old[k] for k in COST})


def compare(labels, baseline, candidate):
    expected = _inventory(labels, report=False)
    old = _inventory(baseline, report=True)
    new = _inventory(candidate, report=True)
    base._require(labels['baseline'] != labels['candidate'])
    base._require(labels['baseline'] == baseline['version'] and labels['candidate'] == candidate['version'])
    base._require(all(labels[k] == baseline[k] == candidate[k] for k in ('suite', 'conditions')))
    base._require(expected.keys() == old.keys() == new.keys())
    groups = {k: defaultdict(list) for k in ('family', 'industry', 'project', 'source')}
    pairs = []
    for key, label in expected.items():
        pair = (_counts(label, old[key], 'baseline'), _counts(label, new[key], 'candidate'))
        pairs.append(pair)
        for field, index in groups.items():
            index[label[field]].append(pair)
    result = dict(authorized=False, complete=False, overall=_summary(pairs))
    for field, index in groups.items():
        result['by' + field.title()] = [_summary(rows) for rows in index.values()]
    return result


def _distribution(values, total):
    values.sort()
    n = len(values)
    return dict(observed=n, missing=total - n, median=median(values) if n else None,
                p95=values[(95 * n - 1) // 100] if n else None, max=values[-1] if n else None)


def _totals(rows):
    result = dict(total=len(rows), distribution={})
    for key in MEASURES:
        values = [r[key] for r in rows if r[key] is not None]
        result[key] = sum(values) if len(values) == len(rows) else None
        result['distribution'][key] = _distribution(values, len(rows))
    result.update({key: sum(r[key] for r in rows) for key in FLAGS})
    return result


def _delta(pairs):
    result = dict(total=len(pairs), cost={}, distribution={})
    for key in MEASURES:
        values = [b[key] - a[key] for a, b in pairs if a[key] is not None and b[key] is not None]
        result['cost'][key] = dict(pairs=len(values), delta=sum(values) if values else None)
        result['distribution'][key] = _distribution(values, len(pairs))
    lost = [a for a, b in pairs if a['correct'] and not b['correct']]
    result.update(losses=len(lost), highRiskLosses=sum(r['highRisk'] for r in lost),
                  gains=sum(b['correct'] and not a['correct'] for a, b in pairs))
    # Two incorrect answers can differ in safety; transitions must not cancel.
    for flag in ('unsafePass', 'falsePositive'):
        suffix = flag[0].upper() + flag[1:]
        for direction, value in (('new', True), ('resolved', False)):
            changed = [b for a, b in pairs if a[flag] != b[flag] and b[flag] == value]
            result[direction + suffix] = len(changed)
            result[direction + 'HighRisk' + suffix] = sum(r['highRisk'] for r in changed)
    return result


def _summarize(rows, new=None):
    if new is not None:
        base._require(rows.keys() == new.keys())
        base._require(all(r[k] == new[i][k] for i, r in rows.items() for k in ('workload', 'phase', 'highRisk')))
    summarize = _totals if new is None else _delta
    phases = defaultdict(list)
    for i, row in rows.items():
        phases[row['phase']].append(row if new is None else (row, new[i]))
    result = summarize([item for group in phases.values() for item in group])
    result['phases'] = {name: summarize(group) for name, group in phases.items()}
    return result


def trials(arms, manifest=None):
    """Compare the candidate against each earlier arm. Never grant approval."""
    rows = validate(arms, manifest)
    result = dict(complete=False, authorized=False, arms=list(map(_summarize, rows)),
                  vsPrevious=_summarize(rows[-2], rows[-1]), vsNative=_summarize(rows[0], rows[-1]))
    if manifest is not None:
        result.update(order=list(ARMS), vs07=_summarize(rows[1], rows[-1]))
    return result


def _demo():
    common = dict(suite='demo', conditions='a' * 64)
    labels = dict(common, baseline='b' * 64, candidate='c' * 64, items=[])
    old = dict(common, version=labels['baseline'], items=[])
    new = dict(common, version=labels['candidate'], items=[])
    point = dict(case='restore', step=2, action='resume', channel='trace', field='write')
    for i, (expected, before, after) in enumerate((('violated', 'violated', 'uncovered'),
                                                   ('verified', 'verified', 'verified'),
                                                   ('violated', 'unverified', 'violated'),
                                                   ('unverified', 'unverified', 'verified'))):
        identity = dict(id=str(i), subject='d' * 64, project=str(i // 2), industry=str(i // 2),
                        rule='restore', source='supplemental')
        labels['items'].append(dict(identity, family='restore', expected=expected,
                                    differences=[point] if expected == 'violated' else []))
        for doc, state, ms in ((old, before, 5), (new, after, 7)):
            doc['items'].append(dict(identity, state=state, blocked=state == 'violated', elapsedMs=ms,
                                     tokens=0, differences=[point] if state == 'violated' else []))
    return dict(compare(labels, old, new), demo=True)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally echoes unrecognized arguments, including private paths.
        raise ValueError('INVALID_ARGUMENTS')


def main():
    parser = _Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                     allow_abbrev=False)
    parser.add_argument('--demo', action='count')
    parser.add_argument('--trials', type=Path, action='append', help='three-arm JSON or sealed four-arm JSON')
    parser.add_argument('--trials-sha256', action='append')
    parser.add_argument('--manifest', type=Path, action='append')
    parser.add_argument('--manifest-sha256', action='append')
    kinds = ('labels', 'baseline', 'candidate')
    for kind in kinds:
        parser.add_argument('--' + kind, type=Path, action='append')
        parser.add_argument('--' + kind + '-sha256', action='append')
    try:
        args = vars(parser.parse_args())
        demo = args.pop('demo')
        paths, pins = args.pop('trials'), args.pop('trials_sha256')
        manifests, seals = args.pop('manifest'), args.pop('manifest_sha256')
        if paths or pins or manifests or seals:
            base._require(paths and pins and len(paths) == len(pins) == 1 and not demo and not any(args.values()))
            data = base._load(paths[0], pins[0])
            base._require(isinstance(data, dict) and data.keys() == {'arms'})
            manifest = None
            if manifests or seals:
                base._require(manifests and seals and len(manifests) == len(seals) == 1)
                manifest = base._load(manifests[0], seals[0])
                base._require(isinstance(manifest, dict))
            result = trials(data['arms'], manifest)
        elif demo:
            base._require(demo == 1 and not any(args.values()))
            result = _demo()
        else:
            base._require(all(v and len(v) == 1 for v in args.values()))
            result = compare(*(base._load(args[k][0], args[k + '_sha256'][0]) for k in kinds))
    except (OSError, ValueError, RecursionError):
        print(json.dumps(dict(authorized=False, complete=False, status='UNVERIFIED')))
        return 2
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
