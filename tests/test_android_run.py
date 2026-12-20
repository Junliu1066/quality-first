import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts'
sys.path.insert(0, str(SCRIPTS))
from android_results import instrumentation, controls  # noqa: E402

CASES = ['org.demo.Flow#save']
START = '''INSTRUMENTATION_STATUS: class=org.demo.Flow
INSTRUMENTATION_STATUS: current=1
INSTRUMENTATION_STATUS: id=AndroidJUnitRunner
INSTRUMENTATION_STATUS: numtests=1
INSTRUMENTATION_STATUS: stream=
org.demo.Flow:
INSTRUMENTATION_STATUS: test=save
INSTRUMENTATION_STATUS_CODE: 1
'''
END = START.replace('\norg.demo.Flow:', '.').replace('CODE: 1', 'CODE: 0')
FINAL = '''INSTRUMENTATION_RESULT: stream=
Time: 0.12

OK (1 test)


INSTRUMENTATION_CODE: -1
'''
OK = START + END + FINAL
XML = '<hierarchy><node package="org.demo" resource-id="org.demo:id/count" text="7"/></hierarchy>'


class AndroidTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.adb = Path(tmp.name) / 'adb'
        self.adb.write_bytes(b'fixture')
        self.adb.chmod(0o700)
        self.plan = Path(tmp.name) / 'plan.json'
        self.policy = dict(adb=hashlib.sha256(b'fixture').hexdigest(), package='org.demo',
                           testPackage='org.demo.test', apk='a'*64, testApk='b'*64,
                           cases=CASES, controls={'count': '7'})
        self.serial = 'emulator-5554'
        self.log = []
        self.component = 'org.demo.test/androidx.test.runner.AndroidJUnitRunner'
        self.outputs = {
            'devices -l': 'List of devices attached\nemulator-5554 device transport_id:2\n',
            'getprop ro.kernel.qemu': '1', 'getprop ro.build.version.sdk': '34',
            'cat /proc/sys/kernel/random/boot_id': '12345678-aaaa-bbbb-cccc-dddddddddddd',
            'pm list instrumentation org.demo': f'instrumentation:{self.component} (target=org.demo)',
            'pm path org.demo': 'package:/data/app/demo/base.apk',
            'pm path org.demo.test': 'package:/data/app/tests/base.apk',
            'sha256sum /data/app/demo/base.apk': 'a'*64 + '  /data/app/demo/base.apk',
            'sha256sum /data/app/tests/base.apk': 'b'*64 + '  /data/app/tests/base.apk',
            'am instrument -w -r -e class org.demo.Flow#save ' + self.component: OK,
            'uiautomator dump /dev/tty': XML + 'UI hierchary dumped to: /dev/tty\r\n',
        }

    def fake(self, argv, **kwargs):
        self.assertFalse(kwargs.get('shell', False))
        self.assertEqual(argv[0], str(self.adb))
        args = argv[1:]
        if args != ['devices', '-l']:
            self.assertEqual(args[:3], ['-t', '2', 'shell'])
            args = args[3:]
            if args[0] == '-tt':
                args = args[1:]
        op = ' '.join(args)
        self.log.append(op)
        text = self.outputs[op]
        if isinstance(text, list):
            text = text.pop(0)
        return subprocess.CompletedProcess(argv, 0, text.encode(), b'')

    def collect(self, serial=True, physical=False):
        import android_run
        self.plan.write_text(json.dumps(self.policy))
        self.log.clear()
        with patch('subprocess.run', side_effect=self.fake):
            code, report = android_run.execute(self.adb, self.plan, self.serial if serial else None, physical)
        self.assertIs(report['authorized'], False)
        return code, report

    def test_success_preserves_raw_and_rechecks(self):
        code, report = self.collect()
        self.assertEqual((code, report['environment']), (0, 'emulator'))
        self.assertIn(OK, [row['stdout'] for row in report['raw']])
        self.assertTrue(any(XML in row['stdout'] for row in report['raw']))
        self.assertEqual(self.log.count('sha256sum /data/app/tests/base.apk'), 2)
        self.assertNotEqual(self.collect()[1]['run'], report['run'])

    def test_diagnosis_and_device_consent(self):
        self.assertEqual(self.collect(serial=False)[0], 2)
        self.assertEqual(self.log, ['devices -l'])
        self.outputs['devices -l'] = 'List of devices attached\n'
        self.assertEqual(self.collect()[0], 2)
        self.serial = 'DEVICE1'
        self.outputs['devices -l'] += 'DEVICE1 device transport_id:2\n'
        self.assertEqual(self.collect()[0], 2)
        self.assertEqual(self.log, ['devices -l'])
        self.outputs['getprop ro.kernel.qemu'] = ''
        self.assertEqual(self.collect(physical=True)[1]['environment'], 'device')

    def test_wrong_package_stale_and_swapped_session(self):
        for op, bad, expected in [('pm list instrumentation org.demo', 'wrong', 2),
                                  ('sha256sum /data/app/tests/base.apk', 'c'*64+'  /data/app/tests/base.apk', 3),
                                  ('pm path org.demo', 'package:/data/app/demo/base.apk;id', 2),
                                  ('getprop ro.kernel.qemu', '0', 2)]:
            with patch.dict(self.outputs, {op: bad}):
                self.assertEqual(self.collect()[0], expected)
                self.assertFalse(any(x.startswith('am ') for x in self.log))
        op = 'cat /proc/sys/kernel/random/boot_id'
        self.outputs[op] = [self.outputs[op], '22345678-aaaa-bbbb-cccc-dddddddddddd']
        self.assertEqual(self.collect()[0], 3)

    def test_untrusted_input_never_executes(self):
        import android_run
        with patch('subprocess.run', side_effect=self.fake):
            self.assertEqual(android_run.execute(self.adb)[0], 2)
            self.assertEqual(self.log, [])
        for key, value in [('cases', []), ('cases', CASES * 2), ('package', 'org.demo;id'),
                           ('cases', ['org.demo.Flow#save;id']), ('adb', 'a'*64), ('controls', {})]:
            with patch.dict(self.policy, {key: value}):
                self.assertNotEqual(self.collect()[0], 0)
                self.assertEqual(self.log, [])

    def test_zero_exit_not_proof(self):
        op = next(x for x in self.outputs if x.startswith('am '))
        for data, code in [(FINAL, 2), (OK.replace('CODE: 0', 'CODE: -2'), 1),
                           (OK.replace('CODE: 0', 'CODE: -3'), 2)]:
            with patch.dict(self.outputs, {op: data}):
                self.assertEqual(self.collect()[0], code)
        self.policy['controls'] = {'count': '8'}
        self.assertEqual(self.collect()[0], 1)

    def test_complete_events_and_summary(self):
        self.assertEqual(instrumentation(OK, CASES), {'org.demo.Flow#save': 'PASS'})
        for bad in ('', FINAL, END + FINAL, START + FINAL, START + END, OK + OK,
                    OK.replace('CODE: -1', 'CODE: 0'), OK.replace('1 test', '2 tests'),
                    OK.replace('current=1', 'current=2'), OK.replace('save', 'other'),
                    OK.replace('test=save', 'test=save\nINSTRUMENTATION_STATUS: test=save'),
                    OK.replace('Time:', 'INSTRUMENTATION_RESULT: shortMsg=crash\nTime:'),
                    OK.replace('numtests=1', 'numtests=0'), START + END + START + END + FINAL):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                instrumentation(bad, CASES)
        with self.assertRaises(ValueError):
            instrumentation(OK, CASES + ['org.demo.Flow#missing'])

    def test_skip_failure_not_success(self):
        for code, status in [(-1, 'FAIL'), (-2, 'FAIL'), (-3, 'SKIP'), (-4, 'SKIP')]:
            data = START + END.replace('CODE: 0', f'CODE: {code}') + FINAL
            self.assertEqual(instrumentation(data, CASES), {'org.demo.Flow#save': status})

    def test_ui_package_and_control_identity(self):
        self.assertTrue(controls(XML, 'org.demo', {'count': '7'}))
        self.assertFalse(controls(XML, 'org.demo', {'count': '8'}))
        self.assertFalse(controls(XML, 'org.demo', {'other': '7'}))
        for bad in ('', XML.replace('package="org.demo', 'package="wrong'),
                    XML.replace('</hierarchy>', '<node package="org.demo" resource-id="org.demo:id/count" text="7"/></hierarchy>')):
            with self.assertRaises(ValueError):
                controls(bad, 'org.demo', {'count': '7'})

    def test_hidden_control_or_ancestor_cannot_match(self):
        target = '<node package="org.demo" resource-id="org.demo:id/count" text="7" displayed="true"/>'
        nested = ('<hierarchy><node package="org.demo" visible-to-user="false">'
                  f'<node package="org.demo">{target}</node></node></hierarchy>')
        for xml in (XML.replace('/>', ' visible-to-user="false"/>'),
                    XML.replace('/>', ' displayed="false"/>'),
                    XML.replace('/>', ' visible="false"/>'), nested,
                    XML.replace('/>', ' visibleToUser="false"/>'),
                    XML.replace('/>', ' visibility="gone"/>'),
                    XML.replace('/>', ' hidden="true"/>'),
                    nested.replace('visible-to-user="false"', 'bounds="[0,0][0,0]"'),
                    XML.replace('/>', ' bounds="[2,3][2,9]"/>'),
                    XML.replace('/>', ' bounds="[2,3][9,3]"/>')):
            with self.subTest(xml=xml), patch.dict(self.outputs, {'uiautomator dump /dev/tty': xml}):
                code, report = self.collect()
                self.assertEqual((code, report['status']), (1, 'UI_MISMATCH'))
                self.assertIs(report['uiMatch'], False)

    def test_invalid_ui_evidence_is_unverified(self):
        for attr in ('bounds=""', 'bounds="[0,0][1,1]extra"', 'bounds="[3,1][2,4]"',
                     'bounds="[1,3][4,2]"', 'bounds="[0,0][2147483648,1]"',
                     'visible-to-user="unknown"', 'displayed=""'):
            xml = XML.replace('/>', f' {attr}/>')
            with self.subTest(attr=attr), patch.dict(self.outputs, {'uiautomator dump /dev/tty': xml}):
                code, report = self.collect()
                self.assertEqual((code, report['status']), (2, 'UNVERIFIED'))

    def test_hidden_sibling_does_not_mask_duplicate_id(self):
        tree = ('<hierarchy><node package="org.demo">'
                '<node package="org.demo" visible-to-user="false" resource-id="org.demo:id/other"/>'
                '<node package="org.demo" resource-id="org.demo:id/count" text="7" '
                'visible-to-user="true" bounds="[-1,0][1,1]"/></node></hierarchy>')
        self.assertTrue(controls(tree, 'org.demo', {'count': '7'}))
        with self.assertRaises(ValueError):
            controls(tree.replace('id/other', 'id/count'), 'org.demo', {'count': '7'})
