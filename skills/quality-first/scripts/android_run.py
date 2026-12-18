"""Collect evidence from an already provisioned isolated Android target. No installs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from android_results import controls, instrumentation  # noqa: E402
from boundary import load, require  # noqa: E402

SDK = 'Library/Android/sdk' if sys.platform == 'darwin' else 'Android/Sdk'
DEFAULT_ADB = Path.home() / SDK / 'platform-tools/adb'


class Stale(ValueError):
    pass


def valid(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value)


def policy(path):
    require(path.is_file() and not path.is_symlink())
    plan, digest = load(path)
    require(isinstance(plan, dict) and set(plan) == {
        'adb', 'package', 'testPackage', 'apk', 'testApk', 'cases', 'controls'})
    for key in ('adb', 'apk', 'testApk'):
        require(valid('[0-9a-f]{64}', plan[key]))
    name = r'[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+'
    require(all(valid(name, plan[key]) for key in ('package', 'testPackage')))
    require(plan['package'] != plan['testPackage'] and plan['apk'] != plan['testApk'])
    cases = plan['cases']
    require(isinstance(cases, list) and cases and all(valid(name + '#[A-Za-z_][A-Za-z0-9_]*', c) for c in cases))
    require(len(set(cases)) == len(cases) and len(','.join(cases)) <= 8192)
    ui = plan['controls']
    require(isinstance(ui, dict) and ui and all(valid('[a-zA-Z_][a-zA-Z_0-9]*', k)
            and isinstance(v, str) and v.strip() for k, v in ui.items()))
    return plan, digest


def adb_digest(adb):
    if not (adb.is_absolute() and adb.name == 'adb' and adb.is_file()
            and not adb.is_symlink() and os.access(adb, os.X_OK)):
        raise ValueError('ADB_UNAVAILABLE')
    with adb.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def command(adb, report, *args):
    # Never inherit a redirected adb server or use a project-provided PATH.
    if adb_digest(adb) != report['adb']:
        raise Stale('adb')
    process = subprocess.run([str(adb), *args], cwd=adb.parent, capture_output=True,
                             stdin=subprocess.DEVNULL, timeout=180, check=False,
                             env={'HOME': str(Path.home()), 'PATH': os.defpath})
    row = dict(args=args, exitCode=process.returncode, stdout=process.stdout.decode(),
               stderr=process.stderr.decode(), sha256=hashlib.sha256(process.stdout).hexdigest())
    report['raw'].append(row)
    if process.returncode or (process.stderr and args[0] != 'devices'):
        raise ValueError('ADB_ERROR')
    return row['stdout']


def transport(listing, serial):
    rows = [line.split() for line in listing.splitlines() if line.split()[:1] == [serial]]
    if len(rows) != 1 or rows[0][1:2] != ['device']:
        raise ValueError('DEVICE_UNAVAILABLE')
    ids = [v.split(':', 1)[1] for v in rows[0] if v.startswith('transport_id:')]
    require(len(ids) == 1 and valid('[1-9][0-9]*', ids[0]))
    return ids[0]


def snapshot(shell, plan, component):
    boot = shell('cat', '/proc/sys/kernel/random/boot_id').strip()
    require(valid('[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}', boot))
    target = plan['package']
    registered = shell('pm', 'list', 'instrumentation', target).splitlines()
    if registered.count(f'instrumentation:{component} (target={target})') != 1:
        raise ValueError('WRONG_TARGET')
    for package, key in [('package', 'apk'), ('testPackage', 'testApk')]:
        location = shell('pm', 'path', plan[package]).strip()
        require(valid(r'package:/data/app/(?:[a-zA-Z0-9_~=+-][a-zA-Z0-9_.~=+-]*/)+base\.apk', location))
        path = location.removeprefix('package:')
        result = shell('sha256sum', path).split()
        require(len(result) == 2 and result[1] == path and valid('[a-f0-9]{64}', result[0]))
        if result[0] != plan[key]:
            raise Stale(key)
    return boot


def collect(adb, plan_path, serial, allow_physical, report):
    report['adb'] = adb_digest(adb)
    if plan_path:
        plan, report['plan'] = policy(plan_path)
        if plan['adb'] != report['adb']:
            raise Stale('adb')
    elif adb != DEFAULT_ADB:
        raise ValueError('TRUSTED_PLAN_REQUIRED')
    listing = command(adb, report, 'devices', '-l')
    if not serial or not plan_path:
        raise ValueError('DIAGNOSTIC_ONLY')
    require(valid('[a-zA-Z0-9][a-zA-Z0-9_.-]*', serial))
    emulator = bool(valid('emulator-[0-9]+', serial))
    if not emulator and not allow_physical:
        raise ValueError('PHYSICAL_OPT_IN_REQUIRED')
    tid = transport(listing, serial)

    def shell(*args):
        return command(adb, report, '-t', tid, 'shell', *args)

    qemu = shell('getprop', 'ro.kernel.qemu').strip()
    require(qemu == '1' if emulator else qemu in ('', '0'))
    api = shell('getprop', 'ro.build.version.sdk').strip()
    require(valid('[1-9][0-9]*', api))
    component = plan['testPackage'] + '/androidx.test.runner.AndroidJUnitRunner'
    report.update(environment='emulator' if emulator else 'device', serial=serial,
                  transport=tid, api=api, expected=plan)
    report['session'] = snapshot(shell, plan, component)
    raw = shell('am', 'instrument', '-w', '-r', '-e', 'class', ','.join(plan['cases']), component)
    results = report['cases'] = instrumentation(raw, plan['cases'])
    if 'FAIL' in results.values():
        return 1, 'TEST_FAILED'
    if 'SKIP' in results.values():
        return 2, 'SKIPPED'
    xml = shell('-tt', 'uiautomator', 'dump', '/dev/tty').strip()
    xml = xml.removesuffix('UI hierchary dumped to: /dev/tty').strip()
    report['uiMatch'] = controls(xml, plan['package'], plan['controls'])
    if (transport(command(adb, report, 'devices', '-l'), serial) != tid
            or snapshot(shell, plan, component) != report['session']
            or adb_digest(adb) != report['adb'] or policy(plan_path)[1] != report['plan']):
        raise Stale('SESSION_OR_INPUT_CHANGED')
    return (0, 'OBSERVATIONS_MATCH') if report['uiMatch'] else (1, 'UI_MISMATCH')


def execute(adb, plan_path=None, serial=None, allow_physical=False):
    report = dict(authorized=False, run=secrets.token_hex(16), raw=[])
    try:
        code, report['status'] = collect(adb, plan_path, serial, allow_physical, report)
    except Stale as exc:
        code = 3
        report.update(status='STALE', reason=str(exc))
    except (ValueError, OSError, subprocess.TimeoutExpired, RecursionError) as exc:
        code = 2
        report.update(status='UNVERIFIED', reason=str(exc) if type(exc) is ValueError else type(exc).__name__)
    return code, report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--adb', type=Path, default=DEFAULT_ADB)
    parser.add_argument('--plan', type=Path)
    parser.add_argument('--serial')
    parser.add_argument('--allow-physical', action='store_true')
    args = parser.parse_args()
    code, report = execute(args.adb, args.plan, args.serial, args.allow_physical)
    print(json.dumps(report, ensure_ascii=True, allow_nan=False))
    sys.exit(code)
