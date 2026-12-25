"""Run trusted tests by module; all I/N shards together cover one inventory."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from verify import Receipt, run_guarded  # noqa: E402


def _cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _cases(item)
        else:
            yield item


def _worker():
    root, expected, assigned, output = json.load(sys.stdin)

    def run(suite):
        cases = list(_cases(suite))
        found = Counter(case.id() for case in cases)
        if found != Counter(expected):
            sys.exit(f'Test inventory mismatch: missing={Counter(expected) - found}, '
                     f'extra={found - Counter(expected)}')
        selected = set(assigned)
        tests = unittest.TestSuite(case for case in cases if case.id() in selected)
        return unittest.TextTestRunner(resultclass=Receipt, verbosity=2).run(tests)

    result, unfinished = run_guarded(str(Path(root) / 'tests'), run)
    if unfinished or not result.wasSuccessful() or result.skipped or result.expectedFailures:
        sys.exit('Test failure or missing evidence')
    if result.testsRun != len(assigned) or result.successes != Counter(assigned):
        sys.exit('Test completion mismatch')
    Path(output).write_text(json.dumps(list(result.successes.elements())))


def _partition(expected, count):
    groups = defaultdict(list)
    for name in expected:
        groups[name.split('.', 1)[0]].append(name)
    if count > len(groups):
        sys.exit('More shards than test modules')
    shards = [[] for _ in range(count)]
    loads = [0] * count
    for module, names in sorted(groups.items(), key=lambda pair: (-len(pair[1]), pair[0])):
        index = loads.index(min(loads))
        shards[index].append((module, names))
        loads[index] += len(names)
    return shards


def _execute(job, root, expected, deadline):
    module, assigned = job
    start = time.monotonic()
    if start >= deadline:
        print(f'{module}: timed out before start', file=sys.stderr)
        return []
    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory) / 'successes.json'
        command = [sys.executable, '-IB', '-c',
                   'import sys; sys.path.insert(0, sys.argv[1]); import verify_parallel; verify_parallel._worker()',
                   str(ROOT)]
        payload = json.dumps([str(root), expected, assigned, str(output)])
        # No pipes held open by grandchildren: a timed-out module cannot stall
        # collection of other receipts. This runner is for trusted POSIX tests.
        with tempfile.TemporaryFile() as log, subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=log, stderr=log, text=True,
                start_new_session=True) as process:
            try:
                process.communicate(payload, timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
                print(f'{module}: timed out', file=sys.stderr, flush=True)
                return []
            log.seek(0)
            print(f'{module}: {time.monotonic() - start:.2f}s, exit={process.returncode}\n'
                  + log.read().decode('utf-8', 'replace'), file=sys.stderr, end='', flush=True)
        if process.returncode or not output.is_file():
            return []
        names = json.loads(output.read_text())
        return names if isinstance(names, list) and Counter(names) == Counter(assigned) else []


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--candidate', type=Path, default=ROOT)
    parser.add_argument('--workers', type=int, default=min(10, os.cpu_count() or 1))
    parser.add_argument('--timeout', type=int, default=120, help='total worker budget in seconds')
    parser.add_argument('--shard', default='1/1', help='one-based I/N, independent of worker count')
    args = parser.parse_args()
    try:
        index, count = map(int, args.shard.split('/'))
    except ValueError:
        parser.error('expected --shard I/N')
    if not 1 <= index <= count or not 1 <= args.workers <= 32 or not 1 <= args.timeout <= 3600:
        parser.error('require 1 <= I <= N, 1..32 workers and 1..3600 seconds')
    root = args.candidate.resolve(strict=True)
    expected = (root / 'cases.txt').read_text().splitlines()
    if not expected or len(set(expected)) != len(expected) or '' in expected:
        sys.exit('Missing or duplicate required cases')
    shards = _partition(expected, count)
    if Counter(name for shard in shards for _, names in shard for name in names) != Counter(expected):
        sys.exit('Incomplete partition')
    jobs = shards[index - 1]
    deadline = time.monotonic() + args.timeout

    def execute(job):
        return _execute(job, root, expected, deadline)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        completed = Counter(name for names in pool.map(execute, jobs) for name in names)
    required = Counter(name for _, names in jobs for name in names)
    if completed != required:
        sys.exit('Test failure or missing evidence')
    print(f'OK (shard {index}/{count}: {len(completed)} tests, inventory={len(expected)})')


if __name__ == '__main__':
    main()
