"""Candidate-only native references and directional, snapshot-local investigation."""
from pathlib import Path
import sys
import unittest


SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
sys.path[:0] = [str(SKILL / 'pr'), str(SKILL / 'scripts')]
import relations  # noqa: E402
from symbols import Facts, extract  # noqa: E402


def index(files):
    facts = {path: extract(path, files) for path in files}
    relations.enrich(files, facts)
    return facts


class BehaviorRelations(unittest.TestCase):
    def test_consumer(self):
        facts = index({
            'domain/A.java': b'package core; public class A { public int size(){return 1;} }',
            'other/A.java': b'package other; public class A {}',
            'lib/Build.java': b'package core;\nclass Build { static A make() {return new A();} }',
            'view/View.java': b'package core;\nclass View { int count(){var a=Build.make(); return a.size();} }',
            'app/E.java': b'package app;\nimport core.View;\nclass E { int read(View v){return v.count();} }',
        })
        self.assertEqual(facts['lib/Build.java'].engine, 'java-lexical')
        self.assertTrue(all('UNSUPPORTED_SOURCE' in fact.gaps and not fact.imports for fact in facts.values()))
        self.assertEqual(relations.context(facts, {'view/View.java'}), [
            dict(source='domain/A.java', consumer='lib/Build.java', line=2, kind='possible-import'),
            dict(source='lib/Build.java', consumer='view/View.java', line=2, kind='possible-import'),
            dict(source='view/View.java', consumer='app/E.java', line=2, kind='possible-import'),
        ])

    def test_explicit_qualification_and_static_import_do_not_merge_packages(self):
        facts = index({
            'one.java': b'package one; class Source { static int load(){return 1;} }',
            'two.java': b'package two; class Source { static int load(){return 2;} }',
            'Page.java': b'package two; import static one.Source.load; class Page { int x=load(); }',
            'Use.java': b'package two; class Use { int x=one.Source.load(); }',
            'Other.java': b'package two; import outside.Source; class Other { Source x; }',
        })
        for path in ('Page.java', 'Use.java'):
            self.assertEqual(facts[path].possible_imports, {'one.java': 1})
        self.assertFalse(facts['Other.java'].possible_imports)

    def test_kotlin_alias_top_level_return_and_java_parameter(self):
        facts = index({
            'J.java': b'package model; public class Item {}',
            'K.kt': b'package shop\nimport model.Item as UnitItem\nfun make(): UnitItem = UnitItem()',
            'U.kt': b'package shop\nfun use() = make().toString()',
            'Screen.kts': b'import shop.use as show\nshow()',
            'Noise.kt': b'package news\nfun make() = 0',
            'Member.kt': b'package shop\nobject Shelf { fun make() = 1 }',
        })
        self.assertEqual(facts['K.kt'].engine, 'kotlin-lexical')
        self.assertEqual(facts['K.kt'].possible_imports, {'J.java': 2})
        self.assertEqual(facts['U.kt'].possible_imports, {'K.kt': 2})
        self.assertEqual(facts['Screen.kts'].possible_imports, {'U.kt': 1})
        self.assertEqual(len(relations.context(facts, {'J.java'})), 3)

    def test_swift_module_return_and_instance(self):
        facts = index({
            'Sources/Hill/API.swift': b'public struct Tile { public func value() -> Int { 1 } }',
            'Sources/Plain/API.swift': b'public struct Tile {}',
            'Sources/Hill/Builders/B.swift': b'public func build() -> Tile { Tile() }',
            'Sources/App/UI.swift': b'import Hill\nfunc render(_ t: Tile) -> Int {t.value()}',
            'Sources/App/Main.swift': b'import Hill\nlet n = render(build())',
        })
        self.assertEqual(facts['Sources/App/UI.swift'].engine, 'swift-lexical')
        self.assertEqual(facts['Sources/App/UI.swift'].possible_imports, {'Sources/Hill/API.swift': 2})
        self.assertEqual(facts['Sources/App/Main.swift'].possible_imports,
                         {'Sources/Hill/Builders/B.swift': 2, 'Sources/App/UI.swift': 2})
        self.assertEqual(len(relations.context(facts, {'Sources/Hill/API.swift'})), 4)

    def test_wildcard_ambiguity_and_non_code(self):
        facts = index({
            'one.kt': b'package one\nclass Type', 'two.kt': b'package two\nclass Type',
            'usage.kt': b'import one.*\nimport two.*\nval item=Type()',
            'comment.kt': b'package one\n/* Type() */ val text = """\nType()\n""" // Type()',
            'else.kt': b'package three\nval x = Type()',
        })
        self.assertEqual(facts['usage.kt'].gaps['AMBIGUOUS_IMPORT'], 3)
        self.assertEqual(facts['usage.kt'].possible_imports, {'one.kt': 3, 'two.kt': 3})
        self.assertFalse(facts['comment.kt'].possible_imports)
        self.assertFalse(facts['else.kt'].possible_imports)

    def test_direction_is_not_an_undirected_closure_or_cross_version_join(self):
        old = {'a': Facts(), 'b': Facts(imports={'a': 7}), 'c': Facts(possible_imports={'b': 9}),
               'side': Facts(imports={'a': 2}), 'entry': Facts()}
        new = dict(old, c=Facts(), entry=Facts(imports={'c': 3}))
        self.assertEqual(relations.context(old, {'b'}), [
            dict(source='a', consumer='b', line=7, kind='import'),
            dict(source='b', consumer='c', line=9, kind='possible-import'),
        ])
        self.assertEqual(relations.context(new, {'b'}), [dict(source='a', consumer='b', line=7, kind='import')])

    def test_limit_and_cycles(self):
        facts = {str(n): Facts(imports={str((n + 1) % 2048): 1}) for n in range(2048)}
        self.assertEqual(len(relations.context(facts, {'0'})), 2048)
        facts['more'] = Facts(imports={'0': 2})
        with self.assertRaisesRegex(ValueError, '^RELATION_LIMIT$'):
            relations.context(facts, {'0'})

    def test_typed_extension_calls_require_matching_receiver(self):
        for ext, declarations, member, calls in (
            ('swift', b'struct Shape {}', b'extension Shape { func draw() {} }',
             b'func show(_ item: Shape) {\n item.draw() }'),
            ('kt', b'class Shape', b'fun Shape.draw() {}',
             b'fun show() { val item = Shape()\n item.draw() }'),
        ):
            with self.subTest(language=ext):
                facts = index({'A.' + ext: declarations, 'B.' + ext: member, 'C.' + ext: calls,
                               'D.' + ext: b'var other = Other()\nother.draw()'})
                self.assertEqual(facts['B.' + ext].possible_imports, {'A.' + ext: 1})
                self.assertEqual(facts['C.' + ext].possible_imports, {'A.' + ext: 1, 'B.' + ext: 2})
                self.assertFalse(facts['D.' + ext].possible_imports)

    def test_same_name_variable_and_default_package_are_not_imports(self):
        facts = index({'A.kt': b'package p\nfun data() = 1', 'B.kt': b'package p\nclass Widget',
                       'C.kt': b'package p\nfun read(data: Widget) = data.size()',
                       'D.kt': b'class Widget', 'E.kt': b'package p\nfun size() = Widget.size()'})
        self.assertEqual(facts['C.kt'].possible_imports, {'B.kt': 2})
        self.assertEqual(facts['E.kt'].possible_imports, {'B.kt': 2})

    def test_repeated_ambiguous_expansion_has_a_hard_budget(self):
        files = {f'{n}.kt': b'class Repeated' for n in range(300)}
        files['Use.kt'] = b'\n'.join(f'Repeated.method{n}()'.encode() for n in range(1000))
        facts = index(files)
        self.assertEqual(len(facts['Use.kt'].possible_imports), 300)
        self.assertIn('AMBIGUOUS_IMPORT', facts['Use.kt'].gaps)
        self.assertIn('PARSE_GAP', facts['Use.kt'].gaps)

    def test_return_type_is_not_a_variable_and_static_star_links_owner(self):
        facts = index({'A.kt': b'package hill\nclass Thing',
                       'B.kt': b'package hill\nfun build(): Thing = obtain()',
                       'C.java': b'package core; class Maker { static int make(){return 0;} }',
                       'D.java': b'package app; import static core.Maker.*; class Client { int n=make(); }'})
        self.assertEqual(facts['B.kt'].possible_imports, {'A.kt': 2})
        self.assertEqual(facts['D.java'].possible_imports, {'C.java': 1})

    def test_bounded_parse_keeps_unknown(self):
        facts = index({'long.java': b'x.' * 140000, 'bad.kt': b'\xff', 'good.py': b'pass'})
        for path in ('long.java', 'bad.kt'):
            self.assertIn('PARSE_GAP', facts[path].gaps)
            self.assertIn('UNSUPPORTED_SOURCE', facts[path].gaps)
        self.assertEqual(facts['good.py'], Facts())
