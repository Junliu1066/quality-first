"""Execute only a pinned trusted adapter. Its measurements remain a trust boundary."""
import base64
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

from boundary import require, unique
from surface_plan import valid_value

CHANNELS = {'backend': ('storage', 'response'), 'frontend': ('visible',),
            'integration': ('visible', 'response', 'storage')}


def digest(path):
    require(path.is_file() and not path.is_symlink())
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def capture(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
        data = stream.read(1_048_577)
        require(0 < len(data) <= 1_048_576)
        return data


def evaluate(raw, receipt, request, checks, device):
    identity = {'run', 'side', 'versions', 'session', 'environment'}
    require(isinstance(receipt, dict) and set(receipt) == identity | {'sha256'})
    require(hashlib.sha256(raw).hexdigest() == receipt['sha256'])
    record = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(record, dict) and set(record) == identity | {'sources'})
    require(all(record[k] == receipt[k] for k in identity))
    require(all(record[k] == request[k] for k in ('run', 'side', 'versions')))
    require(isinstance(record['session'], str) and record['session'].strip())
    side = request['side']
    if device and record['environment'] in ('device', 'emulator'):
        require(all(record[k] == device[k] for k in ('session', 'environment')))
    elif side == 'backend':
        require(record['environment'] in ('host', 'server'))
    else:
        require(not device and record['environment'] == 'browser')
    sources = record['sources']
    require(isinstance(sources, dict) and set(sources) == set(CHANNELS[side]))
    failed = []
    for channel, rows in sources.items():
        require(isinstance(rows, dict) and set(rows) == set(request['cases']))
        for case, values in rows.items():
            require(isinstance(values, dict) and set(values) == set(checks))
            for name, expected in checks.items():
                actual = values[name]
                require(valid_value(actual))
                if type(actual) is not type(expected) or actual != expected:
                    failed.append(dict(source=channel, case=case, check=name, expected=expected, actual=actual))
    return dict(receipt, failed=failed, exitCode=0, sources=sources,
                raw=base64.b64encode(raw).decode('ascii'), observations=sources[CHANNELS[side][0]],
                status='BLOCK' if failed else 'MATCH')


def invoke(tool, expected_hash, args, limit):
    require(digest(tool) == expected_hash)
    with tempfile.TemporaryFile() as output:
        proc = subprocess.run([sys.executable, '-ISB', str(tool)], cwd=tool.parent,
                              input=json.dumps(args).encode(), stdout=output,
                              stderr=subprocess.DEVNULL, timeout=180, check=False)
        output.seek(0)
        data = output.read(limit + 1)
        require(len(data) <= limit)
        return proc.returncode, data


def measure(driver, witness, request, checks, device):
    with tempfile.TemporaryDirectory(prefix='qf-observe-') as scratch:
        path = Path(scratch) / 'original.json'
        rc, data = invoke(driver, request['versions']['adapter'], dict(request, capture=str(path)), 8192)
        if rc:
            return dict(status='UNVERIFIED', reason='COLLECTOR_EXIT', exitCode=rc)
        raw = capture(path)
        result = evaluate(raw, json.loads(data, object_pairs_hook=unique), request, checks, device)
    # The observer cannot read our (now removed) adapter capture or any expected values.
    # Its originals and program must be protected outside the candidate's write scope.
    query = dict(request, channels=CHANNELS[request['side']])
    rc, other = invoke(witness, request['versions']['witness'], query, 1_048_576)
    if rc:
        return dict(status='UNVERIFIED', reason='OBSERVER_EXIT', exitCode=rc)
    if canonical(other) != canonical(raw):
        return dict(status='UNVERIFIED', reason='INDEPENDENT_CAPTURE_MISMATCH', exitCode=rc)
    result.update(independentRaw=base64.b64encode(other).decode('ascii'),
                  independentSha256=hashlib.sha256(other).hexdigest())
    return result


def canonical(data):
    return json.dumps(json.loads(data, object_pairs_hook=unique), sort_keys=True, allow_nan=False)
