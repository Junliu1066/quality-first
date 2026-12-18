"""Trusted unittest worker and validation of native result streams."""
import contextlib
from collections import Counter, defaultdict
from functools import wraps
import inspect
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boundary import require, unique


def checked_method(method):
    # TestCase treats a return value as a warning. A returned awaitable may contain
    # all of the assertions, so validate the actual return before unittest discards it.
    def completed(value):
        if inspect.iscoroutine(value) or inspect.isgenerator(value):
            value.close()
        if value is not None:
            raise AssertionError('test returned a value instead of completing its assertions')

    if inspect.iscoroutinefunction(method):
        @wraps(method)
        async def asynchronous():
            completed(await method())
        return asynchronous

    @wraps(method)
    def synchronous():
        completed(method())
    return synchronous


class Receipt(unittest.TextTestResult):
    def startTest(self, test):
        # Plain TestCase silently discards a coroutine or generator without running its body.
        for name in (test._testMethodName, 'setUp', 'tearDown'):
            method = getattr(test, name)
            require(not (inspect.isgeneratorfunction(method) or inspect.isasyncgenfunction(method)))
            if inspect.iscoroutinefunction(method):
                require(name == test._testMethodName and isinstance(test, unittest.IsolatedAsyncioTestCase))
        setattr(test, test._testMethodName, checked_method(getattr(test, test._testMethodName)))
        super().startTest(test)
        self.started.append(test.id())

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed.append(test.id())


def python_worker():
    result = Receipt(sys.stderr, False, 0)
    result.started, result.passed = [], []
    with contextlib.redirect_stdout(sys.stderr):
        suite = unittest.defaultTestLoader.discover('.')
        suite.run(result)
        for _, trace in result.errors + result.failures:
            print(trace, file=sys.stderr)
    failed = [t.id() for t, _ in result.failures + result.errors]
    failed.extend(t.id() for t in result.unexpectedSuccesses)
    skipped = [t.id() for t, _ in result.skipped + result.expectedFailures]
    record = dict(start=result.started, passIds=result.passed, fail=failed, skip=skipped)
    print(json.dumps(record), flush=True)
    return int(not result.wasSuccessful())


def python_cases(raw):
    data = json.loads(raw, object_pairs_hook=unique)
    require(set(data) == {'start', 'passIds', 'fail', 'skip'})
    cases = {}
    for key, status in [('passIds', 'pass'), ('skip', 'skip'), ('fail', 'fail')]:
        require(isinstance(data[key], list))
        for name in data[key]:
            require(isinstance(name, str) and name.strip() and name not in cases)
            cases[name] = status
    require(sorted(cases) == sorted(data['start']))
    return cases


def events(raw):
    for line in raw.splitlines():
        row = json.loads(line, object_pairs_hook=unique)
        require(isinstance(row, dict))
        yield row


def go_cases(raw):
    packages, pending, cases = {}, {}, {}
    for row in events(raw):
        pkg, action = row['Package'], row['Action']
        require(isinstance(pkg, str) and pkg.strip())
        if action == 'start':
            require(pkg not in packages and 'Test' not in row)
            packages[pkg] = 'start'
            continue
        require(packages.get(pkg) == 'start')
        if action in ('output', 'pause', 'cont', 'bench'):
            continue
        if 'Test' not in row:
            require(action in ('pass', 'fail') and pkg not in pending.values())
            packages[pkg] = action
            continue
        name = row['Test']
        require(isinstance(name, str) and name.strip())
        key = f'{pkg}.{name}'
        if action == 'run':
            require(key not in pending and key not in cases)
            pending[key] = pkg
        else:
            require(action in ('pass', 'fail', 'skip') and pending.pop(key, None) == pkg)
            cases[key] = action
    require(not pending and 'start' not in packages.values())
    require('fail' not in packages.values() or 'fail' in cases.values())
    return cases


def check_summary(summary, statuses):
    counts = Counter(statuses)
    require(summary['success'] is (not counts['fail']))
    expected = dict(tests=len(statuses), passed=counts['pass'], failed=counts['fail'],
                    skipped=counts['skip'], todo=counts['todo'], cancelled=0,
                    suites=0, topLevel=len(statuses))
    for key, count in expected.items():
        actual = summary['counts'][key]
        require(type(actual) is int and actual == count)


def node_cases(raw, root):
    cases, pending, summaries = {}, set(), {}
    by_file = defaultdict(list)
    final = None
    for row in events(raw):
        action, data = row['type'], row['data']
        require(isinstance(data, dict) and final is None)
        if action == 'test:summary':
            if 'file' in data:
                require(data['file'] not in summaries)
                summaries[data['file']] = data
            else:
                final = data
            continue
        require(action in ('test:start', 'test:pass', 'test:fail'))
        file, name = data['file'], data['name']
        require(data['nesting'] == 0 and isinstance(name, str) and name.strip())
        relative = Path(file).relative_to(root)
        require('..' not in relative.parts and '::' not in str(relative))
        key = f'{relative}::{name}'
        if action == 'test:start':
            require(key not in pending and key not in cases)
            pending.add(key)
            continue
        require(key in pending and data['details']['type'] == 'test')
        pending.remove(key)
        status = 'pass' if action == 'test:pass' else 'fail'
        if 'skip' in data or 'todo' in data:
            status = 'skip' if 'skip' in data else 'todo'
        cases[key] = status
        by_file[file].append(status)
    # Node treats a file containing no tests as a pass, without a per-file summary.
    require(not pending and final is not None and by_file.keys() == summaries.keys())
    for file, statuses in by_file.items():
        check_summary(summaries[file], statuses)
    check_summary(final, cases.values())
    return cases


if __name__ == '__main__':
    sys.exit(python_worker())
