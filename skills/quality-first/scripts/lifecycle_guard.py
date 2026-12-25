"""Shared unittest checks for short-lived, isolated inventory processes."""
import contextlib
from functools import wraps
import gc
import inspect
import sys
import types
import unittest
import warnings


def checked_method(method, observation=None, *, asynchronous=False):
    if inspect.isgeneratorfunction(method) or inspect.isasyncgenfunction(method):
        raise ValueError('unittest cannot consume a generator')
    if inspect.iscoroutinefunction(method) != asynchronous:
        raise ValueError('fixture or test incompatible with its unittest runner')

    def completed(value):
        if inspect.iscoroutine(value) or inspect.isgenerator(value):
            value.close()
        if value is not None:
            raise AssertionError('test or fixture returned a value instead of completing')

    @wraps(method)
    async def awaited():
        with observation or contextlib.nullcontext():
            completed(await method())

    @wraps(method)
    def synchronous(*args, **kwargs):
        with observation or contextlib.nullcontext():
            completed(method(*args, **kwargs))

    return awaited if asynchronous else synchronous


def guard_case(test, observation=None):
    isolated = isinstance(test, unittest.IsolatedAsyncioTestCase)
    for name in ('setUp', 'tearDown', 'asyncSetUp', 'asyncTearDown'):
        if hasattr(test, name):
            asynchronous = name.startswith('async')
            if asynchronous and not isolated:
                raise ValueError('ignored asynchronous fixture')
            setattr(test, name, checked_method(getattr(test, name), asynchronous=asynchronous))
    method = getattr(test, test._testMethodName)
    awaited = isolated and inspect.iscoroutinefunction(method)
    setattr(test, test._testMethodName, checked_method(method, observation, asynchronous=awaited))


def guard_fixtures(suite):
    # These run outside startTest/stopTest, including before the first test.
    seen = set()
    bindings = []

    def visit(group):
        for test in group:
            if isinstance(test, unittest.TestSuite):
                visit(test)
                continue
            cls = type(test)
            module = sys.modules[cls.__module__]
            for owner, suffix in ((module, 'Module'), (cls, 'Class')):
                if owner in seen:
                    continue
                seen.add(owner)
                for name in ('setUp' + suffix, 'tearDown' + suffix):
                    method = getattr(owner, name, None)
                    if method is not None:
                        descriptor = inspect.getattr_static(owner, name)
                        if owner is cls and isinstance(descriptor, classmethod):
                            wrapped = classmethod(checked_method(descriptor.__func__))
                        elif owner is cls:
                            wrapped = staticmethod(checked_method(method))
                        else:
                            wrapped = checked_method(method)
                        bindings.append((owner, name, wrapped))
    # Resolve inherited bound methods for every concrete class before changing any descriptor.
    visit(suite)
    for owner, name, wrapped in bindings:
        setattr(owner, name, wrapped)


def cleanup_callback(fn, *, allow_async=False):
    def finish(value):
        if inspect.iscoroutine(value) or inspect.isgenerator(value):
            value.close()
            raise AssertionError('unconsumed cleanup')
        if inspect.isasyncgen(value) or inspect.isawaitable(value):
            raise AssertionError('unfinished cleanup')
        return value

    @wraps(fn)
    async def asynchronous(*args, **kwargs):
        return finish(await fn(*args, **kwargs))

    @wraps(fn)
    def cleanup(*args, **kwargs):
        return finish(fn(*args, **kwargs))

    return asynchronous if allow_async and inspect.iscoroutinefunction(fn) else cleanup


@contextlib.contextmanager
def guarded_cleanups():
    # unittest ignores synchronous cleanup return values. Keep normal returns
    # and async cleanup dispatch, but reject callbacks that never run a body.
    base = unittest.TestCase
    original = base.addCleanup
    class_method = vars(base)['addClassCleanup']
    module_method = unittest.case.addModuleCleanup

    def register(self, function, /, *args, **kw):
        wrapped = cleanup_callback(function, allow_async=isinstance(self, unittest.IsolatedAsyncioTestCase))
        return original(self, wrapped, *args, **kw)

    def register_class(cls, function, /, *args, **kw):
        return class_method.__func__(cls, cleanup_callback(function), *args, **kw)

    def register_module(function, /, *args, **kw):
        return module_method(cleanup_callback(function), *args, **kw)

    base.addCleanup = register
    base.addClassCleanup = classmethod(register_class)
    unittest.case.addModuleCleanup = unittest.addModuleCleanup = register_module
    try:
        yield
    finally:
        base.addCleanup = original
        base.addClassCleanup = class_method
        unittest.case.addModuleCleanup = unittest.addModuleCleanup = module_method


def unawaited(warning):
    source = warning.source
    return (warning.category is RuntimeWarning and inspect.iscoroutine(source)
            and str(warning.message).split('\n', 1)[0] ==
            f"coroutine '{source.__qualname__}' was never awaited")


def run_guarded(directory, run):
    # Include imports, fixtures, unreachable cycles and references retained by modules.
    # These processes start fresh, without a pre-existing application event loop.
    with guarded_cleanups(), warnings.catch_warnings(record=True) as emitted:
        warnings.filterwarnings('always', r"^coroutine '.*' was never awaited", RuntimeWarning)
        suite = unittest.defaultTestLoader.discover(directory)
        guard_fixtures(suite)
        result = run(suite)
        gc.collect()
        retained = any(type(obj) is types.CoroutineType and inspect.getcoroutinestate(obj) != inspect.CORO_CLOSED
                       for obj in gc.get_objects())
    for warning in emitted:
        warnings.showwarning(warning.message, warning.category, warning.filename,
                             warning.lineno, file=sys.stderr, line=warning.line)
    if retained:
        print('Unfinished coroutine retained at end of run', file=sys.stderr)
    return result, retained or any(unawaited(warning) for warning in emitted)
