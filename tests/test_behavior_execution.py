"""Managed Python observations are per test, not import or inventory evidence."""
from pathlib import Path
import sys
import unittest


SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
sys.path[:0] = [str(SKILL / 'pr'), str(SKILL / 'scripts')]
from evidence import measure  # noqa: E402


SOURCE = b'''def route(count):
    if count > 0:
        return 'open'
    return 'closed'
'''


class BehaviorExecution(unittest.TestCase):
    def measured(self, tests, *names):
        files = {'actions.py': SOURCE, 'test_flow.py': b'import unittest\nclass Flow(unittest.TestCase):\n' + tests}
        spec = dict(runner='python', required=['test_flow.Flow.' + name for name in names])
        return measure('head', files, set(), spec)

    def test_execution(self):
        result = self.measured(b'''    def test_import(self):
        import actions
        self.assertTrue(callable(actions.route))
    def test_open(self):
        from actions import route
        for _ in range(3):
            self.assertEqual(route(2), 'open')
    def test_closed(self):
        from actions import route
        self.assertEqual(route(0), 'closed')
''', 'test_import', 'test_open', 'test_closed')
        self.assertEqual(result['status'], 'MATCH')
        self.assertEqual(result['execution']['state'], 'observed')
        cases = result['execution']['cases']
        self.assertEqual(set(cases['test_flow.Flow.test_import']), {'test_flow.py'})
        self.assertEqual(cases['test_flow.Flow.test_open']['actions.py'], [2, 3])
        self.assertEqual(cases['test_flow.Flow.test_closed']['actions.py'], [2, 4])
        self.assertEqual(result['passed'], 3)

    def test_fixture_and_cwd(self):
        result = self.measured(b'''    def setUp(self):
        import actions, os
        actions.route(0)
        os.chdir('..')
    def test_action(self):
        import actions
        self.assertEqual(actions.route(1), 'open')
''', 'test_action')
        self.assertEqual(result['status'], 'MATCH')
        self.assertEqual(result['execution']['cases']['test_flow.Flow.test_action'],
                         {'actions.py': [2, 3], 'test_flow.py': [8, 9]})

    def test_unstable_or_incomplete(self):
        for body, names in [(b'open("extra", "wb").close()', ['test_one']),
                            (b'pass', ['test_two']), (b'self.skipTest("later")', ['test_one'])]:
            result = self.measured(b'    def test_one(self): ' + body + b'\n', *names)
            self.assertEqual(result['status'], 'NEEDS_EVIDENCE')
            self.assertEqual(result['execution'], {'state': 'unavailable', 'cases': {}})

    def test_trace_interrupted(self):
        result = self.measured(b'''    def test_one(self):
        import sys, actions
        sys.settrace(None)
        self.assertEqual(actions.route(0), 'closed')
''', 'test_one')
        self.assertEqual(result['status'], 'MATCH')
        self.assertEqual(result['execution'], {'state': 'partial', 'cases': {}})

    def test_worker_flags_are_private(self):
        result = self.measured(b'''    def test_one(self):
        import sys
        self.assertEqual(sys.argv[1:], [])
''', 'test_one')
        self.assertEqual(result['status'], 'MATCH')

    def test_resource_limit(self):
        body = b'    def test_one(self):\n' + b'        value = 1\n' * 65537
        result = self.measured(body, 'test_one')
        self.assertEqual(result['passed'], 1)
        self.assertEqual(result['execution'], {'state': 'partial', 'cases': {}})

    def test_failure_keeps_case(self):
        result = self.measured(b'''    def test_failure(self):
        import actions
        self.assertEqual(actions.route(1), 'closed')
''', 'test_failure')
        self.assertEqual(result['status'], 'BLOCK')
        self.assertEqual(result['failed'], ['test_flow.Flow.test_failure'])
        self.assertEqual(result['execution']['cases']['test_flow.Flow.test_failure']['actions.py'], [2, 3])
