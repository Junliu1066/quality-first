"""Compare pinned traces; only an externally anchored review can confirm them."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys

LIMIT = 1024 * 1024
INVALID = (ValueError, TypeError, OSError, RecursionError, OverflowError)
CODES = {'MATCH': 0, 'BLOCK': 1, 'UNVERIFIED': 2}


def require(condition):
    if not condition:
        raise ValueError('invalid evidence')


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def decode(raw):
    require(len(raw) <= LIMIT)
    return json.loads(raw.decode('utf-8'), object_pairs_hook=unique)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def pinned(path, digest):
    file = Path(path)
    require(not file.is_symlink() and file.is_file() and file.stat().st_nlink == 1)
    with file.open('rb') as stream:
        raw = stream.read(LIMIT + 1)
    require(len(raw) <= LIMIT and sha(raw) == digest)
    return raw


def packet(raw, field):
    obj = decode(raw)
    fields = {'subject', 'source', field}
    if field == 'expected':
        fields.add('mode')
    require(isinstance(obj, dict) and obj.keys() == fields)
    require(re.fullmatch('[a-f0-9]{64}', obj['subject']))
    require(re.fullmatch('[a-z][a-z0-9_-]{0,63}', obj['source']))
    cases = obj[field]
    require(isinstance(cases, dict) and 0 < len(cases) <= 4096)
    for key, values in cases.items():
        require(re.fullmatch('[A-Za-z0-9_-]{1,64}', key))
        require(isinstance(values, list) and (values or field == 'observed'))
        require(all(type(v) in (int, bool, str) for v in values))
    return obj


def same(a, b):
    return type(a) is type(b) and a == b


def compare(plan, trace):
    require(plan['source'] != trace['source'] and plan['subject'] == trace['subject'])
    expected, actual = plan['expected'], trace['observed']
    require(plan['mode'] in ('each', 'final'))
    rows, claims, incomplete = [], {}, []
    for number, (key, target) in enumerate(expected.items(), 1):
        observed = actual.get(key, [])
        if len(observed) != len(target):
            incomplete.append(number)
            continue
        indexes = range(len(target)) if plan['mode'] == 'each' else [len(target) - 1]
        mismatch = next((i for i in indexes if not same(observed[i], target[i])), None)
        step = len(target) - 1 if mismatch is None else mismatch
        status, reason = ('ok', 'equal') if mismatch is None else ('bug', 'different')
        rows.append(dict(case=number, step=step + 1, status=status, reason=reason))
        claims[key] = [status, observed[step], reason]
    return rows, claims, incomplete


def answers(raw, expected, truth):
    try:
        supplied = decode(raw)
        require(isinstance(supplied, dict) and len(supplied) <= 4096)
    except INVALID:
        return dict(invalidClaims=True, conflicts=list(range(1, len(expected) + 1)))
    missing, mismatched = [], []
    for number, key in enumerate(expected, 1):
        if key not in supplied:
            missing.append(number)
        elif key in truth:
            row = supplied[key]
            if not isinstance(row, list) or len(row) != 3 or not all(map(same, row, truth[key])):
                mismatched.append(number)
    return dict(missingClaims=missing, mismatchedClaims=mismatched, extraClaims=len(supplied.keys() - expected.keys()),
                conflicts=sorted(missing + mismatched))


def evaluate(plan_raw, trace_raw, read_claims=None, *, subject=None, anchor=None, targets=None):
    plan, trace = packet(plan_raw, 'expected'), packet(trace_raw, 'observed')
    require(anchor is None or plan['subject'] == subject)
    if targets is not None:
        declared = plan['expected']
        require(plan['mode'] == 'each' and declared.keys() == targets.keys())
        require(all(len(declared[k]) == len(values) and all(map(same, declared[k], values))
                    for k, values in targets.items()))
    rows, truth, incomplete = compare(plan, trace)
    verification = dict(subject=plan['subject'], mode=plan['mode'], planSha256=sha(plan_raw), traceSha256=sha(trace_raw),
                   toolSha256=sha(Path(__file__).read_bytes()), claimsSha256=None, manifestSha256=anchor)
    details = dict(conflicts=[])
    # Answer acquisition and parsing cannot erase a violation from the two pinned inputs.
    if read_claims is not None:
        try:
            raw = read_claims()
            require(len(raw) <= LIMIT)
            verification['claimsSha256'] = sha(raw)
        except INVALID:
            raw = b''
        details = answers(raw, plan['expected'], truth)
    expected, actual = plan['expected'], trace['observed']
    missing = [n for n, key in enumerate(expected, 1) if key not in actual]
    extra = len(actual.keys() - expected.keys())
    valid = not (extra or incomplete or details['conflicts'] or details.get('extraClaims'))
    # Legacy callers require identical case sets; anchored subsets retain independent violations.
    scope_ok = not extra and (not missing or anchor is not None)
    blocked = scope_ok and any(row['status'] == 'bug' for row in rows)
    status = 'BLOCK' if blocked else 'MATCH' if valid else 'UNVERIFIED'
    result = dict(rows=rows, incomplete=incomplete, missingObservations=missing, extraObservations=extra,
                claimsChecked=read_claims is not None,
                status=status, authorized=False, confirmed=anchor is not None and valid, **details)
    result['receipt'] = verification
    return result


def invalid():
    return dict(status='UNVERIFIED', error='INVALID_EVIDENCE', authorized=False, confirmed=False)


def review(path, subject, *, roots=(), root=None, targets=None):
    """Use the caller's current subject, never a subject selected by the submitted trace."""
    try:
        anchor = os.environ.get('QF_TRUSTED_RECONCILE_SHA256')
        require(anchor and re.fullmatch('[a-f0-9]{64}', anchor))
        manifest = Path(path)
        require(not manifest.is_symlink())
        manifest = manifest.resolve(strict=True)
        excluded = [*roots, *([root] if root is not None else [])] or [Path.cwd()]
        require(not any(manifest.is_relative_to(Path(p).resolve(strict=True)) for p in excluded))
        index = decode(pinned(manifest, anchor))
        require(isinstance(index, dict) and index.keys() == {'subject', 'plan', 'trace', 'claims'})
        require(index['subject'] == subject)

        def original(key):
            entry = index[key]
            require(isinstance(entry, dict) and entry.keys() == {'path', 'sha256'})
            name = entry['path']
            require(re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}', name))
            return pinned(manifest.parent / name, entry['sha256'])

        return evaluate(original('plan'), original('trace'), lambda: original('claims'),
                        subject=subject, anchor=anchor, targets=targets)
    except INVALID:
        return invalid()


def main(args):
    try:
        require(len(args) == 4 or (len(args) == 5 and args[-1] == '--check-claims'))
        read_claims = (lambda: sys.stdin.buffer.read(LIMIT + 1)) if len(args) == 5 else None
        result = evaluate(pinned(*args[:2]), pinned(*args[2:4]), read_claims)
    except INVALID:
        result = invalid()
    print(json.dumps(result, separators=(',', ':')))
    return CODES[result['status']]


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
