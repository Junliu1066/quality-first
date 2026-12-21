"""Exercise the public review interface against disposable, independently written samples."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'skills/quality-first/pr/review.py'
BASE = '''def render(snapshot, fresh):
    if fresh is None:
        return snapshot
    return snapshot
'''
GOOD = BASE.replace('    return snapshot\n' + '    return snapshot', '    return snapshot\n    return fresh')
OBSERVER = '''import json, sys, hashlib
from pathlib import Path
request = json.load(sys.stdin)
assert set(request) == {'run', 'entry', 'steps', 'root'}
source = Path(request['root'], request['entry'])
sys.path.insert(0, request['root'])
from panel import render
events = []
for step in request['steps']:
    args = step['input']
    value = render(args['first'], args['last'])
    events.append(dict(action=step['action'], ticket=step['ticket'], observed={'output':{'value':value}}, effects=[],
                       entry=hashlib.sha256(source.read_bytes()).hexdigest()))
print(json.dumps(dict(run=request['run'], events=events)))
'''


def step(x, y, expected):
    return dict(action='inspect', input={'first': x, 'last': y},
                expect={'output': {'value': expected}}, effects=[])


class Audit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.old, self.new = self.home / 'old', self.home / 'new'
        self.old.mkdir()
        self.new.mkdir()
        (self.old / 'panel.py').write_text(BASE)
        (self.new / 'panel.py').write_text(GOOD)
        self.observer = self.home / 'observe.py'
        self.observer.write_text(OBSERVER)
        self.spec = self.home / 'rules.json'
        self.args = [self.new, '--before', self.old]
        self.rule = dict(id='S1', source='contract', basis='event-32', entry='panel.py',
                         covers=['panel.py'], fault={'path': 'panel.py', 'op': 'baseline'}, cases={
                             'inspect': dict(role='target', steps=[dict(step(9, 0, 0), fault={'output': {'value': 9}})]),
                             'adjacent': dict(role='neighbor', steps=[step(7, 7, 7)]),
                             'decline': dict(role='negative', steps=[step(7, None, 7)])})

    def cli(self, *options, code=2):
        cmd = [sys.executable, '-IB', CLI, *self.args, '--json', *options]
        proc = subprocess.run(cmd, capture_output=True, text=True, cwd=self.home, timeout=25)
        self.assertEqual(proc.stderr, '')
        self.assertEqual(proc.returncode, code, proc.stdout[:450])
        self.assertNotIn(str(self.home), proc.stdout)
        result = json.loads(proc.stdout)
        self.assertFalse(result['authorized'])
        self.assertFalse(result['complete'])
        return result

    def prepare(self, *rules, code=2):
        stamp = self.cli(code=code)['tree']
        plan = dict(schema=1, tree=stamp, observer=hashlib.sha256(self.observer.read_bytes()).hexdigest(),
                    rules=rules or [self.rule])
        self.spec.write_text(json.dumps(plan))
        self.extra = ['--behavior', self.spec, '--observer', self.observer]
        return self.cli(*self.extra, code=code)

    def exercise(self, code=0, *rules):
        initial = self.prepare(*rules)
        return self.cli(*self.extra, '--exercise', '--expect', initial['subject'], code=code)

    def test_static_is_not_business_confirmation(self):
        report = self.cli()
        self.assertEqual(report['assessment']['business'], 'unknown')
        self.assertEqual(report['assessment']['execution'], 'not-run')
        self.assertEqual(report['obligations'][0]['state'], 'unknown')
        self.assertNotIn('panel.py', json.dumps(report))

    def test_consumption_loss_is_a_lead_not_a_business_verdict(self):
        base = 'from core import choose\ndef show(x, y):\n    return choose(x, y)\n'
        for root in (self.old, self.new):
            (root / 'core.py').write_text('def choose(x,y): return y')
        (self.old / 'panel.py').write_text(base)
        (self.new / 'panel.py').write_text(base.replace('return choose(x, y)', 'choose(x, y)\n    return x'))
        out = self.cli()
        self.assertIn('RESULT_BYPASS', {f['code'] for f in out['findings']})
        self.assertEqual(out['assessment']['business'], 'unknown')
        self.assertIn('distinguish-sources', out['obligations'][0]['probes'])
        (self.new / 'panel.py').write_text(base.replace('return choose(x, y)', 'v = choose(x, y)\n    return v'))
        self.assertNotIn('RESULT_BYPASS', {f['code'] for f in self.cli()['findings']})

    def test_unobserved_file_cannot_be_laundered_by_covers(self):
        (self.new / 'separate.py').write_text('def other(): return 7')
        self.rule['covers'].append('separate.py')
        out = self.exercise(2)
        self.assertEqual(out['assessment']['business'], 'unknown')
        self.assertIn('UNMAPPED_BEHAVIOR', {f['code'] for f in out['findings']})

    def test_old_removed_content_cannot_authorize_executing_a_secret(self):
        (self.old / 'panel.py').write_text(BASE + 'pass' + 'word = "synthetic-marker"\n')
        out = self.exercise(2)
        self.assertFalse(out['business']['rules'][0]['rounds'])
        self.assertIn('UNSAFE_CONTROL', out['business']['rules'][0]['gaps'])

    def test_managed_rejects_unsafe_base_before_any_project_run(self):
        self.configure_project('self.assertEqual(core.number(), 2)', BASE + 'pass' + 'word = "artificial-marker"\n')
        first = self.cli()
        self.assertIn('SENSITIVE_REMOVED', {f['code'] for f in first['findings']})
        out = self.cli('--managed', '--expect', first['subject'], code=1)
        self.assertFalse(out['runs'])
        self.assertIn('UNSAFE_SNAPSHOT', {f['code'] for f in out['findings']})
        self.assertNotIn('artificial-marker', str(out))

    def test_unchanged_private_files_and_bytecode_never_enter_observer(self):
        for name, value in [('unused.py', 'pass' + 'word = "just-a-marker"'), ('.env', 'x=2'),
                            ('module.pyc', 'synthetic'), ('art.png', b'\0\xff')]:
            with self.subTest(name=name):
                paths = [p / name for p in (self.old, self.new)]
                for p in paths:
                    p.write_bytes(value.encode() if isinstance(value, str) else value)
                try:
                    out = self.exercise(1)
                    self.assertFalse(out['business']['executed'])
                    self.assertIn('UNSAFE_SNAPSHOT', {f['code'] for f in out['findings']})
                    self.assertNotIn(name, str(out))
                finally:
                    for p in paths:
                        p.unlink()

    def test_variable_shadowing_never_leaks_value_when_mutating(self):
        self.rule['fault'] = dict(path='panel.py', op='return-argument', line=4, argument='absent')
        row = self.exercise(2)['business']['rules'][0]
        self.assertEqual(row['state'], 'unknown')
        self.assertNotIn('absent', str(row))

    def test_reference_and_placeholder_do_not_demonstrate_a_violation(self):
        for prefix in ('user' + 'Id = row.owner', 'sql = "select code from board where user' + '_id = ?"'):
            for root, expr in [(self.old, '1'), (self.new, '(1)')]:
                (root / 'panel.py').write_text(prefix + '\nn = ' + expr)
            out = self.cli()
            self.assertEqual(out['assessment']['privacy'], 'references')
            self.assertEqual(out['assessment']['business'], 'unknown')
            self.assertIn('retained', [f.get('origin') for f in out['findings']])

    def test_unrelated_block_has_separate_cause(self):
        (self.new / 'panel.py').write_text('pass' + 'word = "synthetic-value"')
        result = self.cli(code=1)
        self.assertEqual(result['assessment']['business'], 'unknown')
        self.assertEqual(result['assessment']['privacy'], 'blocked')
        self.assertNotIn('synthetic-value', str(result))

    def test_relations_are_bidirectional_but_not_runtime_claims(self):
        for root in (self.old, self.new):
            (root / 'First.java').write_text('class First { static int read(){return 2;} }')
            (root / 'Last.java').write_text('class Last { int view(){return First.read();} }')
        (self.new / 'Last.java').write_text('class Last { int view(){return 8;} }')
        out = self.cli('--locations')
        self.assertTrue(any(x['source'] == 'First.java' and x['consumer'] == 'Last.java' and x['snapshot'] == 'base'
                            for x in out['relations']))
        self.assertNotIn('First.java', json.dumps(self.cli()))
        self.assertIn('UNSUPPORTED_SOURCE', [r['code'] for r in out['findings']])

    def test_behavior(self):
        out = self.exercise()
        self.assertEqual(out['assessment']['business'], 'verified')
        row = out['business']['rules'][0]
        self.assertEqual((row['id'], row['basis'], row['sensitivity']), ('S1', 'event-32', 'distinguished'))
        self.assertEqual([r['phase'] for r in row['rounds']], ['fault', 'candidate', 'repeat'])
        self.assertEqual(len({r['run'] for r in row['rounds']}), 3)
        self.assertEqual(out['reviewTasks'][0]['state'], 'evidence-linked')
        self.assertNotIn('panel.py', str(out))

    def test_inferred_truth_cannot_pass_or_run(self):
        self.rule['source'] = 'inferred'
        row = self.exercise(2)['business']['rules'][0]
        self.assertEqual((row['state'], row['rounds']), ('unknown', []))

    def test_fault_that_hits_neighbor_is_not_a_hit(self):
        self.rule['cases']['adjacent']['steps'] = [step(1, 2, 2)]
        out = self.exercise(2)
        self.assertEqual(out['business']['rules'][0]['sensitivity'], 'wrong-fault')

    def test_same_input_does_not_discriminate(self):
        self.rule['cases']['inspect']['steps'] = [dict(step(9, 9, 9), fault={'output': {'value': 0}})]
        self.assertEqual(self.exercise(2)['business']['rules'][0]['sensitivity'], 'survived')

    def test_trivial_target_cannot_certify_source_selection(self):
        (self.old / 'panel.py').write_text(GOOD.replace('return fresh', 'return 0'))
        (self.new / 'panel.py').write_text(BASE)
        self.rule['cases']['inspect']['steps'] = [dict(step(9, 9, 9), fault={'output': {'value': 0}})]
        self.rule['cases']['adjacent']['steps'] = [step(0, 0, 0)]
        out = self.exercise(2)
        row = out['business']['rules'][0]
        self.assertEqual(row['sensitivity'], 'distinguished')
        self.assertEqual(row['state'], 'unknown')
        self.assertIn('NO_INPUT_CONTRAST', row['gaps'])

    def test_declared_source_pair_must_drive_the_fault_coordinate(self):
        self.rule['selection'] = dict(wanted='last', other='first', channel='output', field='value')
        self.assertEqual(self.exercise()['business']['rules'][0]['state'], 'verified')
        self.rule['cases']['inspect']['steps'][0]['input']['unrelated'] = 3
        self.rule['selection']['other'] = 'unrelated'
        row = self.exercise(2)['business']['rules'][0]
        self.assertEqual((row['state'], row['rounds']), ('unknown', []))
        self.assertIn('SELECTION_UNPROVEN', row['gaps'])

    def test_conflicting_oracles_on_same_history_are_not_executed(self):
        other = json.loads(json.dumps(self.rule))
        other.update(source='user', id='B')
        other['cases']['inspect']['steps'][0]['expect']['output']['value'] = 1
        out = self.exercise(2, self.rule, other)
        self.assertFalse(out['business']['executed'])
        self.assertTrue(all('CONFLICTING_EXPECTATIONS' in row['gaps'] for row in out['business']['rules']))

    def test_an_incomplete_later_step_cannot_hide_an_earlier_failure(self):
        self.rule['cases']['inspect']['steps'].append(step(3, 3, 3))
        (self.new / 'panel.py').write_text(GOOD.replace('return fresh', 'return fresh or snapshot'))
        self.observer.write_text(OBSERVER.replace('events=events', 'events=events[:1]'))
        row = self.exercise(1)['business']['rules'][0]
        self.assertEqual(row['state'], 'violated')
        self.assertEqual({d['step'] for d in row['differences']}, {1})
        self.assertIn('OBSERVER_INCOMPLETE', row['gaps'])

    def test_many_differences_are_not_silently_dropped(self):
        target = self.rule['cases']['inspect']['steps'][0]
        target['expect']['output'].update({f'x{i}': 1 for i in range(40)})
        self.observer.write_text(OBSERVER.replace("{'value':value}",
                                 "{'value':value, **({f'x{i}':0 for i in range(40)} if args['first']==9 else {})}"))
        row = self.exercise(1)['business']['rules'][0]
        self.assertTrue(row['differencesTruncated'] or len(row['differences']) == 80)
        self.assertEqual(row['differenceCount'], 80)

    def test_exact_fault_and_actual_wrong_result_are_reported_separately(self):
        (self.new / 'panel.py').write_text(GOOD.replace('return fresh', 'return fresh or snapshot'))
        out = self.exercise(1)
        row = out['business']['rules'][0]
        self.assertEqual((row['state'], row['sensitivity']), ('violated', 'distinguished'))
        difference = row['differences'][0]
        self.assertEqual((difference['channel'], difference['field'], difference['step']), ('output', 'value', 1))
        self.assertEqual(out['assessment']['business'], 'violated')

    def test_fault_and_exercise_do_not_depend_on_real_regression_in_base(self):
        self.rule['fault'] = dict(path='panel.py', op='return-argument', line=4, argument='snapshot')
        out = self.exercise()
        self.assertEqual(out['business']['rules'][0]['sensitivity'], 'distinguished')
        self.assertEqual((self.new / 'panel.py').read_text(), GOOD)

    def test_stale_observer_and_stale_plan_refuse_execution(self):
        initial = self.prepare()
        self.observer.write_text(OBSERVER + '\n')
        result = self.cli(*self.extra, '--exercise', '--expect', initial['subject'], code=3)
        self.assertEqual(result['assessment']['business'], 'unknown')
        self.observer.write_text(OBSERVER)
        self.spec.write_text(self.spec.read_text() + ' ')
        out = self.cli(*self.extra, '--exercise', '--expect', initial['subject'], code=3)
        self.assertNotEqual(out['assessment']['business'], 'verified')

    def test_untrusted_observer_and_unpinned_execution_refused(self):
        self.prepare()
        result = self.cli(*self.extra, '--exercise')
        self.assertFalse(result.get('business', {}).get('executed'))
        self.extra[-1] = self.new / 'panel.py'
        self.assertNotIn('verified', [self.cli(*self.extra)['assessment']['business']])

    def test_incomplete_or_cross_round_receipt_is_not_a_verdict(self):
        for mutation in ("run='previous'", "events=[]", "entry='fake'"):
            with self.subTest(mutation=mutation):
                start = {'run':"run=request['run']", 'events':'events=events',
                         'entry':'entry=hashlib.sha256(source.read_bytes()).hexdigest()'}[mutation.split('=')[0]]
                self.observer.write_text(OBSERVER.replace(start, mutation))
                self.assertEqual(self.exercise(2)['assessment']['business'], 'unknown')

    def test_aliases_and_action_order_cannot_fake_three_cases(self):
        self.rule['cases']['decline']['steps'] = [step(7, 7, 7)]
        out = self.prepare()
        self.assertIn('INVALID_BEHAVIOR', [f['code'] for f in out['findings']])

    def test_undeclared_effect_is_a_violation_not_an_observer_error(self):
        self.observer.write_text(OBSERVER.replace('effects=[]', "effects=['notice']"))
        row = self.exercise(1)['business']['rules'][0]
        self.assertEqual(row['differences'][0]['channel'], 'effects')
        self.assertNotIn('notice', str(row))

    def test_step_replay_when_action_repeats_is_not_evidence(self):
        self.rule['cases']['inspect']['steps'].append(step(3, 3, 3))
        self.observer.write_text(OBSERVER.replace('events=events', 'events=events[::-1]'))
        self.assertEqual(self.exercise(2)['business']['rules'][0]['state'], 'unknown')

    def test_changing_a_past_record_is_detected_before_restoration(self):
        self.rule['cases']['inspect']['steps'].append(step(3, 3, 3))
        (self.new / 'panel.py').write_text(GOOD.replace('return fresh', 'return fresh or snapshot'))
        row = self.exercise(1)['business']['rules'][0]
        self.assertEqual({delta['step'] for delta in row['differences']}, {1})

    def test_unknown_plan_does_not_accept_boolean_version(self):
        self.prepare()
        spec = json.loads(self.spec.read_text())
        self.spec.write_text(json.dumps(dict(spec, schema=True)))
        self.assertIn('INVALID_BEHAVIOR', [x['code'] for x in self.cli(*self.extra)['findings']])

    def test_unmapped_file_and_unknown_basis_do_not_erase_other_proof(self):
        (self.new / 'extra.py').write_text('def ping(): return 43')
        report = self.exercise(2, self.rule, dict(self.rule, id='S2', source='conflict'))
        self.assertEqual([r['state'] for r in report['business']['rules']], ['verified', 'unknown'])
        self.assertIn('UNMAPPED_BEHAVIOR', [f['code'] for f in report['findings']])
        self.assertEqual(report['assessment']['business'], 'unknown')

    def test_four_green_runs_do_not_prove_a_bypassed_entry(self):
        self.configure_project('self.assertEqual(core.number(), 2)')
        first = self.cli()
        report = self.cli('--managed', '--expect', first['subject'], code=0)
        self.assertEqual(len(report['runs']), 4)
        self.assertEqual(report['assessment']['business'], 'unknown')
        self.assertEqual(report['obligations'][0]['projectReach'], 'not-observed')
        self.assertIn('ENTRY_NOT_OBSERVED', [r['code'] for r in report['findings']])
        self.assertNotIn('test_core.py', str(report))
        self.assertNotIn('test_core.Check', str(report))

    def test_hit_of_one_changed_line_is_not_coverage_of_all_sites(self):
        old = GOOD.replace('fresh is None', 'fresh == -1').replace('return fresh', 'return snapshot')
        self.configure_project('from panel import render; self.assertEqual(render(2, None), 2)', old)
        first = self.cli()
        # Both builds must pass: the baseline also returns the first argument for this input.
        item = self.cli('--managed', '--expect', first['subject'], code=0)['obligations'][0]
        self.assertEqual(item['testCount'], 1)
        self.assertEqual(item['changedSites'], [2, 4])
        self.assertEqual(item['missingSites'], [4])
        self.assertEqual(item['projectReach'], 'partial')

    def configure_project(self, assertion, base=BASE):
        fixture = dict(HOME=str(self.home), PATH=os.defpath, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)

        def git(*args):
            return subprocess.check_output(['/usr/bin/git', '-c', 'user.name=Fixture', '-c', 'user.email=',
                                            '-c', 'maintenance.autoDetach=false', '-c', 'gc.autoDetach=false', *args],
                                           env=fixture, cwd=self.new, text=True, stderr=subprocess.PIPE).strip()
        git('init', '--template=', '-b', 'topic')
        (self.new / 'panel.py').write_text(base)
        (self.new / 'core.py').write_text('def number(): return 2')
        (self.new / 'test_core.py').write_text('import unittest, core\nclass Check(unittest.TestCase):\n'
                                               '    def test_number(self): ' + assertion)
        git('add', '--', 'panel.py', 'core.py', 'test_core.py')
        git('commit', '-qm', 'before')
        initial = git('rev-parse', 'HEAD')
        (self.new / 'panel.py').write_text(GOOD)
        git('add', '--', 'panel.py')
        git('commit', '-qm', 'after')
        self.spec.write_text(json.dumps(dict(schema=1, checks=dict(runner='python', required=['test_core.Check.test_number']))))
        self.args = [self.new, '--base', initial, '--policy', self.spec]
        self.spec = self.home / 'behavior.json'

    def contrast(self, assertion):
        self.configure_project(assertion, GOOD + '\n')
        self.rule['fault'] = dict(path='panel.py', op='return-argument', line=4, argument='snapshot')
        first = self.prepare()
        report = self.cli(*self.extra, '--managed', '--exercise', '--expect', first['subject'], code=0)
        row = report['business']['rules'][0]
        self.assertEqual(row['state'], 'verified')
        self.assertEqual(row['sensitivity'], 'distinguished')
        return row['projectChallenge']['state']

    def test_executed_but_equal_input_survives(self):
        self.assertEqual(self.contrast('from panel import render; self.assertEqual(render(1, 1), 1)'), 'survived')

    def test_distinct_input_exposes_reached_mutation(self):
        self.assertEqual(self.contrast('from panel import render; self.assertEqual(render(1, 0), 0)'), 'failed-on-variant')

    def test_missed_path_is_not_a_surviving_reached_mutation(self):
        self.assertEqual(self.contrast('self.assertEqual(core.number(), 2)'), 'not-observed')

    def test_demo_uses_real_cli_and_independent_observations(self):
        p = subprocess.run([sys.executable, '-IB', ROOT / 'behavior_demo.py'], capture_output=True,
                           cwd=self.home, timeout=45, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('verified', p.stdout)
        self.assertIn('violated', p.stdout)
        self.assertIn('survived', p.stdout)
