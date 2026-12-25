"""Run only these synthetic modules. Test package contents and actual loading separately."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'skills/quality-first/pr')]
import resources  # noqa: E402
import system_demo  # noqa: E402


# Use the same observer protocol and check both directions of failure isolation.
ISOLATED = '''def route(jobs, receive, allowed):
    if not allowed:
        return True
    for job, value in jobs:
        receive(job, value)
    return True
'''
LEAK = ISOLATED.replace('receive(job, value)', 'receive(job, "down" if any(v == "down" for _, v in jobs) else value)')


class PackageRuntime(unittest.TestCase):
    def node(self, root, script, enabled=False):
        return subprocess.run([shutil.which('node'), '--input-type=module', '-e', script], cwd=root,
                              env={'ENABLE': str(int(enabled))}, capture_output=True, text=True, timeout=15)

    def test_static_and_real_load_required_optional_and_conditional_paths(self):
        files = {
            'index.mjs': (b"import './required.mjs';\n"
                          b"if (process.env.ENABLE === '1') {\n  await import('./optional.mjs');\n}\n"),
            'required.mjs': b'export const required = true;',
        }
        report = resources.slice_package(files, ['index.mjs'], optional=['optional.mjs'])
        self.assertEqual(report['findings'], [])
        self.assertEqual(report['required'], ['index.mjs', 'required.mjs'])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            load = "await import('./index.mjs');"
            (root / 'index.mjs').write_bytes(files['index.mjs'])
            missing = self.node(root, load)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn('ERR_MODULE_NOT_FOUND', missing.stderr)
            self.assertIn('required.mjs', missing.stderr)
            (root / 'required.mjs').write_bytes(files['required.mjs'])
            disabled = self.node(root, load)
            self.assertEqual(disabled.returncode, 0, disabled.stderr)
            missing = self.node(root, load, True)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn('ERR_MODULE_NOT_FOUND', missing.stderr)
            self.assertIn('optional.mjs', missing.stderr)
            (root / 'optional.mjs').write_text('export const optional = true;\n')
            enabled = self.node(root, load, True)
            self.assertEqual(enabled.returncode, 0, enabled.stderr)

    def test_new_and_old_entries_share_state_but_forked_entries_do_not(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state = 'export const state = { value: 0 };\n'
            (root / 'state.mjs').write_text(state)
            (root / 'old.mjs').write_text("export { state } from './state.mjs';\n")
            for code, expected in ((state, [0, 7]), ("export { state } from './state.mjs';\n", [7, 9])):
                (root / 'new.mjs').write_text(code)
                result = self.node(root, """import { state as a } from './old.mjs';
import { state as b } from './new.mjs';
a.value = 7;
const observed = b.value;
b.value = 9;
console.log(JSON.stringify([observed, a.value]));""")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), expected)

    def test_health_failure_isolation_and_propagation_are_observed_by_behavior_cli(self):
        observer = system_demo.OBSERVER
        rule = system_demo.rule()
        template = rule['cases']['two']['steps'][0]

        def scenario(role, **values):
            trace = template['trace']
            points = {k: dict(trace['points'][k], target=v) for k, v in values.items()}
            demand = dict(x='up', y='up', allowed=role != 'negative') | values
            step = dict(action='run', input=demand, effects=[],
                        expect={'output': {'done': True}}, trace=dict(trace, points=points))
            if role == 'target':
                step['faultTrace'] = dict(trace, points={k: dict(v, target='down') for k, v in points.items()})
            return dict(role=role, steps=[step])

        rule.update(id='isolation', basis='independent', cases={
            'a': scenario('target', x='down', y='up'), 'b': scenario('target', x='up', y='down'),
            'both': scenario('neighbor', x='up', y='up'), 'denied': scenario('negative')})
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            old, new = root / 'old', root / 'new'
            old.mkdir()
            new.mkdir()
            script = root / 'observer.py'
            script.write_text(observer)
            (old / 'route.py').write_text(LEAK)
            (new / 'route.py').write_text(ISOLATED)
            isolated = system_demo.audit(root, old, new, script, rule, 0)
            self.assertEqual((isolated['state'], isolated['sensitivity']), ('verified', 'distinguished'))
            propagated = system_demo.audit(root, new, old, script, rule, 1)
            self.assertEqual((propagated['state'], propagated['sensitivity']), ('violated', 'survived'))
            self.assertEqual([(d['case'], d['field']) for d in propagated['differences']],
                             [('a', 'y'), ('b', 'x'), ('a', 'y'), ('b', 'x')])
            (new / 'route.py').write_text(ISOLATED.replace('if not allowed:', 'if False:'))
            bypass = system_demo.audit(root, old, new, script, rule, 1)
            self.assertEqual([(d['case'], d['channel'], d['actualCount']) for d in bypass['differences']],
                             [('denied', 'unexpected', 2), ('denied', 'unexpected', 2)])
