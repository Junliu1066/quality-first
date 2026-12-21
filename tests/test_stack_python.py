"""Synthetic Python snapshots. No application code is executed."""
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / 'skills' / 'quality-first'
for folder in ('scripts', 'pr'):
    sys.path.insert(0, str(SKILL / folder))

import python_facts  # noqa: E402
from symbols import extract  # noqa: E402


def snapshot(files):
    facts = {path: extract(path, files) for path in files}
    python_facts.enrich(files, facts)
    return facts


class PythonFacts(unittest.TestCase):
    def test_src(self):
        files = {'src/shop/__init__.py': b'', 'src/shop/sub/__init__.py': b'',
                 'src/shop/sub/page.py': b'from .. import model',
                 'src/shop/model.py': b'raise RuntimeError()', 'src/news/model.py': b'',
                 'run.py': b'import os\nfrom shop.sub import page'}
        facts = snapshot(files)
        self.assertEqual(facts['run.py'].imports, {'src/shop/__init__.py': 2,
                                                 'src/shop/sub/__init__.py': 2,
                                                 'src/shop/sub/page.py': 2})
        page = facts['src/shop/sub/page.py']
        self.assertEqual(page.imports, {'src/shop/__init__.py': 1, 'src/shop/model.py': 1})
        self.assertEqual(page.gaps, {})
        self.assertEqual(page.engine, 'python-ast')

    def test_ambiguity_does_not_choose_a_forbidden_edge(self):
        files = {'src/pkg/api.py': b'', 'pkg/api.py': b'', 'src/pkg/user.py': b'from . import api',
                 'a.py': b'import pkg.api', 'b.py': b'import api'}
        facts = snapshot(files)
        self.assertEqual(facts['a.py'].imports, {})
        self.assertEqual(facts['a.py'].gaps, {'AMBIGUOUS_IMPORT': 1})
        self.assertEqual(facts['b.py'].imports, {})
        self.assertEqual(facts['src/pkg/user.py'].imports, {'src/pkg/api.py': 1})

    def test_literal_and_unknown_imports(self):
        facts = snapshot({'src/pkg/service.py': b'', 'src/pkg/other.py': b'',
                          'app.py': b'from importlib import import_module as load\n'
                                    b'load("pkg.service")\n__import__("pkg.other")',
                          'dyn.py': b'import importlib\nimportlib.import_module(name)',
                          'src/pkg/page.py': b'from .missing import read', 'bad.py': b'if'})
        self.assertEqual(facts['app.py'].imports, {'src/pkg/service.py': 2, 'src/pkg/other.py': 3})
        self.assertEqual(facts['app.py'].gaps, {})
        self.assertEqual(facts['dyn.py'].gaps, {'DYNAMIC_ACCESS': 2})
        self.assertEqual(facts['src/pkg/page.py'].gaps, {'UNRESOLVED_IMPORT': 1})
        self.assertEqual(facts['bad.py'].gaps, {'PARSE_GAP': 1})
        self.assertNotEqual(facts['bad.py'].engine, 'python-ast')

    def test_public_contract_not_body_or_new_endpoint(self):
        def contracts(text):
            signals = snapshot({'api.py': text})['api.py'].signals
            return {key.partition('|')[0]: key.partition('|')[2]
                    for code, key in signals if code == 'PY_SIGNATURE'}

        api = b'class Cart:\n    async def add(self, x, /, *, count: int = 1) -> int:\n'
        before = contracts(api + b'        return count')
        self.assertEqual(set(before), {'Cart.add'})
        after = contracts(b'\n' + api + b'        def inside(): pass\n        return 2\n'
                          b'def _private(): pass\ndef extra(): pass')
        self.assertEqual(set(after), {'Cart.add', 'extra'})
        self.assertEqual(after['Cart.add'], before['Cart.add'])
        for change in (api.replace(b'async ', b''), api.replace(b'= 1', b'= 2'),
                       api.replace(b'count', b'amount'), api.replace(b'-> int', b'-> str')):
            self.assertNotEqual(contracts(change + b'        pass'), before)

    def test_mutable_and_swallowed_not_narrow_or_reraised(self):
        source = b'''def bad(items=[], *, index=dict()):
    try: save()
    except Exception: return {}
    try: sync()
    except: pass
def safe(items=None, *, index=()):
    try: save()
    except OSError: pass
    except Exception: raise
'''
        signals = snapshot({'api.py': source})['api.py'].signals
        self.assertEqual(sorted((code, line) for (code, _), line in signals.items()
                                if code != 'PY_SIGNATURE'),
                         [('PY_MUTABLE_DEFAULT', 1), ('PY_MUTABLE_DEFAULT', 1),
                          ('PY_SWALLOWED_EXCEPTION', 3), ('PY_SWALLOWED_EXCEPTION', 5)])
        shifted = snapshot({'api.py': b'\n' + source})['api.py'].signals
        self.assertEqual(signals.keys(), shifted.keys())

    def test_key_links_not_guessed_writers(self):
        files = {'page.py': b'data.get("itemCount")\nprint(data["price"])',
                 'edit.py': b'cache.update({"itemCount": 2}, price=1)\ncache.pop("old")\n'
                            b'cache.setdefault("pending", [])\ncache["size"] += 1',
                 'other.py': b'stack.pop(0)\ncache[key] = 1\n# cache.update(price=1)',
                 'obj.py': b'def edit(obj):\n    setattr(obj, "price", 1)\n    delattr(obj, "old")',
                 'dyn.py': b'setattr(obj, name, 1)\ncache.update(**unknown)'}
        facts = snapshot(files)
        self.assertEqual(facts['page.py'].links, {('field:itemCount', 'read', 1), ('field:price', 'read', 2)})
        self.assertEqual(facts['edit.py'].links, {('field:itemCount', 'write', 1), ('field:price', 'write', 1),
                                                  ('field:old', 'write', 2), ('field:pending', 'write', 3),
                                                  ('field:size', 'write', 4), ('field:size', 'read', 4)})
        self.assertEqual(set(facts['edit.py'].writes), {('cache', 'size')})
        self.assertEqual(facts['other.py'].links, set())
        self.assertEqual(facts['other.py'].gaps, {'DYNAMIC_ACCESS': 2})
        self.assertEqual(facts['obj.py'].writes, {('obj', 'price'): [('.edit', 2)], ('obj', 'old'): [('.edit', 3)]})
        self.assertEqual(facts['obj.py'].gaps, {})
        self.assertEqual(facts['dyn.py'].gaps, {'DYNAMIC_ACCESS': 1})

    def test_unrelated_loader_and_dynamic_update(self):
        facts = snapshot({'app.py': b'plugin.import_module("local")', 'local.py': b'',
                          'dynamic.py': b'cache.update(**values)'})
        self.assertEqual(facts['app.py'].imports, {})
        self.assertEqual(facts['app.py'].gaps, {'DYNAMIC_ACCESS': 1})
        self.assertEqual(facts['dynamic.py'].gaps, {'DYNAMIC_ACCESS': 1})

    def test_local_missing_and_relative_loader(self):
        facts = snapshot({'src/cart/__init__.py': b'', 'src/cart/model.py': b'',
                          'entry.py': b'import cart.absent\nimport pathlib',
                          'src/cart/page.py': b'import importlib as lib\nlib.import_module(".model", __package__)',
                          'src/cart/bad.py': b'from .. import model',
                          'dynamic.py': b'cache.pop(key)'})
        self.assertEqual(facts['entry.py'].gaps, {'UNRESOLVED_IMPORT': 1})
        self.assertEqual(facts['src/cart/page.py'].imports, {'src/cart/model.py': 2})
        self.assertEqual(facts['src/cart/page.py'].gaps, {})
        self.assertEqual(facts['src/cart/bad.py'].gaps, {'UNRESOLVED_IMPORT': 1})
        self.assertEqual(facts['dynamic.py'].gaps, {'DYNAMIC_ACCESS': 1})

    def test_no_claim_for_unrelated_update_or_reported_errors(self):
        facts = snapshot({'tools.py': b'''def convert(digest, chunk):
    digest.update(chunk)
    try: return read()
    except Exception as exc: return {"error": str(exc)}
'''})['tools.py']
        self.assertEqual(facts.gaps, {})
        self.assertEqual([code for code, _ in facts.signals], ['PY_SIGNATURE'])
