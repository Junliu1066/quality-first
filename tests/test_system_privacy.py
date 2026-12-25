"""Synthetic prompts and selections must never relax snapshot or outbound checks."""
from pathlib import Path
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
sys.path[:0] = [str(SKILL / 'pr'), str(SKILL / 'scripts')]
import privacy  # noqa: E402
import source_privacy  # noqa: E402


def assignment(expr):
    return 'password' + ' = ' + expr


class SystemPrivacy(unittest.TestCase):
    def test_question(self):
        for prompt in ['是否有效？', '是否已设置?', '是什么？', '为什么为空？',
                       '是否已启用并运行', '是否可见', '是否已绑定且可用。']:
            text = '请检查密码' + prompt
            for path, source in [('help.md', text), ('x.js', 'alert("' + text + '");')]:
                self.assertEqual(source_privacy.analyze(path, None, source.encode()), [])

    def test_question_mixed(self):
        prompt = '账号' + '是否存在？'
        for separator, line in [('，', 1), ('\r\n', 2)]:
            for other in ['账号' + '是Inert？', '账号' + '%3DInert', 'fake' + '@local.invalid']:
                rows = source_privacy.analyze('help.md', None, (prompt + separator + other).encode())
                self.assertEqual([(r['level'], r['line']) for r in rows], [('block', line)])
                self.assertNotIn('Inert', str(rows))
        for suffix in ['是否为Inert？', '是Inert吗？', '是否为“合成值”？', '是否可见：Inert', '是否可见Inert']:
            row, = source_privacy.analyze('help.md', None, ('密码' + suffix).encode())
            self.assertEqual(row['level'], 'block')

    def test_choices(self):
        for path, expr in [('x.py', 'cfg.key if ready else None'), ('x.py', 'None'),
                           ('x.py', 'item.code or ""'), ('x.py', '"" if flag else item.code'),
                           ('x.ts', 'ok ?\n item.key : null;'), ('x.js', 'input.value ?? "";'),
                           ('x.js', 'ok\n ? item.key : null;'), ('x.py', '""'),
                           ('x.js', 'ready ? "" : other;'), ('x.java', 'ok ? a.key : b.key;')]:
            data = assignment(expr).encode()
            rows = source_privacy.analyze(path, data, b'\n' + data)
            self.assertEqual([(r['line'], r['code'], r['level'], r['origin']) for r in rows],
                             [(2, 'SOURCE_REFERENCE', 'warn', 'retained')])

    def test_incomplete_and_defaults(self):
        for path, expr in [('x.py', 'item if ready else get("Inert")'), ('x.py', 'item if ready else'),
                           ('x.py', '"" if ok else "Inert"'), ('x.py', '"" or "Inert"'),
                           ('x.js', ''), ('x.py', ''), ('x.js', 'ok ? a :'), ('x.ts', 'ok ? a : b\n/*note*/ || "Inert";'),
                           ('x.js', 'ok ? a : (b ?? "Inert");'), ('x.js', '"" || "Inert";'),
                           ('x.js', 'ok ? a : b.get("k", "Inert");'), ('x.js', 'ok ? a : b +')]:
            with self.subTest(path=path, index=len(expr)):
                rows = source_privacy.analyze(path, None, assignment(expr).encode())
                self.assertIn('block', [r['level'] for r in rows])

    def test_strict_boundary(self):
        for path, text in [('x.md', '密码' + '是否正确？'), ('x.py', assignment('a if ok else None')),
                           ('x.js', assignment('ok ? a : null;'))]:
            self.assertEqual(privacy.classify(text), {'PASSWORD'})
            row, = source_privacy.analyze_execution(path, None, text.encode())
            self.assertEqual(row['level'], 'block')
        row, = source_privacy.analyze_execution('x.py', None, assignment('cfg.key').encode())
        self.assertEqual(row['level'], 'warn')
