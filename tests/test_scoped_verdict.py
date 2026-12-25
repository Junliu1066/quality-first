from pathlib import Path
import json
import hashlib
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1]/'skills/quality-first/scripts/verdict.py'


class ScopedVerdict(unittest.TestCase):
    def test_pinned_plan_distinguishes_advice_failure_and_missing_review(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        common = dict(subject='a'*64, revision='R1')
        rules = dict(WRITE=dict(kind='check', expect=dict(count=1, foreign=0)), STYLE=dict(kind='advice'),
                     RECHECK=dict(kind='review', author='writer', reviewer='peer', expect=dict(retained=3)))
        plan, bundle = home/'plan', home/'bundle'
        plan.write_text(json.dumps(dict(common, rules=rules)))
        command = [sys.executable, '-IB', CLI, '--plan', plan, '--bundle', bundle, '--subject', common['subject'],
                   '--plan-pin', hashlib.sha256(plan.read_bytes()).hexdigest()]
        records = dict(WRITE=dict(subject='a'*64, observed=dict(count=1, foreign=0)),
                       RECHECK=dict(subject='a'*64, reviewer='peer', evidence='c'*64, observed=dict(retained=3)))

        def run(code):
            bundle.write_text(json.dumps(dict(common, records=records)))
            result = subprocess.run(command + ['--bundle-pin', hashlib.sha256(bundle.read_bytes()).hexdigest()],
                                    capture_output=True)
            self.assertEqual(result.returncode, code, result.stderr)
            report = json.loads(result.stdout)
            self.assertFalse(report['authorized'])
            return report

        self.assertEqual(run(0)['advice'], ['STYLE'])
        records['RECHECK']['reviewer'] = 'writer'
        self.assertTrue(run(2)['gaps'])
        records['WRITE']['observed']['count'] = True
        self.assertEqual(run(1)['blocks'], ['WRITE:count'])
        del records['WRITE']
        self.assertEqual(len(run(2)['gaps']), 2)
        plan.write_text('{}')
        self.assertEqual(run(2)['gaps'], ['INPUT_OR_BINDING'])
