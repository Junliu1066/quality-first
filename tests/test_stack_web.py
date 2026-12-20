"""Synthetic snapshots only. No project configuration or dependencies are loaded."""
from pathlib import Path
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / 'skills' / 'quality-first'
for folder in ('scripts', 'pr'):
    sys.path.insert(0, str(SKILL / folder))

import frontend  # noqa: E402
import stacks  # noqa: E402
import symbols  # noqa: E402


def inspect(files, tool=None, compiler=None):
    facts = {name: symbols.extract(name, files) for name in files}
    frontend.enrich(files, facts, tool, compiler)
    return facts


class Web(unittest.TestCase):
    def test_tool_selection_ignores_path(self):
        from unittest.mock import patch
        with patch('shutil.which', side_effect=AssertionError('must not use project PATH')):
            node = stacks._system('node', [SKILL.parents[1]])
            if node:
                self.assertFalse(node.is_relative_to(SKILL.parents[1]))
                with self.assertRaisesRegex(ValueError, 'UNTRUSTED_TOOL'):
                    stacks._system('node', [node.parent])
            else:
                self.assertEqual(stacks.index({'probe.js': b'const count=0'}, {'node': None})['probe.js'].engine,
                                 'web-static')

    def test_vue(self):
        page = b'''<!-- <script>broken.fake = 2</script> -->
<script setup lang="ts">
import Panel from './Panel.vue';
import type { Order } from './order.js';
const { retries: attempts, total = 0 } = order;
fetch('/api/order?limit=1');
</script>
<template><!-- {{ order.ignored || 5 }} -->
<Panel :value="order?.amount || 1">{{ order['label'] }}</Panel>
<input v-model="order.note" />
</template><style>.foo.bar { color: red }</style>'''
        facts = inspect({'ui/page.vue': page, 'ui/Panel.vue': b'<template/>',
                         'ui/order.ts': b'export interface Order { amount?: number }'})
        f = facts['ui/page.vue']
        self.assertEqual(f.engine, 'web-static')
        self.assertEqual(f.imports, {'ui/Panel.vue': 3, 'ui/order.ts': 4})
        self.assertIn(('order', 'retries'), f.reads)
        self.assertIn(('field:total', 'read', 5), f.links)
        self.assertIn(('path:/api/order', 'read', 6), f.links)
        self.assertIn(('field:amount', 'read', 9), f.links)
        self.assertIn(('field:label', 'read', 9), f.links)
        self.assertIn(('field:note', 'write', 10), f.links)
        self.assertIn(('field:amount', 'read', 1), facts['ui/order.ts'].links)
        self.assertEqual(f.signals, {('WEB_ZERO_FALLBACK', 'amount'): 9})
        self.assertIn('WEB_TEMPLATE_STATIC', f.gaps)
        self.assertNotIn('UNSUPPORTED_SOURCE', f.gaps)
        self.assertFalse({'ignored', 'fake', 'bar'} & {name for _, name in f.reads | set(f.writes)})

    def test_modules_and_dynamic(self):
        files = {'a.tsx': b'''export { List } from './List';
const lazy = import('./Other.vue');
const render = () => <div>{data[key]} {data?.[compute()]}</div>;
const { size: n } = cart; cart['size']++;
const x = n || 3;''', 'List.jsx': b'export const List = <div>{cart.size ?? 1}</div>',
                 'Other.vue': b'<template/>', 'untouched.py': b'x = 1'}
        facts = inspect(files)
        f = facts['a.tsx']
        self.assertEqual(f.imports, {'List.jsx': 1, 'Other.vue': 2})
        self.assertEqual(f.gaps['DYNAMIC_ACCESS'], 3)
        self.assertEqual(f.writes[('cart', 'size')], [('', 4)])
        self.assertIn(('cart', 'size'), f.reads)
        self.assertEqual(f.signals, {('WEB_ZERO_FALLBACK', 'n'): 5})
        self.assertEqual(facts['List.jsx'].signals, {})
        self.assertEqual(facts['untouched.py'], symbols.extract('untouched.py', files))

    def test_comments_and_strings_are_not_code(self):
        f = inspect({'x.js': b'''// fetch('/api/a'); foo.bar || 1
/* import './none'; x.count = 1; */
const s = 'item.quantity || 9';
const a = foo || bar; const b = count || 0; const c = count ?? 3;'''})['x.js']
        self.assertFalse(f.links or f.signals or f.gaps or f.imports or f.writes)

    def test_bracket_defaults_and_network_writes(self):
        f = inspect({'a.ts': b'''const count = data?.['count'] || 5;
fetch('/api/order', { method: 'POST' });
const item = data[key + suffix];
const hidden = 'x.count || 5';'''})['a.ts']
        self.assertEqual(f.signals, {('WEB_ZERO_FALLBACK', 'count'): 1})
        self.assertIn(('path:/api/order', 'write', 2), f.links)
        self.assertNotIn(('path:/api/order', 'read', 2), f.links)
        self.assertEqual(f.gaps['DYNAMIC_ACCESS'], 3)

    def test_script_setup_and_malformed_input(self):
        files = {'p.vue': b'<script setup lang="ts">import {show} from "./ui";</script>',
                 'ui.ts': b'export const show = () => null;', 'bad.vue': b'<script>missing',
                 'raw.ts': b'\x80'}
        facts = inspect(files)
        self.assertEqual(facts['p.vue'].imports, {'ui.ts': 1})
        self.assertIn('PARSE_GAP', facts['bad.vue'].gaps)
        self.assertIn('PARSE_GAP', facts['raw.ts'].gaps)

    def test_props_and_dynamic_template(self):
        files = {'list.jsx': b'function List({ count: size, name }) {return <i>{size}</i>}',
                 'item.vue': b'''<template>
<Panel :value="total" :[key]="selected">{{ amount || 2 }}</Panel>
</template>'''}
        facts = inspect(files)
        self.assertIn(('field:count', 'read', 1), facts['list.jsx'].links)
        self.assertIn(('field:name', 'read', 1), facts['list.jsx'].links)
        self.assertNotIn(('field:size', 'read', 1), facts['list.jsx'].links)
        self.assertIn(('field:total', 'read', 2), facts['item.vue'].links)
        self.assertIn(('field:amount', 'read', 2), facts['item.vue'].links)
        self.assertEqual(facts['item.vue'].gaps['DYNAMIC_ACCESS'], 2)

    def test_explicit_tools(self):
        files = {'ok.mjs': b"import './not-present'; throw Error('must not execute');",
                 'bad.js': b'const bad = ;', 'ok.ts': b'const n: number = 0;',
                 'view.jsx': b'const item = <div/>;', 'bad.vue': b'<script>const x = ;</script>'}
        missing = inspect(files, Path('/missing/node'))
        self.assertIn('WEB_NATIVE_UNAVAILABLE', missing['ok.ts'].gaps)
        self.assertEqual(missing['ok.ts'].engine, 'web-static')
        node = stacks._system('node', [SKILL.parents[1]])
        if node:
            facts = inspect(files, node)
            self.assertEqual(facts['ok.mjs'].engine, 'node-syntax')
            self.assertIn('UNRESOLVED_IMPORT', facts['ok.mjs'].gaps)
            self.assertIn('PARSE_GAP', facts['bad.js'].gaps)
            self.assertIn('PARSE_GAP', facts['bad.vue'].gaps)
            self.assertIn('WEB_COMPILER_REQUIRED', facts['view.jsx'].gaps)
            self.assertEqual(facts['view.jsx'].engine, 'web-static')
            self.assertIn(facts['ok.ts'].engine, ('web-static', 'node-syntax'))
            if facts['ok.ts'].engine == 'web-static':
                self.assertIn('WEB_COMPILER_REQUIRED', facts['ok.ts'].gaps)
