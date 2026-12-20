"""Check test sensitivity on a controlled fault, then a candidate twice. Not a sandbox."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boundary import load, require  # noqa: E402
from proof_contract import compare, validate  # noqa: E402
from surface_run import digest  # noqa: E402

STATES = ('DISCRIMINATES', 'BLOCK', 'UNVERIFIED', 'STALE')
LIMIT = 1_048_576


class Drift(ValueError):
    pass


def verify_files(paths, pins):
    for key, path in paths.items():
        try:
            intact = path.lstat().st_nlink == 1 and digest(path) == pins[key]
        except (ValueError, OSError) as exc:
            raise Drift(key) from exc
        if not intact:
            raise Drift(key)


def observe(observer, artifact, inputs, row):
    # Each process sees one build, a fresh directory and input values, not its role or oracle.
    with tempfile.TemporaryDirectory(prefix='qf-proof-') as tmp, tempfile.TemporaryFile() as output:
        local = {'observer': Path(tmp, 'observe.py'), 'artifact': Path(tmp, 'subject')}
        shutil.copyfile(observer, local['observer'])
        shutil.copyfile(artifact, local['artifact'])
        pins = {'observer': row['observer'], 'artifact': row['subject']}
        verify_files(local, pins)
        request = dict(run=row['run'], inputs=inputs, artifact=str(local['artifact'].resolve()))
        try:
            proc = subprocess.run([sys.executable, '-ISB', str(local['observer'].resolve())],
                                  input=json.dumps(request).encode(), cwd=tmp, stdout=output,
                                  stderr=subprocess.DEVNULL, timeout=30, env={'PATH': os.defpath})
        finally:
            verify_files(local, pins)
        row['exitCode'] = proc.returncode
        output.seek(0)
        data = output.read(LIMIT + 1)
        require(proc.returncode == 0 and 0 < len(data) <= LIMIT)
        return data


def execute(args, report):
    if not args.managed or not args.plan_sha256:
        report['reason'] = 'PROTECTED_PLAN_AND_MANAGED_ENV_REQUIRED'
        return 2
    paths = {key: getattr(args, key) for key in ('plan', 'observer', 'fault', 'candidate')}
    for path in paths.values():
        require(not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1)
    require(len({(p.stat().st_dev, p.stat().st_ino) for p in paths.values()}) == len(paths))
    plan, stamp = load(paths['plan'])
    if stamp != args.plan_sha256:
        raise Drift('plan')
    inputs = validate(plan)
    pins = dict(plan=stamp, observer=plan['observer'], fault=plan['fault'], candidate=plan['candidate'])
    report.update(versions=pins, rule=plan['rule'], faultMatched=False)
    verify_files(paths, pins)
    for phase in ('fault', 'candidate', 'repeat'):
        key = 'fault' if phase == 'fault' else 'candidate'
        row = dict(phase=phase, run=secrets.token_hex(16), subject=pins[key], observer=pins['observer'])
        report['runs'].append(row)
        try:
            data = observe(paths['observer'], paths[key], inputs, row)
        finally:
            verify_files(paths, pins)
        differences, matched = compare(data, row['run'], pins[key], plan['cases'])
        row.update(raw=base64.b64encode(data).decode('ascii'), sha256=hashlib.sha256(data).hexdigest(),
                   differences=differences)
        if phase == 'fault':
            report['faultMatched'] = matched
        elif differences:
            report['candidateFailed'] = True
    if report.get('candidateFailed'):
        report['reason'] = 'CANDIDATE_MISMATCH'
        return 1
    if not report['faultMatched']:
        report['reason'] = 'WRONG_FAULT'
        return 2
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for key in ('plan', 'observer', 'fault', 'candidate'):
        parser.add_argument(key, type=Path)
    parser.add_argument('--plan-sha256')
    parser.add_argument('--managed', action='store_true', help='confirm trusted isolated fixture')
    args = parser.parse_args()
    report = dict(authorized=False, runs=[])
    try:
        code = execute(args, report)
    except Drift as exc:
        code = 3
        report.update(reason='INPUT_CHANGED', input=str(exc))
    except (ValueError, OSError, RecursionError, subprocess.TimeoutExpired) as exc:
        # A subsequent incomplete observation cannot erase a verified regression.
        code = 1 if report.get('candidateFailed') else 2
        report['reason'] = ('OBSERVER_INCOMPLETE' if report['runs'] else 'INVALID_INPUT')
        report['error'] = type(exc).__name__
    print(json.dumps(dict(report, status=STATES[code]), allow_nan=False))
    return code


if __name__ == '__main__':
    sys.exit(main())
