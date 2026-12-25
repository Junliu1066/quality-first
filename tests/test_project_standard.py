import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / 'skills/quality-first/pr/standard.py'


class ProjectStandard(unittest.TestCase):
    def test_empty_reviewed_conflicting_and_stale(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        root = home / 'project'
        root.mkdir()
        args = [sys.executable, '-IB', CLI, root]
        self.assertIn('未识别业务实现', subprocess.check_output(args, text=True))
        self.assertEqual(list(root.iterdir()), [])
        (root / 'book.py').write_text('def record(x): return x\n')
        (root / 'test_book.py').write_text('from book import record\ndef test_book(): assert record(1) == 1\n')
        text = subprocess.check_output(args, text=True)
        stamp = re.search('核对快照：`([^`]+)', text)[1]
        sample = dict(source='book.py', test='test_book.py', reuse='入口', avoid='退款',
                      decision='reviewed', evidence='f'*64,
                      pins={f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in root.iterdir()})
        rule = dict(id='B01', revision='1', basis='业务约定', entry='网页', alternate='导入', decision='扣款',
                    writer='账本', readback='流水', target='一次', negative='拒绝', neighbor='新笔正常',
                    forbid='重复', example=sample) | {'except': '撤销'}
        context = home / 'context.json'
        for decision, expected in [('conflict', '不采纳'), ('reviewed', '可借鉴')]:
            sample['decision'] = decision
            context.write_text(json.dumps(dict(snapshot=stamp, rules=[rule])))
            cmd = args + ['--context', context, '--sha256', hashlib.sha256(context.read_bytes()).hexdigest()]
            result = subprocess.check_output(cmd, text=True)
            self.assertIn(expected, result)
            self.assertIn('导入', result)
        (root / 'book.py').write_text('raise RuntimeError()')
        stale = subprocess.run(cmd, capture_output=True)
        self.assertNotEqual(stale.returncode, 0)
        self.assertEqual(stale.stdout, b'')
