"""Only disposable synthetic samples; the command must never print matched content."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts'
CLI = SCRIPTS / 'outbound.py'
MARK = 'private-fixture-do-not-print'
SENSITIVE = ('api' + '_key' + '=' + MARK).encode()
SAFE = '修复报告：三次操作自检。'.encode()


def archive(members, *, note=b''):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as z:
        z.comment = note
        for name, payload in members:
            z.writestr(name, payload)
    return stream.getvalue()


class OutboundTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / MARK
        self.root.mkdir()
        self.text = self.root / 'change.md'
        self.text.write_bytes(SAFE)
        self.bundle = self.root / 'candidate.zip'
        self.env = dict(PATH=os.defpath, HOME=tmp.name, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_TERMINAL_PROMPT='0', GIT_ALLOW_PROTOCOL='')

    def run_cli(self, code, *args):
        proc = subprocess.run([sys.executable, '-IB', CLI, *args], cwd=self.root, env=self.env,
                              capture_output=True, timeout=15)
        self.assertNotIn(MARK.encode(), proc.stdout + proc.stderr)
        self.assertEqual(proc.stderr, b'')
        self.assertEqual(proc.returncode, code, proc.stdout[:200])
        result = json.loads(proc.stdout)
        self.assertIs(result['authorized'], False)
        self.assertEqual(result['status'], ['NO_MATCH', 'BLOCK', 'UNVERIFIED', 'STALE'][code])
        return result

    def git(self, *args):
        return subprocess.check_output(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture',
                                        '-c', 'core.hooksPath=/dev/null', *args], cwd=self.root,
                                       env=self.env, stderr=subprocess.PIPE).strip().decode()

    def commit(self, message='saved'):
        self.git('add', '--all')
        self.git('commit', '-q', '-m', message)
        return self.git('rev-parse', 'HEAD')

    def repo(self):
        self.git('init', '-q', '-b', 'main')
        return self.commit()

    def test_clean_file_exact_digest_and_invalidated_snapshot(self):
        result = self.run_cli(0, 'files', self.text)
        self.assertEqual(result['files'], 1)
        self.assertEqual(result['sha256'], hashlib.sha256(SAFE).hexdigest())
        self.run_cli(0, 'files', self.text, '--expect', result['scopeSha256'])
        same = self.root / 'different.md'
        same.write_bytes(SAFE)
        self.run_cli(3, 'files', same, '--expect', result['scopeSha256'])
        self.text.write_bytes(SAFE + b' more')
        self.run_cli(3, 'files', self.text, '--expect', result['scopeSha256'])

    def test_accepts_system_path_alias_without_accepting_file_symlink(self):
        alias = Path(str(self.root).removeprefix('/private')) / 'change.md' \
            if str(self.root).startswith('/private/') else self.text
        self.assertEqual(alias.read_bytes(), SAFE)
        self.run_cli(0, 'files', alias)
        link = self.root / 'linked.md'
        link.symlink_to(self.text)
        self.run_cli(2, 'files', link)

    def test_scope_binds_names_and_order_even_for_identical_bytes(self):
        other = self.root / 'change2.md'
        other.write_bytes(SAFE)
        checked = self.run_cli(0, 'files', self.text, other)['scopeSha256']
        self.run_cli(0, 'files', self.text, other, '--expect', checked)
        self.run_cli(3, 'files', other, self.text, '--expect', checked)
        self.run_cli(2, 'files', self.text, self.text)

    def test_raw_reports_or_encoded_data_cannot_be_shared_as_json(self):
        sample = self.root / 'notes.json'
        encoded = base64.b64encode(SENSITIVE).decode()
        for i, value in enumerate(({'run': {'independentRaw': encoded}}, [{'trace': encoded}],
                                   {'source': encoded}, {'description': encoded}, {'stderr': MARK},
                                   {'records': [{'phone': MARK}]}, {'stdout': [MARK]},
                                   {'note': json.dumps({'raw': encoded})}, dict(raw=dict(base64=encoded)))):
            with self.subTest(index=i):
                sample.write_text(json.dumps(value))
                self.run_cli(1, 'files', sample)
        sample.write_text('{"status":"LOCAL_PASS","count":3}')
        self.run_cli(0, 'files', sample)
        for broken in ('{"one":1,"one":2}', '{"one":', '{"one":NaN}'):
            sample.write_text(broken)
            self.run_cli(2, 'files', sample)

    def test_mixed_payload_preserves_definite_block_when_one_item_is_unknown(self):
        binary = self.root / 'photo.jpg'
        binary.write_bytes(b'\xff\x00')
        self.text.write_bytes(SENSITIVE)
        self.run_cli(1, 'files', binary, self.text)
        self.bundle.write_bytes(archive([('photo.jpg', b'\xff\x00'), ('notes.md', SENSITIVE)]))
        self.run_cli(1, 'files', self.bundle)

    def test_alias_and_opaque_artifact_must_not_pass_as_plain_text(self):
        for name in ('secrets.json', '.dev.vars', 'recording.mov', 'customers.csv', 'sample.tar',
                     'users.xlsx', 'id_ed25519.pub', 'devices.db-journal', 'storage-state.json',
                     'screenshot.png', '.env.backup', 'private_key.txt', 'real-users.json'):
            with self.subTest(name=name):
                p = self.root / name
                p.write_bytes(SAFE)
                self.run_cli(1, 'files', p)

    def test_content_scan_is_not_waived_for_test_data(self):
        tests = self.root / 'tests'
        tests.mkdir()
        sample = tests / 'normal.py'
        sample.write_bytes(SENSITIVE)
        result = self.run_cli(1, 'files', self.text, sample)
        self.assertEqual(result['issues'][0]['item'], 2)
        self.assertNotIn('sha256', result)
        self.assertNotIn('scopeSha256', result)
        self.assertEqual(sample.read_bytes(), SENSITIVE)

    def test_private_types_and_aliases_are_not_shareable(self):
        for name in ('.env', '.env.staging', 'id_rsa', 'cookie.jar', 'data.db-wal', 'backup.sql',
                     'copy.sqlite3', 'trace.har', 'debug.log', 'auth.json', 'secret.pem',
                     'storageState.json', 'capture.pcap', 'screenshots/home.png', 'secrets/notes.md'):
            with self.subTest(name=name):
                p = self.root / name
                p.parent.mkdir(exist_ok=True)
                p.write_bytes(SAFE)
                self.run_cli(1, 'files', name)
        link = self.root / 'report.txt'
        link.symlink_to(self.text)
        self.run_cli(2, 'files', link)
        os.link(self.text, self.root / 'other')
        self.run_cli(2, 'files', self.text)

    def test_no_error_or_argument_echo_and_no_empty_success(self):
        self.run_cli(2, 'files')
        self.run_cli(2, 'files', self.root / MARK)
        self.run_cli(2, 'files', '--' + MARK)
        self.run_cli(2, MARK)
        for payload in (b'\xff\x00', b'', b'x' * 2_097_153, b'\x00a', b'PK\x03\x04invalid'):
            self.text.write_bytes(payload)
            self.run_cli(2, 'files', self.text)

    def test_standard_zip_scans_every_member_and_never_extracts(self):
        for code, second in ((0, SAFE), (1, SENSITIVE)):
            self.bundle.write_bytes(archive([('notes.txt', SAFE), ('资料/samples.txt', second)]))
            result = self.run_cli(code, 'files', self.bundle)
            self.assertEqual(result['files'], 2)
            if code:
                self.assertEqual(result['issues'][0]['member'], 2)
        self.assertFalse((self.root / '资料').exists())

    def test_unsafe_zip_paths_and_metadata_do_not_pass(self):
        clean = archive([('a.txt', SAFE)])
        link = zipfile.ZipInfo('link')
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        extra = zipfile.ZipInfo('extra.txt')
        extra.extra = b'\x11\x11\x02\x00ab'
        for data in [archive([]), archive([('../escape', SAFE)]), archive([('A', SAFE), ('a', SAFE)]),
                     archive([('data.zip', clean)]), archive([('a', SAFE)], note=SENSITIVE),
                     archive([(link, b'readme.txt')]), archive([(extra, SAFE)]), clean[:-2],
                     SENSITIVE + clean, clean + SENSITIVE, clean.replace(b'a.txt', b'a\x00txt')]:
            self.bundle.write_bytes(data)
            self.run_cli(2, 'files', self.bundle)
        self.bundle.write_bytes(archive([('cache/.env.test', SAFE)]))
        self.run_cli(1, 'files', self.bundle)

    def test_index_reads_staged_bytes_not_worktree_or_ignores(self):
        self.repo()
        self.run_cli(2, 'index', self.root)
        self.text.write_bytes(SENSITIVE)
        self.git('add', 'change.md')
        self.text.write_bytes(SAFE)
        before = (self.root / '.git/index').read_bytes()
        self.run_cli(1, 'index', self.root)
        self.assertEqual((self.root / '.git/index').read_bytes(), before)
        self.text.write_bytes(b'safe update')
        self.git('add', 'change.md')
        self.text.write_bytes(SENSITIVE)
        self.run_cli(0, 'index', self.root)
        (self.root / '.gitignore').write_text('.env\n')
        (self.root / '.env').write_bytes(SAFE)
        self.git('add', '-f', '.env')
        self.run_cli(1, 'index', self.root)

    def test_first_index_and_explicitly_stale_index(self):
        self.git('init', '-q', '-b', 'main')
        self.git('add', 'change.md')
        check = self.run_cli(0, 'index', self.root)
        self.text.write_bytes(b'other')
        self.git('add', 'change.md')
        self.run_cli(3, 'index', self.root, '--expect', check['scopeSha256'])
        self.text.write_bytes(SENSITIVE)
        self.git('add', 'change.md')
        self.run_cli(1, 'index', self.root)

    def test_history_cannot_pass_by_treating_a_tag_as_a_commit(self):
        self.repo()
        self.git('tag', '-a', 'release', '-m', 'tagged')
        tag = self.git('rev-parse', 'refs/tags/release')
        self.text.write_bytes(b'new')
        head = self.commit()
        self.run_cli(2, 'history', self.root, '--base', tag, '--head', head)

    def test_previously_deleted_secret_is_still_in_outgoing_history(self):
        base = self.repo()
        p = self.root / 'plain.txt'
        p.write_bytes(SENSITIVE)
        self.commit()
        p.unlink()
        head = self.commit()
        result = self.run_cli(1, 'history', self.root, '--base', base, '--head', head)
        self.assertEqual(result['commits'], 2)
        self.assertEqual(result['issues'][0]['commit'], 1)

    def test_history_covers_side_parents_even_if_merge_keeps_clean_tree(self):
        base = self.repo()
        self.git('switch', '-qc', 'side')
        self.text.write_bytes(SENSITIVE)
        self.commit()
        self.git('switch', '-q', 'main')
        self.git('merge', '--no-ff', '-s', 'ours', 'side', '-m', 'integrate')
        head = self.git('rev-parse', 'HEAD')
        self.run_cli(1, 'history', self.root, '--base', base, '--head', head)

    def test_history_checks_metadata_path_and_never_prints_them(self):
        base = self.repo()
        self.text.write_bytes(b'clean')
        head = self.commit(SENSITIVE.decode())
        self.run_cli(1, 'history', self.root, '--base', base, '--head', head)
        item = self.root / (MARK + '@' + 'example.invalid')
        item.write_bytes(SAFE)
        self.run_cli(1, 'history', self.root, '--base', head, '--head', self.commit())

    def test_history_requires_exact_range_and_includes_root_on_first_push(self):
        base = self.repo()
        self.text.write_bytes(b'new clean change')
        head = self.commit()
        args = ['history', self.root]
        self.run_cli(0, *args, '--base', base, '--head', head)
        first = self.run_cli(0, *args, '--all-ancestors', '--head', head)
        self.assertEqual(first['commits'], 2)
        self.run_cli(2, *args, '--base', head, '--head', head)
        self.run_cli(2, *args, '--base', 'HEAD~1', '--head', head)
        self.run_cli(2, *args, '--base', base, '--head', 'HEAD')
        self.run_cli(3, *args, '--all-ancestors', '--head', base)
        self.assertEqual(self.git('rev-parse', 'HEAD'), head)
