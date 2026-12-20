"""Inert synthetic markers only; no tests use the operator's notebook."""
from argparse import Namespace
import base64
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills/quality-first/scripts'
sys.path.insert(0, str(SCRIPTS))
import memory_notes  # noqa: E402


def marker():
    return 'Canary' + '92x' * 7


def assignments():
    for name in ('api_key', '密码', '账号', 'cookie', 'client_secret'):
        yield name + '=' + marker()
    yield marker() + '@' + 'example.invalid'


class PrivacyTest(unittest.TestCase):
    def test_note_refuses_direct_values(self):
        for index, text in enumerate(assignments()):
            with self.subTest(index=index), self.assertRaises(ValueError):
                memory_notes.note(text)

    def test_categories_and_serialization(self):
        from privacy import classify
        value = marker()
        samples = [
            ('SECRET', json.dumps(dict([('apiKey', value)]))),
            ('SECRET', 'export SERVICE_CLIENT_SECRET' + '=' + value),
            ('SECRET', 'const api_key = `' + value + '`;'),
            ('SECRET', '访问密钥' + '：' + value),
            ('ACCOUNT', json.dumps(dict([('用户名', value)]))),
            ('ACCOUNT', 'login,account\n1,' + value),
            ('ACCOUNT', '"account","' + value + '"'),
            ('PASSWORD', '登录密码' + '是' + value),
            ('PASSWORD', 'pwd' + ': ' + value),
            ('PASSWORD', json.dumps(json.dumps(dict([('密码', value)])))),
            ('TOKEN', 'accessToken' + ': ' + value),
            ('TOKEN', 'token' + '=' + 'example'),
            ('TOKEN', 'ghp_' + value),
            ('TOKEN', 'github_pat_' + value),
            ('TOKEN', 'sk-proj-' + value),
            ('SECRET', 'AKIA' + 'A3' * 8),
            ('AUTHORIZATION', 'Authorization' + ': Basic ' + value),
            ('AUTHORIZATION', 'Bearer ' + value),
            ('COOKIE', 'Set-Cookie' + ': sid=' + value),
            ('CREDENTIAL_URL', 'https:\\/\\/u:' + value + '@host.invalid/path'),
            ('PRIVATE_KEY', '-----BEGIN ' + 'OPENSSH PRIVATE KEY-----'),
            ('EMAIL', value + r'\u0040example.invalid'),
            ('PHONE', '+86 139 ' + '0000 ' * 2),
            ('RAW_RECEIPT', json.dumps(dict([('rawReceipt', value)]))),
            ('RAW_RECEIPT', 'receipt_data' + ': ' + value),
            ('RAW_RECEIPT', '原始回执' + '：' + value),
        ]
        for index, (expected, text) in enumerate(samples):
            with self.subTest(index=index):
                self.assertIn(expected, classify(text))
        self.assertEqual(classify(' '.join(assignments())),
                         {'SECRET', 'PASSWORD', 'ACCOUNT', 'COOKIE', 'EMAIL'})

    def test_explanations_and_references_not_values(self):
        from privacy import classify
        for text in ('账号、密码和访问令牌必须保密', '用环境变量提供 API_KEY，不能记录 Cookie',
                     'access_token', 'password_reset', 'https://github.com/example/repo',
                     'task-management-important', 'visible-to-user="false"', 'secret_name',
                     'PASSWORD' + '=${DB_PASSWORD}',
                     'apiKey' + ' = process.env.API_KEY', 'token' + ' = os.getenv("ACCESS_TOKEN")',
                     'token' + ': $TOKEN', 'Authorization' + ': Bearer ' + '${ACCESS_TOKEN}'):
            self.assertEqual(classify(text), set())

    def test_long_line_still_checks_tail(self):
        from privacy import classify
        self.assertEqual(classify('a' * 200000 + ' ' + next(assignments())), {'SECRET'})

    def test_phone_boundary_in_fingerprints(self):
        from privacy import classify
        number = '139' + '0' * 8
        self.assertEqual(classify('a' * 30 + number + 'd' * 23), set())
        self.assertEqual(classify('联系' + number + '本人'), {'PHONE'})

    def test_env_with_plain_fallback_and_embedded_receipts(self):
        from privacy import classify
        for prefix in ('process.env.API_KEY || ', 'os.getenv("API_KEY") or ', '${KEY:-', '$KEY + '):
            with self.subTest(prefix=prefix):
                self.assertIn('SECRET', classify('apiKey' + '=' + prefix + marker()))
        for field in ('receiptBase64', 'receipt_raw', 'raw_receipt_data', 'signedTransactionInfo',
                      'rawResponse', 'rawBody', 'rawPayload', 'receiptPayload'):
            with self.subTest(field=field):
                self.assertIn('RAW_RECEIPT', classify(field + '=' + marker()))

    def test_policy_can_be_shared_as_source(self):
        from privacy import classify
        for path in (Path(__file__), SCRIPTS / 'privacy.py'):
            self.assertEqual(classify(path.read_text(encoding='utf-8')), set(), path.name)

    def test_inline_originals_not_encoder_calls(self):
        from privacy import classify
        for field in ('raw', 'base64'):
            for value in (marker(), [marker()], {'body': marker()}):
                with self.subTest(field=field, kind=type(value).__name__):
                    self.assertIn('RAW_RECEIPT', classify(json.dumps({field: value})))
        self.assertEqual(classify('raw = base64.b64encode(data)'), set())
        self.assertEqual(classify('raw = object_bytes(data)'), set())
        self.assertEqual(classify('raw = []'), set())

    def test_nested_and_transport_encodings_cannot_hide_sensitive_values(self):
        from privacy import classify
        from urllib.parse import quote
        pair = next(assignments())
        for i, sample in enumerate((quote(pair, safe=''), base64.b64encode(pair.encode()).decode(),
                                    'api\u200b' + '_key' + '=' + marker(),
                                    'ＡＰＩ＿ＫＥＹ' + '＝' + marker(), '--' + 'password ' + marker(),
                                    '密码' + ' ' + marker(), 'user' + 'Name=' + marker())):
            with self.subTest(index=i):
                self.assertTrue(classify(sample))
        self.assertFalse(classify('修复密码重置后原页面状态错误'))


class NotebookPrivacyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / 'project'
        shutil.copytree(ROOT / 'examples', self.root)
        self.store = self.home / '.quality-first'
        self.identifier = 'ghp_' + marker()

    def cli(self, *args, module='price', code=2):
        proc = subprocess.run([sys.executable, '-IB', SCRIPTS / 'memory.py', self.root, module, *args],
                              env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)),
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        self.assertFalse(marker().encode() in proc.stdout + proc.stderr)
        self.assertEqual(proc.returncode, code)
        self.assertFalse(proc.stderr)
        report = json.loads(proc.stdout)
        self.assertIs(report['authorized'], False)
        if code == 2:
            self.assertEqual(report['status'], 'UNVERIFIED')
        return report

    def test_sensitive_ids_and_parse_errors_do_not_echo_or_persist(self):
        for index, args in enumerate([('bug', self.identifier, '仅复现'), ('confirm', marker()),
                                      ('propose', marker(), '--' + marker()), (marker(),),
                                      ('propose', 'https://example.invalid/' + marker())]):
            with self.subTest(index=index):
                self.cli(*args)
        self.cli('propose', '草案', module=self.identifier)
        self.assertFalse(any(self.store.glob('*.sqlite3')))

    def test_sensitive_reference_is_not_learned(self):
        source = 'https://github.com/example/repo/blob/' + 'a' * 40 + '/'
        args = ['--license', 'MIT', '--lesson', '隔离', '--applies', '新建', '--exclude', '保留',
                '--counterexample', '覆盖', '--control', '只读', '--decision', '0', '--source']
        self.cli('learn', self.identifier, *args, source + 'main.py')
        self.cli('learn', 'trial', *args, source + self.identifier)
        self.assertFalse(any(self.store.glob('*.sqlite3')))

    def test_old_values_stop_history_confirmation_and_new_writes(self):
        revision = self.cli('propose', '草案', code=0)['revision']
        path = next(self.store.glob('*.sqlite3'))
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('UPDATE events SET detail=?', (next(assignments()),))
        before = path.read_bytes()
        for action in (('history',), ('recall',), ('bug', 'B1', '安全摘要')):
            self.cli(*action)
        with patch.object(Path, 'home', return_value=self.home), patch('sys.stdin.isatty', return_value=True), \
                patch('sys.stdout.isatty', return_value=True), patch('builtins.print') as show, \
                patch('builtins.input', return_value=f'CONFIRM {revision}') as ask:
            with self.assertRaises(ValueError):
                memory_notes.record(Namespace(command='confirm', revision=revision), self.root, 'price')
            show.assert_not_called()
            ask.assert_not_called()
        self.assertTrue(path.read_bytes() == before)

    def test_dirty_historical_topic_cannot_hide_behind_latest_entry(self):
        self.cli('bug', 'B1', '初报', code=0)
        self.cli('bug', 'B1', '补充', code=0)
        path = next(self.store.glob('*.sqlite3'))
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('UPDATE events SET detail=? WHERE id=1', (self.identifier,))
        self.cli('recall')
        self.cli('history')

    def test_old_urls_and_unknown_schema_are_not_echoed_or_repaired(self):
        self.cli('propose', '草案', code=0)
        path = next(self.store.glob('*.sqlite3'))
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('UPDATE events SET detail=?', ('https://example.invalid/' + marker(),))
        self.cli('recall')
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('ALTER TABLE events RENAME COLUMN id TO other')
        before = path.read_bytes()
        self.cli('history')
        self.assertTrue(path.read_bytes() == before)

    def test_case_and_scope_checked_before_adapter(self):
        policy = self.root / 'policy.json'
        doc = json.loads(policy.read_text())
        adapter = self.root / 'adapter.py'
        adapter.write_text('from pathlib import Path\nPath("unexpected").touch()\n')
        args = ['--policy', policy, '--trusted-adapter', adapter]
        shutil.copytree(self.root / 'shop', self.root / self.identifier)
        self.cli('run', self.root / self.identifier, *args)
        doc['cases']['business'].append(self.identifier)
        policy.write_text(json.dumps(doc))
        self.cli('run', self.root / 'shop', *args)
        self.assertFalse((self.root / 'unexpected').exists())
        self.assertFalse(any(self.store.glob('*.sqlite3')))

    def test_safe_summary_is_recallable_without_authority(self):
        text = '密码重置失败时保持原状态'
        self.cli('bug', 'B1', text, code=0)
        for item in assignments():
            self.cli('propose', item)
        self.assertEqual([row['detail'] for row in self.cli('history', code=0)['records']], [text])
        self.assertFalse(any(marker().encode() in path.read_bytes() for path in self.store.iterdir()))

    def test_multiple_serialization_layers_cannot_persist_or_reappear(self):
        nested = json.dumps(dict([('password', marker())]))
        for _ in range(3):
            nested = json.dumps(nested)
        self.cli('propose', nested)
        self.assertFalse(any(self.store.glob('*.sqlite3')))
        self.cli('propose', '普通摘要', code=0)
        path = next(self.store.glob('*.sqlite3'))
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('UPDATE events SET detail=?', (nested,))
        before = path.read_bytes()
        self.cli('history')
        self.assertTrue(path.read_bytes() == before)
