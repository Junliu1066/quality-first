"""Cross-surface contract runner, not an approval or a sandbox."""
import argparse
from pathlib import Path
import json
import secrets
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import android_run  # noqa: E402
from boundary import load, require  # noqa: E402
from surface_plan import CHANNELS, affected  # noqa: E402
from surface_run import digest, measure  # noqa: E402

ERRORS = (ValueError, OSError, subprocess.TimeoutExpired, RecursionError)


def execute(plan_path, driver, front, back, *, plan_sha256, witness=None, device_plan=None,
            adb=android_run.DEFAULT_ADB, serial=None, allow_physical=False):
    if not plan_sha256 or digest(plan_path) != plan_sha256:
        return 2, dict(status='UNVERIFIED', authorized=False, complete=False, reason='TRUSTED_PLAN_REQUIRED')
    if not witness:
        return 2, dict(status='UNVERIFIED', authorized=False, complete=False, reason='INDEPENDENT_CAPTURE_REQUIRED')
    plan, plan_hash = load(plan_path)
    require(plan_hash == plan_sha256)
    cases = affected(plan)
    paths = dict(frontend=front, backend=back, adapter=driver, witness=witness, plan=plan_path)
    if plan['platform'] == 'android':
        if not device_plan or not serial or digest(device_plan) != plan['devicePlan']:
            return 2, dict(status='UNVERIFIED', authorized=False, complete=False, reason='ANDROID_PLAN_AND_DEVICE_REQUIRED')
        paths['devicePlan'] = device_plan
    else:
        require(not any((device_plan, serial, allow_physical)))
    require(len({(p.stat().st_dev, p.stat().st_ino) for p in paths.values()}) == len(paths))
    versions = {k: digest(p) for k, p in paths.items()}
    require(versions['adapter'] == plan['adapter'] and versions['plan'] == plan_hash)
    require(versions['witness'] == plan['witness'])
    run = secrets.token_hex(16)
    layers = {}
    expectations = plan.get('expectations')
    if 'checks' in plan:
        expectations = {case: dict.fromkeys(CHANNELS['integration'], plan['checks']) for case in cases}
    report = dict(run=run, affected=cases, versions=versions, layers=layers,
                  platform=plan['platform'], authorized=False, complete=False,
                  expected=plan.get('checks', expectations))
    if any(versions[k] != v for k, v in plan['builds'].items()):
        return 3, dict(report, status='STALE', reason='WRONG_BUILD')
    device = None
    if device_plan:
        policy, stamp = android_run.policy(device_plan)
        require(policy['apk'] == versions['frontend'] and stamp == plan['devicePlan'])
        code, device = android_run.execute(adb, device_plan, serial, allow_physical)
        report['android'] = device
        if code:
            return code, dict(report, status={1: 'BLOCK', 2: 'UNVERIFIED', 3: 'STALE'}[code])
        require(device['plan'] == stamp)
    files = dict(frontend=str(front.resolve()), backend=str(back.resolve()))
    for side in ('backend', 'frontend', 'integration'):
        request = dict(side=side, run=run, versions=versions, files=files, cases=cases)
        try:
            if device:
                request['device'] = {k: device[k] for k in ('serial', 'transport', 'api')}
            layers[side] = measure(driver.resolve(), witness.resolve(), request, expectations, device)
        except ERRORS as exc:
            layers[side] = dict(status='UNVERIFIED', reason=type(exc).__name__)
        if any(digest(path) != versions[k] for k, path in paths.items()):
            return 3, dict(report, status='STALE')
    states = {v['status'] for v in layers.values()}
    if 'BLOCK' in states:
        return 1, dict(report, status='BLOCK')
    if 'UNVERIFIED' in states:
        return 2, dict(report, status='UNVERIFIED')
    if any(layers['frontend'][k] != layers['integration'][k] for k in ('session', 'environment')):
        return 2, dict(report, status='UNVERIFIED', reason='SESSION_MISMATCH')
    return 0, dict(report, status='OBSERVATIONS_MATCH')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for arg in ('plan', 'trusted_adapter', 'frontend', 'backend'):
        parser.add_argument(arg, type=Path)
    parser.add_argument('--plan-sha256')
    parser.add_argument('--witness', type=Path)
    parser.add_argument('--device-plan', type=Path)
    parser.add_argument('--adb', type=Path, default=android_run.DEFAULT_ADB)
    parser.add_argument('--serial')
    parser.add_argument('--allow-physical', action='store_true')
    args = parser.parse_args()
    try:
        code, report = execute(args.plan, args.trusted_adapter, args.frontend, args.backend,
                               plan_sha256=args.plan_sha256, witness=args.witness, device_plan=args.device_plan,
                               adb=args.adb, serial=args.serial, allow_physical=args.allow_physical)
    except ERRORS as exc:
        code, report = 2, dict(status='UNVERIFIED', authorized=False, complete=False, reason=type(exc).__name__)
    print(json.dumps(report, ensure_ascii=True, allow_nan=False))
    sys.exit(code)
