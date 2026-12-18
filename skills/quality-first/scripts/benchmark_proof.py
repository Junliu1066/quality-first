"""Reconstruct an evidence index from controlled, read-only per-axis records."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from urllib.parse import urlsplit

from boundary import require, unique

VERDICTS = {'pass', 'passed', 'approved', 'authorized', 'success', 'ok', 'true', '通过', '已通过'}


@contextmanager
def directory(root):
    path = Path(root)
    require(path.is_absolute() and '..' not in path.parts and len(path.parts) > 1)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def read_record(fd, axis):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(axis + '.json', flags, dir_fd=fd), 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
        data = stream.read(1_048_577)
        require(0 < len(data) <= 1_048_576)
    record = json.loads(data.decode('utf-8'), object_pairs_hook=unique)
    return record, hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def validate_record(record, binding):
    require(isinstance(record, dict) and set(record) == set(binding) | {
        'case', 'run', 'input', 'expected', 'observed'})
    require(all(record[k] == v for k, v in binding.items()))
    for key in ('case', 'run'):
        require(isinstance(record[key], str) and re.fullmatch(
            r'[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}', record[key]))
    require(isinstance(record['input'], str) and record['input'].strip())
    expected = record['expected']
    require(isinstance(expected, dict) and expected)
    for key, value in expected.items():
        require(key.strip() and key.casefold().strip() not in VERDICTS | {'result', 'status'})
        if isinstance(value, str):
            require(value.strip() and value.strip().casefold() not in VERDICTS)
        else:
            require(type(value) in (int, float))
    # JSON booleans must not compare equal to measured integers.
    require(canonical(expected) == canonical(record['observed']))


def collect(scope, labels, root):
    # PIN has already checked /owner/repo/blob/revision/path; owner can itself be 'blob'.
    revision = urlsplit(scope['target']).path.split('/')[4]
    axes, cases, runs, samples = {}, set(), set(), set()
    with directory(root) as fd:
        for axis, label in labels.items():
            record, artifact = read_record(fd, axis)
            validate_record(record, dict(scope, axis=axis, criterion=label, revision=revision))
            runs.add(record['run'])
            require(len(runs) == 1 and record['case'] not in cases)
            cases.add(record['case'])
            sample = canonical([record['input'].strip(), record['observed']])
            require(sample not in samples)
            samples.add(sample)
            evidence = dict(case=record['case'], revision=revision, result='observed', artifact=artifact)
            axes[axis] = dict(status='match', evidence=evidence)
    comparison = dict(scope, axes=axes)
    digest = hashlib.sha256(canonical(comparison)).hexdigest()
    return dict(comparison=comparison, indexSha256=digest, authorized=False, status='INDEXED')
