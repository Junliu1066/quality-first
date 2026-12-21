"""Observable cross-stack evidence; no API keys or candidate execution."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skills/quality-first'
sys.path[:0] = [str(SKILL / 'pr'), str(SKILL / 'scripts')]
from symbols import Facts  # noqa: E402


class StackReview(unittest.TestCase):
    def test_fact_isolation(self):
        previous, current = Facts(), Facts()
        current.links.add(('field:quantity', 'read', 5))
        current.signals['PY_SIGNATURE', 'sample|x'] = 2
        self.assertFalse(previous.links)
        self.assertFalse(previous.signals)
        self.assertEqual(previous.engine, 'none')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.before, self.after = self.root / 'old', self.root / 'new'
        self.before.mkdir()
        self.after.mkdir()

    def inspect(self, old, new, *args, expected=2):
        for root, files in ((self.before, old), (self.after, new)):
            for name, body in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(body, encoding='utf-8')
        p = subprocess.run([sys.executable, '-IB', SKILL / 'pr/review.py', self.after, '--before',
                            self.before, '--json', *args], cwd=self.root, text=True, capture_output=True, timeout=40)
        self.assertEqual(p.stderr, '')
        self.assertNotIn(str(self.root), p.stdout)
        self.assertEqual(p.returncode, expected, p.stdout[:600])
        result = json.loads(p.stdout)
        self.assertIs(result['authorized'], False)
        return result

    def test_learning(self):
        result = self.inspect({}, {'private-feature.dart': 'int value = 1; // confidential_fragment'})
        self.assertNotIn('private-feature', str(result))
        self.assertNotIn('confidential_fragment', str(result))
        self.assertIn('UNSUPPORTED_SOURCE', {f['code'] for f in result['findings']})
        task = result['reviewTasks'][0]
        self.assertEqual(task['stack'], 'dart')
        self.assertEqual(task['subject'], result['subject'])
        self.assertEqual(task['state'], 'pending')
        self.assertIn('upstream', task['requires'])
        self.assertFalse(result['runs'])

    def test_public_sources_must_match_both_pins(self):
        import advisor
        import hashlib
        sample = b'synthetic public source'
        digest = hashlib.sha256(sample).hexdigest()
        ref = ('example/example', 'a' * 40, ('src.py', 1, digest), ('test.py', 1, digest))
        self.assertEqual(advisor.verify_pair(ref, lambda repo, sha, name: sample), 'matched')
        self.assertEqual(advisor.verify_pair(ref, lambda repo, sha, name: sample if name == 'src.py' else b'x'),
                         'changed')
        self.assertEqual(advisor.verify_pair(ref, lambda *args: None), 'unavailable')

    def test_study_cannot_be_combined_with_execution(self):
        result = self.inspect({}, {'doc.md': 'regular'}, '--study', '--managed')
        self.assertEqual(result['findings'][0]['code'], 'INVALID_INPUT')

    def test_joint_path_has_distinct_snapshots_and_no_raw_identifiers(self):
        old = {'api.ts': 'export const item = {privateValue: 0};',
               'reader.py': 'def read(row): return row.get("privateValue")',
               'screen.py': 'import reader'}
        new = dict(old, **{'api.ts': 'export const item = {newValue: 2};'})
        result = self.inspect(old, new)
        self.assertEqual(result['affectedCount'], 3)
        self.assertNotIn('privateValue', json.dumps(result))
        self.assertNotIn('screen.py', json.dumps(result))
        links = result['impactLinks']
        self.assertTrue(any(link['snapshot'] == 'base' and link['kind'] == 'field' for link in links))
        self.assertFalse(any(link['snapshot'] == 'candidate' for link in links))
        self.assertTrue(any(link['kind'] == 'import' for link in links))

    def test_explicit_unpinned_third_party_compiler_is_never_loaded(self):
        library = self.root / 'typescript.js'
        library.write_text('throw Error("must not run")')
        result = self.inspect({}, {'app.ts': 'export const number = 0;'}, '--deep', '--typescript', str(library))
        self.assertEqual(result['findings'][0]['code'], 'UNTRUSTED_TOOL')

    def test_same_field_crosses_runtime_and_ui(self):
        old = {'model.go': 'package grid\ntype Tile struct { Count int `json:"itemCount"` }',
               'rows.py': 'def read(data): return data.get("itemCount")',
               'ui.ts': 'export function show(data: Tile) {return data.itemCount ?? 4;}',
               'panel.vue': '<script setup lang="ts">import {show} from "./ui";</script>',
               'unrelated.ts': 'const width = data.columns;'}
        new = dict(old, **{'model.go': old['model.go'].replace('itemCount', 'itemCount,omitempty')})
        result = self.inspect(old, new, '--locations')
        self.assertEqual(set(result['affected']), {'model.go', 'ui.ts', 'panel.vue', 'rows.py'})
        self.assertIn('GO_JSON_OMIT', {f['code'] for f in result['findings']})
        tasks = {t['stack']: t for t in result['reviewTasks']}
        self.assertIn('joint', tasks)
        self.assertIn('vue', tasks)
        self.assertIn('python', tasks)
        self.assertIn('go', tasks)
        self.assertTrue(tasks['go']['references'])
        self.assertNotIn('itemCount', json.dumps(result))

    def test_signature_change_but_not_function_body(self):
        old = {'a.py': 'def show(date): return date', 'b.py': 'from a import show'}
        same = self.inspect(old, dict(old, **{'a.py': 'def show(date): return str(date)'}))
        self.assertNotIn('PY_SIGNATURE', {f['code'] for f in same['findings']})
        new = self.inspect(old, dict(old, **{'a.py': 'def show(date, zone): return date'}))
        self.assertIn('PY_SIGNATURE', {f['code'] for f in new['findings']})
        self.assertEqual(new['affectedCount'], 2)

    def test_gap_in_old_version_does_not_vanish(self):
        result = self.inspect({'a.py': 'broken = ('}, {'a.py': 'value = 1'})
        self.assertIn('BASE_ANALYSIS_GAP', {f['code'] for f in result['findings']})

    def test_no_agenda_for_inert_docs(self):
        result = self.inspect({}, {'readme.md': 'help'}, expected=0)
        self.assertEqual(result['reviewTasks'], [])

    def test_tool_in_reviewed_root_is_rejected(self):
        result = self.inspect({}, {'compiler.js': 'throw Error("unsafe");'}, '--deep',
                              '--typescript', str(self.after / 'compiler.js'))
        self.assertEqual(result['findings'][0]['code'], 'UNTRUSTED_TOOL')

    def test_sql_joins_python_and_js_without_matching_substrings(self):
        old = {'schema.sql': 'CREATE TABLE tickets (id INTEGER, cents INTEGER);',
               'read.py': 'def summary(db): return db.execute("SELECT cents FROM tickets")',
               'app.py': 'import read', 'count.js': 'const sql = "SELECT id FROM tickets";',
               'other.py': 'query = "SELECT cents FROM old_tickets"'}
        new = dict(old, **{'schema.sql': old['schema.sql'] + '\nALTER TABLE tickets DROP COLUMN cents;'})
        result = self.inspect(old, new, '--locations')
        self.assertEqual(set(result['affected']) - set(result['changed']), {'app.py', 'read.py', 'count.js'})
        self.assertTrue(any(f['code'].startswith('SQL_') for f in result['findings']))
        self.assertIn('sql', {t['stack'] for t in result['reviewTasks']})

    def test_stack_demo(self):
        output = subprocess.run([sys.executable, '-IB', ROOT / 'stack_demo.py'], cwd=self.root,
                                capture_output=True, text=True, timeout=35)
        self.assertEqual(output.returncode, 0, output.stderr[:300])
        self.assertIn('GO_JSON_OMIT', output.stdout)
        self.assertIn('UNVERIFIED', output.stdout)

    def test_stylesheet_changes_reach_pages_and_not_unrelated_templates(self):
        old = {'style/theme.css': ':root{color:blue}', 'style/app.css': '@import "theme.css";',
               'index.html': '<link href="style/app.css?v=2" rel="stylesheet">',
               'admin.html': '<!-- <link href="style/app.css" rel="stylesheet"> -->',
               'other.css': 'body {content: "@import theme.css"}'}
        new = old | {'style/theme.css': ':root{color:red}'}
        result = self.inspect(old, new, '--locations')
        self.assertEqual(set(result['affected']), {'style/theme.css', 'style/app.css', 'index.html'})
        self.assertIn('html', {t['stack'] for t in result['reviewTasks']})

    def test_study_never_uploads_candidate_identifiers(self):
        from unittest.mock import patch
        import advisor
        tasks = advisor.agenda({'subject': '5' * 64, 'coverage': [{'stack': 'python'}], 'findings': []})
        info = dict(reviewTasks=tasks, findings=[], changed=['private.py'])
        with patch.object(advisor, '_read', return_value=None) as fetch:
            advisor.study(info)
        self.assertEqual(fetch.call_args.args, ('python/cpython', advisor.PAIRS['python-ast'][1], 'Lib/ast.py'))
        self.assertEqual(info['study'], [{'id': 'python-ast', 'status': 'unavailable'}])
        self.assertEqual(info['findings'], [dict(code='REFERENCE_UNVERIFIED', level='gap')])

    def test_embedded_sql_needs_database_validation(self):
        result = self.inspect({}, {'jobs.py': 'def clear(db): db.execute("DELETE FROM notices")'})
        tasks = {row['stack']: row for row in result['reviewTasks']}
        self.assertIn('sql', tasks)
        self.assertIn('rollback', tasks['sql']['requires'])
        self.assertIn('SQL_FULL_WRITE', tasks['sql']['triggers'])
        self.assertNotIn('notices', json.dumps(tasks))

    def test_help_for_other_languages_and_missing_deep_tools(self):
        import stacks
        files = {'grid.go': b'package grid', 'test.tsx': b'const row = <p/>;', 'schema.abcde': b'v1'}
        facts = stacks.index(files, {'go': None, 'node': None})
        self.assertIn('WEB_NATIVE_UNAVAILABLE', facts['test.tsx'].gaps)
        self.assertIn('GO_TOOL_GAP', facts['grid.go'].gaps)
        self.assertIn('UNSUPPORTED_SOURCE', facts['schema.abcde'].gaps)

    def test_removed_migration_and_consumer_remain_visible(self):
        old = {'v1.sql': 'ALTER TABLE ledger ADD COLUMN cents INTEGER;', 'read.py': 'sql = "SELECT cents FROM ledger"'}
        result = self.inspect(old, {'read.py': old['read.py']}, '--locations')
        self.assertIn('read.py', result['affected'])
        self.assertIn('SQL_CHANGE_REMOVED', {f['code'] for f in result['findings']})

    def test_independent_gap_does_not_cancel_confirmed_python_violation(self):
        self.policy = self.root / 'rules.json'
        self.policy.write_text(json.dumps({'schema': 1, 'modules': {'ui': ['view.py'], 'storage': ['db.py']},
                                           'forbid': [['ui', 'storage']]}))
        old = {'view.py': 'def look(cache, key): cache[key] = 1', 'db.py': 'def load(): pass'}
        new = dict(old, **{'view.py': 'import db\n' + old['view.py']})
        result = self.inspect(old, new, '--policy', str(self.policy), expected=1)
        self.assertIn('FORBIDDEN_DEPENDENCY', {f['code'] for f in result['findings']})

    def test_ambiguous_import_keeps_all_possible_consumers_without_block(self):
        old = {'pkg/api.py': 'value = 1', 'src/pkg/api.py': 'value = 2',
               'read.py': 'import pkg.api', 'page.py': 'import read'}
        config = self.root / 'rules.json'
        config.write_text(json.dumps({'schema': 1, 'modules': {'ui': ['read.py'], 'data': ['pkg/api.py']},
                                      'forbid': [['ui', 'data']]}))
        for name in ('pkg/api.py', 'src/pkg/api.py'):
            with self.subTest(name=name):
                result = self.inspect(old, old | {name: 'value = 3'}, '--locations', '--policy', str(config))
                self.assertIn('page.py', result['affected'])
                self.assertIn('AMBIGUOUS_IMPORT', {f['code'] for f in result['findings']})
                self.assertNotIn('FORBIDDEN_DEPENDENCY', {f['code'] for f in result['findings']})

    def test_unknown_or_mixed_tools_cannot_claim_complete_coverage(self):
        result = self.inspect({}, {'example.dart': 'void f() {}', 'index.ts': 'const n = 1;'})
        self.assertIn('upstream', next(t for t in result['reviewTasks'] if t['stack'] == 'dart')['requires'])
        self.assertEqual(result['complete'], False)

    def test_old_source_omission_on_a_changed_caller_is_reported(self):
        old = {'model.py': 'x=1', 'reader.py': 'import model'}
        result = self.inspect(old, {'reader.py': 'import model\n# new comment'})
        self.assertIn('UNRESOLVED_IMPORT', {f['code'] for f in result['findings']})
