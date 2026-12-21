"""Independent synthetic occurrences for the PR-only source classifier."""
from pathlib import Path
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
sys.path[:0] = [str(SKILL / 'pr'), str(SKILL / 'scripts')]
from privacy import classify  # noqa: E402
from source_privacy import analyze  # noqa: E402


def pair(expr, op=' = '):
    return 'password' + op + expr


class SourcePrivacy(unittest.TestCase):
    def test_replacement(self):
        a, b = pair('"InertA"'), pair('"InertB"')
        old = (a + '; ' + a + '\n' + pair('req.key')).encode()
        new = ('\n' + pair('req.key') + '\n' + b + '; ' + a).encode()
        found = analyze('unit.py', old, new)
        self.assertCountEqual([(f['origin'], f['line'], f['kind'], f['level']) for f in found], [
            ('retained', 2, 'reference', 'warn'), ('retained', 3, 'literal', 'block'),
            ('introduced', 3, 'literal', 'block'), ('removed', 1, 'literal', 'warn')])
        for f in found:
            self.assertEqual(set(f), {'path', 'line', 'level', 'category', 'origin', 'kind', 'code'})
            self.assertEqual((f['path'], f['category']), ('unit.py', 'PASSWORD'))
        self.assertNotIn('Inert', str(found))
        self.assertNotIn('req.key', str(found))

    def test_source_expressions_do_not_relax_outbound(self):
        for path, source in [('a.py', pair('row["key"]')), ('a.py', pair('request.key')),
                             ('a.ts', 'const ' + pair('form.value;')), ('a.go', pair('readKey(ctx)', ' := ')),
                             ('a.js', 'return {' + pair('input.code', ': ') + '};')]:
            with self.subTest(path=path):
                self.assertEqual(classify(source), {'PASSWORD'})
                self.assertEqual(analyze(path, None, source.encode()), [dict(
                    path=path, line=1, code='SOURCE_REFERENCE', category='PASSWORD',
                    kind='reference', origin='introduced', level='warn')])

    def test_sql_binding_not_quoted_data(self):
        for bind in ('?', ':code', '$1', '%s'):
            query = 'SELECT id FROM accounts WHERE ' + pair(bind)
            for path, text in [('a.sql', query), ('a.py', 'db.execute("' + query + '", args)')]:
                with self.subTest(bind=bind, path=path):
                    row, = analyze(path, None, text.encode())
                    self.assertEqual((row['kind'], row['level']), ('placeholder', 'warn'))
            literal = 'SELECT id FROM accounts WHERE ' + pair(repr(bind))
            row, = analyze('a.sql', None, literal.encode())
            self.assertEqual((row['code'], row['kind']), ('SENSITIVE_CONTENT', 'literal'))

    def test_mixed_same_line_and_multiline(self):
        for path, source in [('a.py', pair('req.attr') + '  # ' + pair('req.attr')),
                             ('a.go', pair('req.attr', ' := ') + ' // ' + pair('req.attr')),
                             ('a.js', '/*\n' + pair('req.attr') + '\n*/'),
                             ('a.py', pair('req.attr or "Inert"')),
                             ('a.ts', 'const ' + pair('req.attr || "Inert";')),
                             ('a.py', pair('"""\nInert\n"""')),
                             ('a.env', pair('req.attr')), ('a.json', '{"' + pair('"foo"', '": ') + '}')]:
            with self.subTest(path=path):
                found = analyze(path, None, source.encode())
                self.assertIn('block', [f['level'] for f in found])
                self.assertTrue(all(f['origin'] == 'introduced' for f in found))

    def test_annotations_and_multiline_reference(self):
        for source in [pair('str = obj.field', ': '), pair('obj.field', ' = \\\n    '),
                       'def lookup(' + pair('str', ': ') + '): return 0']:
            row, = analyze('x.py', None, source.encode())
            self.assertEqual((row['level'], row['kind']), ('warn', 'reference'))
        row, = analyze('x.py', None, pair('str = "Inert"', ': ').encode())
        self.assertEqual((row['level'], row['kind']), ('block', 'literal'))

    def test_lookup_not_fallback(self):
        for path, expr in [('x.py', 'data.get("label")'), ('x.ts', 'data["label"]'),
                           ('x.go', 'os.Getenv("LABEL")'), ('x.py', 're.compile(r"[abc]")')]:
            row, = analyze(path, None, pair(expr).encode())
            self.assertEqual((row['level'], row['kind']), ('warn', 'reference'))
        for expr in ['data.get("label", "Inert")', 'str("Inert")', '"os.getenv(\'LABEL\')"']:
            row, = analyze('x.py', None, pair(expr).encode())
            self.assertEqual(row['level'], 'block')

    def test_review_python_newlines(self):
        for sep in ('\r', '\r\n', '\n'):
            source = sep.join(['x=1', pair('cfg.value'), pair('"Inert"'), ''])
            rows = analyze('x.py', None, source.encode())
            self.assertEqual([(r['line'], r['level']) for r in rows], [(2, 'warn'), (3, 'block')])

    def test_review_nested_python_values(self):
        for index, expr in enumerate(['cache[lookup("Inert")]', 'render(fetch("Inert").value)',
                                      'store[lookup(key or "Inert")]', 'os.getenv("KEY")\n    or "Inert"']):
            with self.subTest(index=index):
                row, = analyze('x.py', None, pair('(' + expr + ')').encode())
                self.assertEqual(row['level'], 'block')
        for expr in ['cache[request.name]', 'render(item.value)', 'data["label"]']:
            row, = analyze('x.py', None, pair(expr).encode())
            self.assertEqual(row['kind'], 'reference')

    def test_review_host_continuations(self):
        for index, expr in enumerate(['cfg.value // fallback\n || "Inert";',
                                      'cfg.value\n /* note */ ?? "Inert";',
                                      'process.env.KEY\n || "Inert";', 'fetch\n("Inert");']):
            with self.subTest(index=index):
                row, = analyze('x.js', None, ('const ' + pair(expr)).encode())
                self.assertEqual(row['level'], 'block')
        row, = analyze('x.js', None, ('const ' + pair('cfg.value // note\nrun();')).encode())
        self.assertEqual(row['kind'], 'reference')

    def test_native_reference_not_embedded_text(self):
        for path, source in [('Vault.java', 'String ' + pair('parcel.getLabel();')),
                             ('Vault.java', 'String ' + pair('System.getenv("LABEL");')),
                             ('Vault.kt', 'val ' + pair('String = parcel.label', ': ')),
                             ('Vault.kts', 'val ' + pair('parcel.label')),
                             ('Vault.swift', 'let ' + pair('String = parcel.label', ': '))]:
            with self.subTest(path=path):
                row, = analyze(path, None, source.encode())
                self.assertEqual((row['level'], row['kind']), ('warn', 'reference'))
        for path, source in [('Vault.java', 'String ' + pair('"parcel.getLabel()";')),
                             ('Vault.java', '// ' + pair('parcel.getLabel();')),
                             ('Vault.java', 'String s = "' + pair('parcel.getLabel();') + '";'),
                             ('Vault.java', 'String ' + pair('parcel.getLabel().orElse("Inert");')),
                             ('Vault.kt', 'val ' + pair('parcel.label ?: "Inert"')),
                             ('Vault.swift', 'let ' + pair('parcel.label ?? "Inert"'))]:
            row, = analyze(path, None, source.encode())
            self.assertEqual((row['level'], row['code']), ('block', 'SENSITIVE_CONTENT'))

    def test_native_sql_bindings(self):
        for suffix in ('.java', '.kt', '.kts', '.swift'):
            with self.subTest(suffix=suffix):
                query = 'SELECT route FROM depot WHERE '
                source = 'db.prepare("' + query + pair('?') + '");'
                row, = analyze('Route' + suffix, None, source.encode())
                self.assertEqual((row['level'], row['kind']), ('warn', 'placeholder'))
                source = 'db.prepare("' + query + pair("'Inert'") + '");'
                row, = analyze('Route' + suffix, None, source.encode())
                self.assertEqual((row['level'], row['kind']), ('block', 'literal'))

    def test_signature_multiplicity(self):
        a, b = 'one' + '@' + 'local.invalid', 'two' + '@' + 'local.invalid'
        rows = analyze('x.txt', a.encode(), (a + ', ' + b).encode())
        self.assertCountEqual([(r['category'], r['origin']) for r in rows],
                              [('EMAIL', 'retained'), ('EMAIL', 'introduced')])

    def test_removed_and_encoded(self):
        old = ('\n' + pair('"Inert"')).encode()
        row, = analyze('a.py', old, None)
        self.assertEqual((row['line'], row['level'], row['code']), (2, 'warn', 'SENSITIVE_REMOVED'))
        new = (pair('obj.key') + '\n# ' + pair('Inert', '%3D')).encode()
        found = analyze('a.py', None, new)
        self.assertIn(('block', 2), [(f['level'], f['line']) for f in found])
        self.assertEqual(analyze('a.py', None, b'run()'), [])
