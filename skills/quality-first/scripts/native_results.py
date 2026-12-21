"""Trusted unittest worker and validation of native result streams."""
import contextlib
from collections import Counter, defaultdict
from functools import wraps
import gc
import inspect
import json
from pathlib import Path
import sys
import unittest
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boundary import require, unique


MAX_LINES = 65536
MAX_PATH_CHARS = 262144
MAX_CASES = 2048


class Execution:
    """Collect only project function lines while the individual test method runs."""
    def __init__(self):
        # Capture the actual root before discovery or fixtures can change cwd.
        self.root = Path.cwd()
        self.cases = {}
        self.lines_left = MAX_LINES
        self.chars_left = MAX_PATH_CHARS

    @contextlib.contextmanager
    def observe(self, name):
        if (sys.gettrace() is not None or len(self.cases) >= MAX_CASES or len(name) > 200
                or self.lines_left <= 0 or self.chars_left <= 0):
            yield
            return
        files = {}

        def trace(frame, event, arg):
            code = frame.f_code
            if not code.co_flags & inspect.CO_NEWLOCALS or self.lines_left <= 0 or self.chars_left <= 0:
                return None
            filename = code.co_filename
            if not filename.endswith('.py') or filename != frame.f_globals.get('__file__'):
                return None
            path = Path(filename)
            if not path.is_relative_to(self.root) or '..' in path.parts:
                return None
            relative = path.relative_to(self.root).as_posix()
            if relative not in files:
                self.chars_left -= len(relative)
                if self.chars_left < 0:
                    return None
                files[relative] = set()
            lines = files[relative]

            def line(current, kind, value):
                if kind == 'line' and self.lines_left > 0 and current.f_lineno not in lines:
                    lines.add(current.f_lineno)
                    self.lines_left -= 1
                return line
            return line

        sys.settrace(trace)
        try:
            yield
        finally:
            if sys.gettrace() is trace:
                sys.settrace(None)
                if self.lines_left > 0 and self.chars_left > 0 and any(files.values()):
                    self.cases[name] = {key: sorted(lines) for key, lines in files.items() if lines}


def checked_method(method, observation):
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
            with observation:
                completed(await method())
        return asynchronous

    @wraps(method)
    def synchronous():
        with observation:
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
        observation = self.execution.observe(test.id()) if self.execution else contextlib.nullcontext()
        setattr(test, test._testMethodName, checked_method(getattr(test, test._testMethodName), observation))
        super().startTest(test)
        self.started.append(test.id())

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed.append(test.id())


def parent_id(test):
    # unittest starts only the parent but stores subtest objects for errors and skips.
    if isinstance(test, unittest.case._SubTest):
        return test.test_case.id()
    return test.id()


def unawaited(warning):
    source = warning.source
    return (warning.category is RuntimeWarning and inspect.iscoroutine(source)
            and str(warning.message).split('\n', 1)[0] ==
            f"coroutine '{source.__qualname__}' was never awaited")


def python_worker():
    result = Receipt(sys.stderr, False, 0)
    result.started, result.passed = [], []
    result.execution = None
    if sys.argv[1:] == ['--execution']:
        sys.argv.pop()  # Preserve the same test arguments as a plain inventory run.
        result.execution = Execution()
    with contextlib.redirect_stdout(sys.stderr):
        with warnings.catch_warnings(record=True) as emitted:
            warnings.filterwarnings('always', r"^coroutine '.*' was never awaited", RuntimeWarning)
            suite = unittest.defaultTestLoader.discover('.')
            suite.run(result)
            gc.collect()  # Include unreachable cycles before sealing the receipt.
        for warning in emitted:
            warnings.showwarning(warning.message, warning.category, warning.filename,
                                 warning.lineno, file=sys.stderr, line=warning.line)
        for test, trace in result.errors + result.failures:
            print(test.id(), trace, sep='\n', file=sys.stderr)
    failed = {parent_id(t) for t, _ in result.failures + result.errors}
    failed.update(t.id() for t in result.unexpectedSuccesses)
    skipped = {parent_id(t) for t, _ in result.skipped + result.expectedFailures} - failed
    record = dict(start=result.started, passIds=result.passed, fail=sorted(failed), skip=sorted(skipped))
    if result.execution:
        record['execution'] = result.execution.cases
    print(json.dumps(record), flush=True)
    if not result.wasSuccessful():
        return 1
    # A warning may arrive after stopTest; invalidate the run, not an unrelated case.
    return 2 if any(unawaited(warning) for warning in emitted) else 0


def python_cases(raw, execution=None):
    data = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(data, dict))
    if execution is not None:
        observed = data.pop('execution')
    require(set(data) == {'start', 'passIds', 'fail', 'skip'})
    cases = {}
    for key, status in [('passIds', 'pass'), ('skip', 'skip'), ('fail', 'fail')]:
        require(isinstance(data[key], list))
        for name in data[key]:
            require(isinstance(name, str) and name.strip() and name not in cases)
            cases[name] = status
    require(isinstance(data['start'], list) and sorted(cases) == sorted(data['start']))
    if execution is not None:
        require(isinstance(observed, dict) and len(observed) <= MAX_CASES and observed.keys() <= cases.keys())
        count = chars = 0
        for files in observed.values():
            require(isinstance(files, dict) and files)
            for path, lines in files.items():
                require(path.endswith('.py') and '\\' not in path and ':' not in path and path.isprintable())
                require(all(part not in ('', '.', '..') for part in path.split('/')))
                require(isinstance(lines, list) and lines)
                count += len(lines)
                chars += len(path)
                require(count <= MAX_LINES and chars <= MAX_PATH_CHARS)
                require(all(type(n) is int and n > 0 for n in lines) and lines == sorted(set(lines)))
        execution.update(state='observed' if observed.keys() == cases.keys() else 'partial', cases=observed)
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
