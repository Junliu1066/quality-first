"""Run an exact inventory only in an already isolated, trusted fixture."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boundary import require
from native_results import go_cases, node_cases, python_cases

SCRIPTS = Path(__file__).resolve().parent
REPORTER = r"""export default async function* (events) {
  for await (const event of events) {
    if (['test:start', 'test:pass', 'test:fail', 'test:summary'].includes(event.type)) {
      yield JSON.stringify(event) + '\n';
    }
  }
}"""


def invocation(runner, root):
    env = {'PATH': os.defpath}
    if runner == 'python':
        return [sys.executable, '-ISB', str(SCRIPTS / 'native_results.py')], env
    tool = shutil.which(runner)
    require(tool and Path(tool).is_absolute() and not Path(tool).resolve().is_relative_to(root))
    if runner == 'go':
        require((root / 'go.mod').is_file())
        env.update(HOME=str(Path.home()), GOPROXY='off', GOWORK='off', GOENV='off',
                   GOSUMDB='off', GOTOOLCHAIN='local', GOTELEMETRY='off')
        return [tool, 'test', '-json', '-count=1', '-mod=readonly', './...'], env
    return [tool, '--test', '--test-reporter=data:text/javascript,' + quote(REPORTER)], env


def snapshot(root):
    require(root.is_dir() and root != root.parent and not SCRIPTS.is_relative_to(root))
    entries = []
    for folder, dirs, files in os.walk(root, onerror=raise_error):
        for name in dirs + files:
            path = Path(folder, name)
            # -B prevents writes, not reads of stale Python bytecode.
            require(not path.is_symlink() and path.suffix.lower() != '.pyc')
            digest = None
            if not path.is_dir():
                require(path.is_file() and path.stat().st_nlink == 1)
                with path.open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            entries.append((str(path.relative_to(root)), path.stat().st_mode, digest))
    return hashlib.sha256(json.dumps(sorted(entries)).encode()).hexdigest()


def raise_error(error):
    raise error


def original(raw):
    return {'base64': base64.b64encode(raw).decode(), 'sha256': hashlib.sha256(raw).hexdigest()}


def collect(args, report, *, execution=None):
    required = args.require
    require(args.managed and required and len(required) == len(set(required)))
    require(all(name and name.strip() == name for name in required))
    root = args.project.resolve(strict=True)
    report['before'] = snapshot(root)
    command, env = invocation(args.runner, root)
    if execution is not None and args.runner == 'python':
        command.append('--execution')
    proc = subprocess.run(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=120, check=False)
    report.update(exitCode=proc.returncode, stdout=original(proc.stdout), stderr=original(proc.stderr))
    report['after'] = snapshot(root)
    if args.runner == 'node':
        cases = node_cases(proc.stdout, root)
    elif args.runner == 'go':
        cases = go_cases(proc.stdout)
    else:
        cases = python_cases(proc.stdout, execution)
    report.update(cases=cases, missing=sorted(set(required) - cases.keys()),
                  extra=sorted(cases.keys() - set(required)))
    require(report['before'] == report['after'])
    if 'fail' in cases.values():
        return 'BLOCK'
    require(proc.returncode == 0 and not report['missing'] and not report['extra'])
    require(all(status == 'pass' for status in cases.values()))
    return 'MATCH'


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('runner', choices=['python', 'go', 'node'])
    parser.add_argument('project', type=Path)
    parser.add_argument('--managed', action='store_true', help='confirm trusted isolated environment')
    parser.add_argument('--require', action='append', default=[], metavar='ID')
    args = parser.parse_args()
    report = dict(authorized=False, scope='execution_inventory_only',
                  runner=args.runner, required=args.require)
    try:
        report['status'] = collect(args, report)
    except (ValueError, TypeError, KeyError, OSError, RecursionError, subprocess.TimeoutExpired):
        report['status'] = 'NEEDS_EVIDENCE'
    print(json.dumps(report))
    return ['MATCH', 'BLOCK', 'NEEDS_EVIDENCE'].index(report['status'])


if __name__ == '__main__':
    sys.exit(main())
