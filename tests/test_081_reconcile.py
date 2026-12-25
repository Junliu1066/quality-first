import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

CLI = Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts/reconcile.py'
SPEC = importlib.util.spec_from_file_location('reconcile', CLI)
reconcile = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reconcile)
ANCHOR = 'QF_TRUSTED_RECONCILE_SHA256'
SUBJECT = 'a' * 64


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Reconcile(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.repo = self.home / 'repo'
        self.repo.mkdir()
        self.plan = dict(subject=SUBJECT, source='contract', mode='each', expected={'A': [7], 'B': [0, 1]})
        self.trace = dict(subject=SUBJECT, source='observer', observed={'A': [7], 'B': [0, 1]})
        self.claims = {'A': ['ok', 7, 'equal'], 'B': ['ok', 1, 'equal']}
        self.manifest = self.home / 'manifest'

    def bundle(self):
        index = {'subject': SUBJECT}
        for key in ('plan', 'trace', 'claims'):
            path = self.home / key
            path.write_bytes(json.dumps(getattr(self, key)).encode())
            index[key] = {'path': key, 'sha256': sha(path)}
        self.manifest.write_bytes(json.dumps(index).encode())
        return sha(self.manifest)

    def offline(self, code):
        self.bundle()
        args = [sys.executable, '-IB', CLI]
        for key in ('plan', 'trace'):
            path = self.home / key
            args.extend([path, sha(path)])
        p = subprocess.run([*args, '--check-claims'], input=(self.home / 'claims').read_bytes(),
                           capture_output=True, timeout=10)
        self.assertEqual(p.returncode, code, p.stdout)
        self.assertNotIn(b'private', p.stdout + p.stderr)
        return json.loads(p.stdout)

    def test_short_observation_does_not_erase_independent_violation(self):
        self.trace['observed'] = {'B': [0], 'A': [8]}
        result = self.offline(1)
        self.assertEqual(result['rows'][0], dict(case=1, step=1, status='bug', reason='different'))
        self.assertEqual(result['incomplete'], [2])
        self.trace['observed']['A'] = [7]
        self.assertEqual(self.offline(2)['incomplete'], [2])

    def test_missing_case_keeps_evidence_even_under_legacy_exit_code(self):
        self.trace['observed'] = {'A': [8]}
        result = self.offline(2)
        self.assertEqual(result['rows'], [dict(case=1, step=1, status='bug', reason='different')])
        self.assertEqual(result['incomplete'], [2])
        self.assertEqual(result['missingObservations'], [2])

    def test_pinned_missing_case_does_not_cancel_violation_or_admit_other_identities(self):
        self.trace['observed'] = {'A': [8]}
        result = self.formal(self.bundle())
        self.assertEqual(result['status'], 'BLOCK')
        self.assertFalse(result['confirmed'])
        self.assertEqual(result['incomplete'], [2])
        self.trace['observed']['private-case'] = [0]
        mixed = self.formal(self.bundle())
        self.assertEqual(mixed['status'], 'UNVERIFIED')
        self.assertEqual(mixed['extraObservations'], 1)
        self.trace['observed'] = {'A': [8]}
        self.trace['subject'] = self.plan['subject'] = 'b' * 64
        other = self.formal(self.bundle())
        self.assertEqual(other['status'], 'UNVERIFIED')
        self.assertNotIn('rows', other)

    def test_answers_are_accounted_for_individually(self):
        self.claims = {'A': ['ok', 'private-value', 'equal'], 'private-extra': ['bug', 1, 'different']}
        result = self.offline(2)
        self.assertEqual(result['missingClaims'], [2])
        self.assertEqual(result['extraClaims'], 1)
        self.assertEqual(result['mismatchedClaims'], [1])
        self.assertEqual(result['conflicts'], [1, 2])
        self.claims = {'A': ['ok', 7, 'equal'], 'B': ['ok', 1, 'equal'], 'private-extra': []}
        self.assertEqual(self.offline(2)['mismatchedClaims'], [])

    def test_receipt_binds_original_bytes_not_just_the_verdict(self):
        result = self.offline(0)
        self.assertFalse(result['confirmed'])
        verification = result['receipt']
        for key in ('plan', 'trace', 'claims'):
            self.assertEqual(verification[key + 'Sha256'], sha(self.home / key))
        self.assertEqual(verification['mode'], 'each')
        self.assertEqual(verification['toolSha256'], sha(CLI))
        self.assertEqual(verification['subject'], SUBJECT)
        self.claims = dict(reversed(self.claims.items()))
        self.assertNotEqual(verification['claimsSha256'], self.offline(0)['receipt']['claimsSha256'])

    def formal(self, anchor, subject=SUBJECT, root=None):
        with patch.dict(os.environ, {ANCHOR: anchor}):
            result = reconcile.review(self.manifest, subject, roots=[root or self.repo])
        self.assertIs(result['authorized'], False)
        self.assertNotIn('private', str(result))
        return result

    def test_trusted_manifest_must_be_external_and_current(self):
        anchor = self.bundle()
        result = self.formal(anchor)
        self.assertEqual(result['status'], 'MATCH')
        self.assertIs(result['confirmed'], True)
        self.assertEqual(result['receipt']['manifestSha256'], anchor)
        for invalid in (self.formal(''), self.formal('b' * 64), self.formal(anchor, 'c' * 64),
                        self.formal(anchor, root=self.home)):
            self.assertEqual(invalid['status'], 'UNVERIFIED')
            self.assertIs(invalid['confirmed'], False)
        (self.home / 'trace').write_bytes(b'private')
        self.assertEqual(self.formal(anchor)['status'], 'UNVERIFIED')

    def test_bad_answer_digest_cannot_cancel_a_pinned_violation(self):
        anchor = self.bundle()
        (self.home / 'claims').write_bytes(b'private')
        self.assertEqual(self.formal(anchor)['status'], 'UNVERIFIED')
        self.trace['observed']['A'] = [8]
        anchor = self.bundle()
        (self.home / 'claims').write_bytes(b'private')
        result = self.formal(anchor)
        self.assertEqual(result['status'], 'BLOCK')
        self.assertIs(result['confirmed'], False)
