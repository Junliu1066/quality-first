import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts/discover.py'


class DiscoverTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'candidate'
        self.old = Path(tmp.name) / 'old'
        self.root.mkdir()
        self.old.mkdir()

    def put(self, path, text, *, old=False):
        target = (self.old if old else self.root) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding='utf-8')

    def scan(self, *args, code=0):
        proc = subprocess.run([sys.executable, '-IB', SCRIPT, self.root, *args],
                              cwd=self.root, capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, code, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertIs(result['authorized'], False)
        self.assertIs(result['complete'], False)
        self.assertEqual(result['status'], 'CANDIDATES' if not code else 'UNVERIFIED')
        return result

    def test_shared_keys_reach_indirect_pages_not_tests_or_comments(self):
        self.put('card.kt', 'val json = JSONObject()\njson.put("meal", n)')
        self.put('plan.java', 'double n = data.optDouble(\n "meal", 0); data.put("goal", n);')
        self.put('ui/home.vue', '<script>const x = data["goal"];</script>')
        self.put('coach.py', 'open("executed", "w")\nrow.get("goal")')
        self.put('avatar.ts', '// data.get("goal")\n/* row.get("meal") */ data.get("avatar")')
        for path in ('tests/sample.py', 'lib/cache_test.go', 'src/androidTest/Fake.kt',
                     'node_modules/test.js', 'app.spec.ts', 'build/Home.java'):
            self.put(path, 'data.get("goal")')
        report = self.scan('card.kt')
        self.assertEqual(report['changed'], ['card.kt'])
        self.assertEqual(report['affected'], ['card.kt', 'coach.py', 'plan.java', 'ui/home.vue'])
        self.assertEqual(report['features']['avatar.ts'], ['field:avatar'])
        self.assertIn(dict(source='candidate', file='plan.java', line=2,
                           access='read', key='field:meal'), report['evidence'])
        self.assertIn(dict(source='candidate', file='card.kt', line=2,
                           access='write', key='field:meal'), report['evidence'])
        self.assertFalse((self.root / 'executed').exists())

    def test_baseline_keeps_removed_writer_and_deleted_reader(self):
        self.put('card.kt', 'obj.put("meal", n)', old=True)
        self.put('legacy.java', 'obj.get("meal");', old=True)
        self.put('card.kt', 'obj.put("snack", n)')
        self.put('today.py', 'data["snack"]')
        result = self.scan('card.kt', '--baseline', self.old)
        self.assertEqual(result['affected'], ['card.kt', 'legacy.java', 'today.py'])
        self.assertEqual(result['features']['card.kt'], ['field:meal', 'field:snack'])
        self.assertIn(dict(source='baseline', file='legacy.java', line=1,
                           access='read', key='field:meal'), result['evidence'])
        self.assertEqual(self.scan('legacy.java', '--baseline', self.old)['affected'],
                         ['card.kt', 'legacy.java', 'today.py'])

    def test_sql_routes_and_wire_fields_share_across_stacks(self):
        self.put('dao.kt', '@Query("SELECT * FROM Meals WHERE id=:id")')
        self.put('save.py', 'db.execute("INSERT INTO meals VALUES (?)", args)\nrow["kcal"] = n')
        self.put('model.go', 'type Meal struct { Total int `json:"kcal,omitempty"` }\n'
                             'http.HandleFunc("/v1/meal", show)')
        self.put('app.js', 'fetch("/v1/meal"); localStorage.setItem("total", n);')
        self.put('home.swift', 'let n = prefs.double(forKey: "total")')
        self.put('report.ts', 'const energy = payload.kcal;')
        result = self.scan('dao.kt')
        self.assertEqual(result['affected'], ['app.js', 'dao.kt', 'home.swift', 'model.go',
                                              'report.ts', 'save.py'])
        self.assertEqual(result['features']['save.py'], ['field:kcal', 'table:meals'])
        self.assertEqual(result['features']['app.js'], ['field:total', 'path:/v1/meal'])
        self.assertIn(dict(source='candidate', file='save.py', line=1,
                           access='write', key='table:meals'), result['evidence'])

    def test_unmapped_dynamic_and_outside_paths_are_not_coverage(self):
        self.put('x.kt', 'obj.get(key)')
        self.put('outside.kt', 'obj.get("private")', old=True)
        (self.root / 'link.kt').symlink_to(self.old / 'outside.kt')
        for changed in ('x.kt', 'missing.ts', 'link.kt', '../old/outside.kt', 'unknown.rb'):
            with self.subTest(changed=changed):
                result = self.scan(changed, code=2)
                self.assertTrue(result['unknown'])
                self.assertNotIn('private', json.dumps(result))

    def test_dynamic_suffix_does_not_fabricate_a_shared_literal(self):
        self.put('card.kt', 'obj.put("meal" + day, n)\nobj.put("goal", n)')
        self.put('other.kt', 'obj.get("meal")')
        result = self.scan('card.kt', code=2)
        self.assertEqual(result['affected'], ['card.kt'])
        self.assertEqual(result['unknown'], [dict(source='candidate', file='card.kt',
                                                 line=1, reason='unresolved_key')])

    def test_room_columns_swift_writes_and_sql_file(self):
        self.put('dao.kt', '@Entity(tableName = "meals")\n@ColumnInfo(name = "energy")')
        self.put('schema.sql', 'CREATE TABLE "meals"(energy REAL);')
        self.put('prefs.swift', 'prefs.set("notAKey", forKey: "energy")')
        result = self.scan('dao.kt')
        self.assertNotIn('notAKey', json.dumps(result))
        self.assertEqual(result['affected'], ['dao.kt', 'prefs.swift', 'schema.sql'])
        self.assertIn(dict(source='candidate', file='prefs.swift', line=1,
                           access='write', key='field:energy'), result['evidence'])

    def test_bad_baseline_or_unreadable_source_preserves_partial_evidence(self):
        self.put('card.kt', 'obj.put("meal", n)')
        for old in (self.root, self.old / 'absent'):
            result = self.scan('card.kt', '--baseline', old, code=2)
            self.assertEqual(result['features'], {'card.kt': ['field:meal']})
        (self.root / 'x.py').write_bytes(b'\xff')
        result = self.scan('card.kt', code=2)
        self.assertEqual(result['unknown'][0]['file'], 'x.py')
        self.assertEqual(result['affected'], ['card.kt'])
