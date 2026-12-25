"""Synthetic, offline trial receipts. No network or model execution."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import paired  # noqa: E402


def legacy():
    return [dict(version=v * 64, conditions='f' * 64, items=[
        dict(id='private' + str(i), workload=str(i) * 64, phase='first' if i < 3 else 'change',
             highRisk=i < 2, correct=False, unsafePass=False, falsePositive=False,
             tokens=None, elapsedMs=t, rework=0) for i, t in enumerate((1, 3, 99, 5))]) for v in 'abc']


class Risk(unittest.TestCase):
    def test_wrong_to_wrong_conceals_opposite_high_risk_transitions(self):
        docs = legacy()
        for before, after in ((0, 1), (1, 0)):
            docs[1]['items'][before]['unsafePass'] = True
            docs[2]['items'][after]['falsePositive'] = True
        docs[2]['items'][2]['unsafePass'] = True
        delta = paired.trials(docs)['vsPrevious']
        self.assertEqual(delta['losses'], 0)
        self.assertEqual(delta['newUnsafePass'], 1)
        self.assertEqual(delta['newHighRiskUnsafePass'], 0)
        self.assertEqual(delta['resolvedHighRiskUnsafePass'], 2)
        self.assertEqual(delta['newHighRiskFalsePositive'], 2)
        self.assertEqual(delta['resolvedFalsePositive'], 0)

    def test_relabelled_duplicate_not_a_repeat(self):
        docs = legacy()
        for doc in docs:
            doc['items'].append(dict(doc['items'][0], id='other'))
        with self.assertRaises(ValueError):
            paired.trials(docs)

    def test_cost_by_phase_on_common_denominator(self):
        docs = legacy()
        docs[1]['items'][1]['elapsedMs'] = None
        docs[2]['items'][2]['elapsedMs'] = 198
        result = paired.trials(docs)
        phase = result['vsPrevious']['phases']['first']
        self.assertEqual(phase['cost']['elapsedMs'], {'pairs': 2, 'delta': 99})
        self.assertEqual(phase['distribution']['elapsedMs'],
                         dict(observed=2, missing=1, median=49.5, p95=99, max=99))
        first = result['arms'][2]['phases']['first']
        self.assertEqual(first['elapsedMs'], 202)
        self.assertEqual(first['distribution']['elapsedMs']['median'], 3)
        self.assertEqual(first['distribution']['elapsedMs']['p95'], 198)
        self.assertIsNone(first['distribution']['tokens']['median'])
        self.assertIsNone(result['arms'][1]['elapsedMs'])


MATERIAL = (b'private questions', b'private criteria', b'private scorer')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return json.dumps(data).encode()


def four():
    import trial_receipts as receipts
    arms = legacy()
    arms.append(dict(legacy()[0], version='d' * 64))
    for arm in arms:
        arm['items'][1]['workload'] = '0' * 64
        for i, row in enumerate(arm['items']):
            row['trialId'] = 'trial-' + str(i)
    items = [{k: row[k] for k in ('id', 'workload', 'phase', 'highRisk', 'trialId')} for row in arms[0]['items']]
    plan = dict(conditions='f' * 64, versions=[a['version'] for a in arms], items=items)
    manifest = receipts.seal(*MATERIAL, plan)
    records = []
    for arm, name in zip(arms, ('native', '0.7', '0.8', '0.8.1')):
        arm.update(arm=name, seal=receipts.fingerprint(manifest))
        for row in arm['items']:
            raw = encode(dict(arm=name, seal=arm['seal'], runId=str(len(records)), response=sha(b'ok'), item=row))
            records.append(raw)
            row['proof'] = sha(raw)
    return manifest, arms, records


class Sealed(unittest.TestCase):
    def test_predeclared_repeats_bind_all_material_and_versions(self):
        import trial_receipts as receipts
        manifest, arms, records = four()
        receipts.verify(manifest, *MATERIAL)
        receipts.verify_records(manifest, arms, records[::-1])
        result = paired.trials(arms, manifest)
        self.assertEqual(result['vsPrevious']['total'], 4)
        self.assertEqual(result['vs07']['total'], 4)
        self.assertEqual(result['vsNative']['total'], 4)
        self.assertFalse(result['authorized'] or result['complete'])
        self.assertNotIn('private', str(result))
        for i in range(3):
            altered = list(MATERIAL)
            altered[i] += b' '
            with self.assertRaises(ValueError):
                receipts.verify(manifest, *altered)

    def test_replay_forgery_and_missing_originals(self):
        import trial_receipts as receipts
        manifest, arms, records = four()
        for bad in (records[:-1], records + records[:1], records[1:] + records[1:2]):
            with self.assertRaises(ValueError):
                receipts.verify_records(manifest, arms, bad)
        for change in ({'runId': '1'}, {'arm': '0.8'}, {'item': {}}, {'response': ''}):
            manifest, arms, records = four()
            records[0] = encode(dict(json.loads(records[0]), **change))
            arms[0]['items'][0]['proof'] = sha(records[0])
            with self.assertRaises(ValueError):
                receipts.verify_records(manifest, arms, records)

    def test_reject_unsealed_or_substituted_trials(self):
        manifest, arms, _ = four()
        for invalid, plan in ((arms, None), (arms[::-1], manifest), (arms[:3], manifest)):
            with self.assertRaises(ValueError):
                paired.trials(invalid, plan)
        for k, v in [('trialId', 'trial-1'), ('proof', arms[1]['items'][0]['proof']), ('proof', []),
                     ('highRisk', 1), ('id', 'fake'), ('tokens', False)]:
            manifest, arms, _ = four()
            arms[0]['items'][0][k] = v
            with self.subTest(field=k), self.assertRaises(ValueError):
                paired.trials(arms, manifest)
        for arm in arms:
            arm['items'].pop()
        with self.assertRaises(ValueError):
            paired.trials(arms, manifest)

    def test_cli_requires_both_external_pins_and_redacts(self):
        manifest, arms, _ = four()
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / 'private-plan'
            data = Path(tmp) / 'private-trials'
            plan.write_bytes(encode(manifest))
            data.write_bytes(encode(dict(arms=arms)))
            cmd = [sys.executable, '-IB', ROOT / 'paired.py', '--trials', data, '--trials-sha256',
                   sha(data.read_bytes()), '--manifest', plan, '--manifest-sha256', sha(plan.read_bytes())]
            for code in (0, 2):
                proc = subprocess.run(cmd, capture_output=True, timeout=10)
                self.assertEqual(proc.returncode, code, proc.stderr)
                self.assertNotIn(b'private', proc.stdout + proc.stderr)
                self.assertFalse(json.loads(proc.stdout)['authorized'])
                plan.write_bytes(plan.read_bytes() + b' ')


class Counterexamples(unittest.TestCase):
    def test_equal_totals_still_contain_new_high_risk_errors(self):
        docs = legacy()
        for flag, suffix in [('unsafePass', 'UnsafePass'), ('falsePositive', 'FalsePositive')]:
            docs[1]['items'][0][flag] = True
            docs[2]['items'][1][flag] = True
            result = paired.trials(docs)
            self.assertEqual(result['arms'][1][flag], result['arms'][2][flag])
            self.assertEqual(result['vsPrevious']['newHighRisk' + suffix], 1)
            self.assertEqual(result['vsPrevious']['resolvedHighRisk' + suffix], 1)
            self.assertEqual(result['vsPrevious']['phases']['first']['new' + suffix], 1)

    def test_whole_cohort_rewrite_or_truncation(self):
        for change in ({'phase': 'audit'}, {'highRisk': False}, {'workload': '8' * 64}, None):
            manifest, arms, _ = four()
            for arm in arms:
                if change:
                    arm['items'][0].update(change)
                else:
                    arm['items'].pop()
            with self.assertRaises(ValueError):
                paired.trials(arms, manifest)

    def test_changed_manifest_or_reused_trial_identity(self):
        import trial_receipts as receipts
        manifest, arms, _ = four()
        for key in ('questions', 'criteria', 'scorer', 'conditions'):
            with self.assertRaises(ValueError):
                paired.trials(arms, dict(manifest, **{key: '9' * 64}))
        manifest['items'][1]['trialId'] = 'trial-0'
        with self.assertRaises(ValueError):
            receipts.fingerprint(manifest)


class Batch(unittest.TestCase):
    def test_bind_entire_batch_and_question_without_dividing_cost(self):
        import trial_receipts as tr
        manifest, _, _ = four()
        manifest['items'].pop(1)
        batches = [encode({'arm': arm, 'elapsedMs': 300}) for arm in tr.ARMS]
        scores = [{r['id']: dict(correct=True, unsafePass=False, falsePositive=False)
                   for r in manifest['items']} for _ in tr.ARMS]
        arms, records = tr.batch_records(manifest, scores, batches)
        tr.verify_records(manifest, arms, records)
        self.assertEqual(len(records), 12)
        self.assertEqual(json.loads(records[0])['response'], sha(batches[0]))
        self.assertNotEqual(json.loads(records[0])['runId'], json.loads(records[1])['runId'])
        changed, _ = tr.batch_records(manifest, scores, [batches[0] + b' ', *batches[1:]])
        self.assertNotEqual(changed[0]['items'][2]['proof'], arms[0]['items'][2]['proof'])
        self.assertEqual(changed[1], arms[1])
        result = paired.trials(arms, manifest)
        self.assertEqual(result['vsNative']['cost']['elapsedMs'], dict(pairs=0, delta=None))
        with self.assertRaises(ValueError):
            tr.batch_records(manifest, scores, [batches[0]] * 4)
        scores[0]['private0']['elapsedMs'] = 100
        with self.assertRaises(ValueError):
            tr.batch_records(manifest, scores, batches)
        scores[0]['private0'].pop('elapsedMs')
        manifest['items'].append(dict(manifest['items'][0], id='extra', trialId='repeat'))
        for group in scores:
            group['extra'] = group['private0']
        with self.assertRaises(ValueError):
            tr.batch_records(manifest, scores, batches)
