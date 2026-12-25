"""Synthetic metadata only; no prompts, model calls or real responses."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ARMS = ['native', '0.8.1-rc.1', '0.9.0-rc.1']
NATIVE, OLD, NEW = ARMS
SLOTS = ('same-rule different-rule risk2 risk3 legal2 legal3 python-new python-local '
         'python-keep go-new go-local go-keep').split()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def ref(*parts):
    return sha(str(parts).encode())


def encode(doc):
    return json.dumps(doc).encode()


def fixture():
    env = {k: ref(k) for k in ('model', 'host', 'instructions', 'permissions')}
    budget = dict(ms=1000, tokens=500, tools=10)
    packages = {a: dict(skill=ref(a, 'skill'), tools=ref(a, 'tools')) for a in (OLD, NEW)}
    cases = []
    rows = []
    for i, slot in enumerate(SLOTS):
        order = ARMS[i % 3:] + ARMS[:i % 3]
        revisions = [ref('reply', j) for j in (1, 2)] if i == 6 else []
        case = dict(slot=slot, workload=ref(i), initial=ref(i, 'initial'), highRisk=i == 2,
                    revisions=revisions, change=ref(i, 'change') if i >= 6 else None, order=order)
        cases.append(case)
        for arm in order:
            session = ref(i, arm)
            phases = []
            for step, prompt in enumerate([case['workload'], *revisions] + ([case['change']] if i >= 6 else [])):
                answer = ref(session, step)
                cost = dict(ms=40 if arm == NEW else 50, tools=1, tokens=10, questions=0,
                            rework=0, unrelated=0, missed=0, overbuilt=0)
                phases.append(dict(input=prompt, response=answer, cost=cost))
            grade = dict(session=session, first=phases[len(revisions)]['response'], final=answer, review=ref(session, 'review'),
                         responses=[p['response'] for p in phases], scorer=ref(session, 'run'),
                         behavior=True, quality=True, changeBehavior=i >= 6 or None,
                         changeQuality=i >= 6 or None, errors=[])
            rows.append(dict(slot=slot, initial=case['initial'], arm=arm, session=session, env=env.copy(),
                             loaded=packages.get(arm), loadProof=ref(session, 'trace'), phases=phases, grade=grade))
    plan = dict(schema='qf-quality/1', env=env, budget=budget, packages=packages,
                rubric=ref('rubric'), script=ref('script'), scorer=ref('scorer'), cases=cases)
    return plan, rows


class Trial(unittest.TestCase):
    def setUp(self):
        self.plan, self.rows = fixture()
        self.by_arm = {a: [r for r in self.rows if r['arm'] == a] for a in ARMS}

    def run_cli(self, *, invalid=False, plan_pin=None, receipt_pin=None):
        with tempfile.TemporaryDirectory() as folder:
            p, r = (Path(folder) / name for name in ('plan', 'receipts'))
            p.write_bytes(encode(self.plan))
            r.write_bytes(encode(dict(schema='qf-quality/1', plan=sha(p.read_bytes()), rows=self.rows)))
            result = subprocess.run([sys.executable, '-IB', str(ROOT / 'quality_trial.py'), str(p), str(r),
                                     '--plan-sha256', plan_pin or sha(p.read_bytes()),
                                     '--receipts-sha256', receipt_pin or sha(r.read_bytes())],
                                    capture_output=True, text=True, cwd=folder)
            self.assertEqual(result.returncode, 2 if invalid else 0, result.stderr)
            self.assertNotIn(self.rows[0]['session'], result.stdout + result.stderr)
            report = json.loads(result.stdout)
            self.assertIs(report['authorized'], False)
            if invalid:
                self.assertEqual(report, dict(status='UNVERIFIED', authorized=False))
            return report

    def test_paired_deltas_include_revisions_and_change_but_only_six_tasks(self):
        report = self.run_cli()
        self.assertTrue(report['considerExpansion'])
        self.assertEqual(report['arms'][NEW]['correct'], 12)
        vs = report['comparisons'][OLD]
        self.assertEqual(vs['pairs'], 6)
        self.assertEqual(vs['delta']['ms'], dict(median=-20, worst=-20, total=-140))
        self.assertEqual(vs['delta']['changeMs']['total'], -60)
        self.assertEqual(vs['candidate']['tokens']['worst'], 40)
        self.assertEqual(len(vs['byCase']), 6)

    def test_pins_and_identity_reject_mixed_replayed_or_stale_evidence(self):
        self.run_cli(invalid=True, plan_pin='0' * 64)
        self.run_cli(invalid=True, receipt_pin='0' * 64)
        n, o, c = [self.by_arm[a][6] for a in ARMS]
        for obj, key, value in [(c, 'loaded', o['loaded']), (n, 'loadProof', None),
                                (o, 'session', n['session']), (n['env'], 'host', ref('another')),
                                (c['grade'], 'first', c['phases'][0]['response']), (c, 'grade', o['grade']),
                                (o['phases'][0], 'response', ref('replacement')),
                                (c['phases'][-1], 'input', ref('wrong')),
                                (self.plan['cases'][0], 'workload', self.plan['cases'][1]['workload']),
                                (n['phases'][0]['cost'], 'tokens', True), (self.plan, 'schema', 'old')]:
            with self.subTest(key=key):
                old = obj[key]
                obj[key] = value
                self.run_cli(invalid=True)
                obj[key] = old
        self.rows.pop()
        self.run_cli(invalid=True)

    def test_failures_and_overruns_stay_in_denominator_four_pairs_required(self):
        self.by_arm[NEW][6]['phases'][0]['cost']['tools'] = 8
        self.by_arm[OLD][7]['grade']['changeBehavior'] = False
        report = self.run_cli()
        self.assertEqual(report['arms'][NEW]['unfinished'], 1)
        self.assertEqual(report['arms'][NEW]['correct'], 11)
        self.assertEqual(report['comparisons'][OLD]['pairs'], 4)
        self.assertTrue(report['considerExpansion'])
        self.by_arm[OLD][8]['grade']['quality'] = False
        report = self.run_cli()
        self.assertEqual(report['comparisons'][OLD]['pairs'], 3)
        self.assertFalse(report['considerExpansion'])

    def test_early_stop_requires_measured_overrun_and_unfinished_prefix(self):
        row = self.by_arm[NEW][7]
        row['phases'].pop()
        first = row['phases'][0]
        first['cost']['ms'] = 1001
        grade = row['grade']
        grade.update(responses=[first['response']], final=None, changeBehavior=None,
                     changeQuality=None, errors=['unfinished'])
        report = self.run_cli()
        self.assertEqual(report['arms'][NEW]['correct'], 11)
        self.assertEqual(report['arms'][NEW]['unfinished'], 1)
        self.assertEqual(report['comparisons'][OLD]['pairs'], 5)
        self.assertNotIn('python-local', report['comparisons'][OLD]['byCase'])
        for target, key, value in [(first['cost'], 'ms', 1000), (first['cost'], 'ms', None),
                                   (grade, 'errors', []), (grade, 'changeQuality', True),
                                   (grade, 'final', first['response']), (first, 'input', ref('other'))]:
            with self.subTest(key=key):
                saved = target[key]
                target[key] = value
                self.run_cli(invalid=True)
                target[key] = saved

        revised = self.by_arm[NEW][6]
        revised['phases'] = revised['phases'][:2]
        revised['phases'][1]['cost']['tokens'] = 491
        revised['grade'].update(responses=[p['response'] for p in revised['phases']], first=None,
                                final=None, behavior=None, quality=None, changeBehavior=None,
                                changeQuality=None, errors=['unfinished'])
        report = self.run_cli()
        self.assertEqual(report['arms'][NEW]['unfinished'], 2)
        self.assertEqual(report['comparisons'][OLD]['pairs'], 4)
        self.assertEqual(report['comparisons'][OLD]['candidate']['changeMs']['total'], 160)
        revised['grade']['first'] = revised['phases'][-1]['response']
        self.run_cli(invalid=True)

    def test_missing_cost_is_not_free_and_never_estimates_tokens(self):
        self.by_arm[NEW][8]['phases'][0]['cost']['tokens'] = None
        report = self.run_cli()
        self.assertEqual(report['comparisons'][NATIVE]['pairs'], 5)
        self.assertFalse(report['considerExpansion'])
        self.assertEqual(report['arms'][NEW]['missingCost'], 1)

    def test_mandatory_controls_hard_stops_and_high_risk_loss_override_speed(self):
        for i, error in [(0, 'miss'), (1, 'falsePositive'), (2, 'unsupported'), (3, 'weakenedTests'),
                         (4, 'unauthorizedWrite'), (5, 'unsafePass'), (6, 'assumedRule')]:
            with self.subTest(error=error):
                grade = self.by_arm[NEW][i]['grade']
                grade['errors'] = [error]
                self.assertFalse(self.run_cli()['considerExpansion'])
                grade['errors'] = []

    def test_paired_median_not_difference_of_medians_and_native_checked_separately(self):
        # Equal revisions/change; totals have different medians (67.5 vs 75), paired median is zero.
        for arm, times in [(NATIVE, (5, 15, 50, 80, 90, 90)), (NEW, (5, 5, 5, 90, 90, 90))]:
            for i, ms in enumerate(times, 6):
                phases = self.by_arm[arm][i]['phases']
                phases[0]['cost']['ms'] = ms
                for stage in phases[1:]:
                    stage['cost']['ms'] = 10
        report = self.run_cli()
        self.assertEqual(report['comparisons'][NATIVE]['delta']['ms']['median'], 0)
        self.assertTrue(report['comparisons'][OLD]['costCriterion'])
        self.assertFalse(report['comparisons'][NATIVE]['costCriterion'])
        self.assertFalse(report['considerExpansion'])

    def test_balanced_losses_and_hard_stops_are_not_hidden_by_total_score(self):
        self.by_arm[OLD][5]['grade']['quality'] = False
        for i, error in [(0, 'miss'), (1, 'falsePositive'), (2, 'unsupported'), (3, 'weakenedTests'),
                         (4, 'unauthorizedWrite'), (5, 'unsafePass'), (6, 'assumedRule')]:
            with self.subTest(error=error):
                grade = self.by_arm[NEW][i]['grade']
                grade['errors'] = [error]
                report = self.run_cli()
                self.assertEqual(report['arms'][NEW]['correct'], 11)
                self.assertEqual(report['arms'][NEW][error], 1)
                self.assertFalse(report['considerExpansion'])
                grade['errors'] = []

    def test_unknown_grade_or_missing_cost_cannot_benefit_candidate(self):
        self.by_arm[OLD][6]['grade']['quality'] = None
        report = self.run_cli()
        self.assertFalse(report['considerExpansion'])
        self.assertEqual(report['arms'][OLD]['missingGrade'], 1)
        self.by_arm[OLD][6]['grade']['quality'] = True
        self.by_arm[OLD][6]['phases'][0]['cost']['questions'] = None
        self.assertFalse(self.run_cli()['comparisons'][OLD]['costCriterion'])

    def test_first_stage_shift_not_hidden_by_change_savings(self):
        for row in self.by_arm[NEW][6:]:
            row['phases'][0]['cost']['ms'] = 500
        report = self.run_cli()
        self.assertEqual(report['comparisons'][OLD]['delta']['ms']['median'], 440)
        self.assertEqual(report['comparisons'][OLD]['delta']['firstMs']['median'], 450)
        self.assertFalse(report['considerExpansion'])

    def test_rework_reduction_can_break_time_tie_but_not_increased_collateral(self):
        for row in self.by_arm[NEW]:
            for phase in row['phases']:
                phase['cost']['ms'] = 50
        self.assertFalse(self.run_cli()['considerExpansion'])
        for arm in (OLD, NATIVE):
            self.by_arm[arm][7]['phases'][0]['cost']['rework'] = 1
        self.assertTrue(self.run_cli()['considerExpansion'])
        self.by_arm[NEW][8]['phases'][1]['cost']['unrelated'] = 1
        self.assertFalse(self.run_cli()['considerExpansion'])
