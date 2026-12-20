"""Snapshot-only checks. Pass an absolute trusted Go path to run this file natively."""
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / 'skills' / 'quality-first'
for folder in ('scripts', 'pr'):
    sys.path.insert(0, str(SKILL / folder))

import architecture  # noqa: E402
import golang  # noqa: E402
from symbols import extract  # noqa: E402


def scan(files, tool=None):
    facts = {name: extract(name, files) for name in files}
    golang.enrich(files, facts, tool)
    return facts


def check_method_impact(check, tool):
    before = {'type.go': b'package ui\ntype Tile struct{}',
              'method.go': b'package ui\nfunc (t Tile) Count() int { return 1 }',
              'screen.go': b'package ui\nfunc Screen(t Tile) int { return t.Count() }',
              'plain.go': b'package ui\nfunc Count() int { return 9 }',
              'other.go': b'package ui\nfunc Other() int { return Count() }',
              'sub/view.go': b'package ui\nfunc View(t Tile) int { return t.Count() }'}
    after = {**before, 'method.go': b'package ui\nfunc (t Tile) Count() int { return 0 }'}
    indexes = [scan(snapshot, tool) for snapshot in (before, after)]
    for index in indexes:
        check.assertEqual(index['method.go'].engine, 'go/parser' if tool else 'go-lexical')
        check.assertEqual(index['screen.go'].imports, {'type.go': 2, 'method.go': 2})
    result = architecture.analyze(before, after, {'method.go'}, {}, indexes=indexes)
    check.assertEqual(result['affected'], ['method.go', 'screen.go'])


class GoSnapshot(unittest.TestCase):
    def test_method_impact(self):
        check_method_impact(self, None)

    def test_json_tag(self):
        source = b'''package api
// type Fake struct { Bad int `json:"wrong,omitempty"` }
type Reply struct { Count int `json:"itemCount,omitempty"`; Hidden int `json:"-"`
    private int `json:"private,omitempty"` }
var text = "t.Skip(); s.Value++"
'''
        result = scan({'api.go': source})['api.go']
        self.assertEqual(result.gaps, {'UNSUPPORTED_SOURCE': 1})
        self.assertEqual(result.engine, 'go-lexical')
        self.assertEqual(result.links, {('field:itemCount', 'write', 3)})
        self.assertEqual(result.signals, {('GO_JSON_OMIT', 'Reply.Count:itemCount'): 3})
        self.assertFalse(result.writes)
        normal = scan({'api.go': source.replace(b',omitempty', b'')})['api.go']
        self.assertEqual(normal.links, result.links)
        self.assertFalse(normal.signals)
        wrapped = scan({'api.go': b'''package api
type Reply struct { ID *int `json:",omitempty"`; Items []pkg.Item `json:"items"` }
'''})['api.go']
        self.assertEqual(wrapped.links, {('field:ID', 'write', 2), ('field:items', 'write', 2)})
        self.assertEqual(wrapped.signals, {('GO_JSON_OMIT', 'Reply.ID:ID'): 2})

    def test_local_module(self):
        files = {'srv/go.mod': b'module local/demo\n',
                 'srv/api/view.go': b'package api\nimport ( d "local/demo/data"; "fmt" )\n'
                                    b'func Show(){ d.State.Count++; render() }',
                 'srv/api/render.go': b'package api\nfunc render(){}',
                 'srv/api/other.go': b'package other\nfunc render(){}',
                 'srv/data/store.go': b'package store\nvar State Model',
                 'srv/data/store_test.go': b'package store',
                 'data/store.go': b'package store'}
        result = scan(files)['srv/api/view.go']
        self.assertEqual(result.imports, {'srv/data/store.go': 2, 'srv/api/render.go': 3})
        self.assertEqual([key[1] for key in result.writes], ['Count'])
        self.assertIn(('d.State', 'Count'), result.writes)
        nested = {**files, 'srv/data/go.mod': b'module local/other'}
        self.assertNotIn('srv/data/store.go', scan(nested)['srv/api/view.go'].imports)
        del files['srv/data/store.go']
        self.assertEqual(scan(files)['srv/api/view.go'].gaps['UNRESOLVED_IMPORT'], 2)

    def test_skip_and_failed_tool(self):
        files = {'x_test.go': b'package x\nfunc TestRead(t *testing.T){ t.SkipNow() }',
                 'x.go': b'package x\nfunc Read(){ t.Skip() }'}
        facts = scan(files, Path('go'))
        self.assertIn('GO_TOOL_GAP', facts['x.go'].gaps)
        self.assertEqual(facts['x_test.go'].signals, {('TEST_SKIPPED', 'TestRead'): 2})
        self.assertFalse(facts['x.go'].signals)


def native_checks(tool):
    # A broken module, missing imports and panicking init must be inert data.
    files = {'go.mod': b'module local/demo\ngo 999.0\n',
             'go.work': b'invalid',
             'model/item.go': b'package data\ntype Item struct { Qty int `json:"qty,omitempty"` }',
             'model/save.go': b'package data\nfunc (i *Item) Save(){ i.Qty++ }',
             'api.go': b'package api\nimport m "local/demo/model"\nfunc init(){panic(0)}\n'
                       b'func Save(i *m.Item){ i.Qty = 1; cache[key] = i }',
             'api_test.go': b'package api\nfunc TestOne(t *testing.T){t.Skip()} ',
             'bad.go': b'package api\nfunc ('}
    facts = scan(files, tool)
    check = unittest.TestCase()
    item = facts['model/item.go']
    check.assertEqual(item.engine, 'go/parser')
    check.assertFalse(item.gaps)
    check.assertEqual(item.links, {('field:qty', 'write', 2)})
    check.assertEqual(item.signals, {('GO_JSON_OMIT', 'Item.Qty:qty'): 2})
    check.assertEqual(facts['model/save.go'].imports, {'model/item.go': 2})
    check.assertEqual(facts['api.go'].imports, {'model/item.go': 2, 'model/save.go': 2})
    check.assertIn(('i', 'Qty'), facts['api.go'].writes)
    check.assertEqual(facts['api.go'].gaps['DYNAMIC_ACCESS'], 4)
    check.assertEqual(facts['api_test.go'].signals, {('TEST_SKIPPED', 'TestOne'): 2})
    check.assertIn('PARSE_GAP', facts['bad.go'].gaps)
    check_method_impact(check, tool)


if __name__ == '__main__':
    native_checks(Path(sys.argv[1]))
