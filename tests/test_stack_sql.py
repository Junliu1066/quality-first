"""Synthetic SQL snapshots and an independent in-memory migration drill."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1] / 'skills' / 'quality-first'
for folder in ('scripts', 'pr', 'examples'):
    sys.path.insert(0, str(SKILL / folder))

import symbols  # noqa: E402


def inspect_sql(text, path='change.sql'):
    import database
    files = {path: text if isinstance(text, bytes) else text.encode()}
    facts = {path: symbols.extract(path, files)}
    engine = facts[path].engine
    with patch.object(sqlite3, 'connect', side_effect=AssertionError('not static')):
        database.enrich(files, facts)
    if not path.endswith('.sql') and facts[path].engine != engine:
        raise AssertionError('host engine replaced')
    return facts[path]


class Database(unittest.TestCase):
    def test_host_labels_regex_and_sql_calls_are_distinct(self):
        for path, text in [('ui.js', "const label = 'Delete from cart'; regex.exec(text);"),
                           ('ui.py', 'label = "Truncate text"\nprint("DROP TABLE people")'),
                           ('ui.go', 'label := `Delete from cart`'),
                           ('ui.ts', 'const flags = ["--x" + arg]; /foo/.exec(value);'),
                           ('ui.py', 'help_text = "Execute command"\nargs = ["--x" + arg]')]:
            with self.subTest(path=path, text=text):
                facts = inspect_sql(text, path)
                self.assertFalse(facts.links or facts.signals)
                self.assertFalse(any(code.startswith('SQL_') for code in facts.gaps))
        for path, text in [('repo.py', 'db.execute("DELETE FROM cart")'),
                           ('repo.go', 'db.ExecContext(ctx, `DELETE FROM cart`)'),
                           ('repo.go', 'db.ExecContext(context.Background(), `DELETE FROM cart`)'),
                           ('repo.ts', 'const sql: string = "DELETE FROM cart";'),
                           ('repo.go', 'query := `DELETE FROM cart`'),
                           ('repo.js', 'db.exec("DELETE FROM cart")'),
                           ('repo.sql', '/* --x */ DELETE FROM cart;'),
                           ('repo.py', 'query = "DELETE FROM cart"')]:
            with self.subTest(path=path):
                facts = inspect_sql(text, path)
                self.assertEqual(facts.links, {('table:cart', 'write', 1)})
                self.assertEqual([code for code, _ in facts.signals], ['SQL_FULL_WRITE'])

    def test_comments_and_nested_boolean_filters(self):
        facts = inspect_sql('''-- DELETE FROM ghost WHERE TRUE;
            UPDATE items SET n=1 WHERE ((1 = 1) OR active=0) RETURNING id;
            DELETE FROM cart WHERE enabled AND (TRUE OR item=1);
            DELETE FROM orders WHERE active OR (1=1 AND archived);
            DELETE FROM jobs WHERE note='true OR 1=1';
            DELETE FROM tickets WHERE (id = 1 OR TRUE) AND active;''')
        self.assertEqual(list(facts.signals.values()), [2])
        self.assertNotIn(('table:ghost', 'write', 1), facts.links)
        host = inspect_sql('db.execute("""-- ignore\nDELETE FROM cart WHERE (TRUE)""")', 'db.py')
        self.assertEqual(list(host.signals.values()), [2])

    def test_ordinary_words_and_command_options_are_not_database_calls(self):
        for text in ['action = "exec"', 'arguments = ["--limit=" + text]',
                     'operation = "prepare"', 'label = "execute"', 'command = "--go" + ref']:
            with self.subTest(text=text):
                facts = inspect_sql(text, 'tool.py')
                self.assertFalse(facts.gaps or facts.signals or facts.links)

    def test_obviously_unconditional_where_is_not_a_filter(self):
        for suffix in ('1 = 1', 'TRUE', '(true)', 'true OR id=10', 'item > 0 OR 1=1'):
            with self.subTest(suffix=suffix):
                facts = inspect_sql('DELETE FROM notes WHERE ' + suffix)
                self.assertIn('SQL_FULL_WRITE', {code for code, _ in facts.signals})
        for condition in ('1 = 0', 'active = TRUE', '1=1 AND id=1', 'id=1 AND (1=1 OR id=2)'):
            self.assertFalse(inspect_sql('DELETE FROM notes WHERE ' + condition).signals)

    def test_drop(self):
        facts = inspect_sql('''-- DROP TABLE fake;
            /* ALTER TABLE fake DROP item; */ DROP TABLE IF EXISTS public."Orders";
            SELECT 'it''s ; DROP TABLE ghost;', "where" FROM `People`;
            ALTER TABLE [people] DROP COLUMN nickname;
            ALTER TABLE people DROP COLUMN address;''')
        self.assertEqual(facts.links, {('table:orders', 'write', 2), ('table:people', 'read', 3),
                                       ('table:people', 'write', 4), ('table:people', 'write', 5)})
        self.assertEqual(sorted(facts.signals.values()), [2, 4, 5])
        self.assertEqual({code for code, _ in facts.signals}, {'SQL_DESTRUCTIVE'})
        self.assertFalse(facts.gaps)

    def test_constraint_change_is_distinct_from_nullable_addition(self):
        facts = inspect_sql('''ALTER TABLE items ADD COLUMN note TEXT;
            ALTER TABLE items ADD COLUMN count INTEGER NOT NULL;
            ALTER TABLE items ALTER COLUMN count SET NOT NULL;
            ALTER TABLE items ADD CONSTRAINT valid CHECK (count >= 0);
            ALTER TABLE items ALTER COLUMN count TYPE TEXT;
            CREATE UNIQUE INDEX by_count ON items(count);''')
        self.assertEqual(sorted(line for (code, _), line in facts.signals.items()
                                if code == 'SQL_CONSTRAINT'), [2, 3, 4, 6])
        self.assertIn(5, facts.signals.values())
        self.assertNotIn(1, facts.signals.values())
        self.assertEqual(facts.links, {('table:items', 'write', i) for i in range(1, 7)})
        old = inspect_sql('ALTER TABLE items ADD CONSTRAINT valid CHECK (count >= 0);')
        new = inspect_sql('ALTER TABLE items ADD CONSTRAINT valid CHECK (count >= 1);')
        self.assertNotEqual(old.signals.keys(), new.signals.keys())

    def test_outer_where_only(self):
        facts = inspect_sql('''UPDATE orders SET note='where;'; -- WHERE id=1
            DELETE FROM people /* where */;
            UPDATE items SET n=(SELECT n FROM stock WHERE id=1);
            UPDATE items SET n=0 WHERE id=?;
            DELETE FROM people WHERE id=1;
            INSERT INTO archive SELECT * FROM orders JOIN people ON people.id=orders.id;''')
        self.assertEqual(sorted(facts.signals.values()), [1, 2, 3])
        self.assertEqual({code for code, _ in facts.signals}, {'SQL_FULL_WRITE'})
        self.assertIn(('table:stock', 'read', 3), facts.links)
        self.assertNotIn(('table:people', 'read', 2), facts.links)
        self.assertIn(('table:archive', 'write', 6), facts.links)
        self.assertIn(('table:people', 'read', 6), facts.links)
        self.assertIn(('table:orders', 'read', 6), facts.links)

    def test_host_literals_and_comments(self):
        sources = {'db.py': '''# db.execute("DELETE FROM fake")
db.execute("""
 SELECT * FROM Items WHERE id=?""", [i])''',
                   'db.go': '// "DELETE FROM fake"\nrows, err := db.Query(`\nSELECT * FROM items`)',
                   'db.ts': '/* "DELETE FROM fake" */\nawait db.query(`\nSELECT * FROM items`)'}
        for path, text in sources.items():
            with self.subTest(path=path):
                facts = inspect_sql(text, path)
                self.assertEqual(facts.links, {('table:items', 'read', 3)})
                self.assertFalse(facts.signals)
                self.assertNotIn('SQL_DYNAMIC', facts.gaps)

    def test_literal_assignments_and_prose(self):
        for path, text in [('db.js', 'const sql = "SELECT id FROM tickets";'),
                           ('db.py', 'sql = "SELECT id FROM tickets"'),
                           ('db.go', 'const sql = `SELECT id FROM tickets`')]:
            self.assertEqual(inspect_sql(text, path).links, {('table:tickets', 'read', 1)})
        facts = inspect_sql('const msg = "Update your profile"; log("not SQL; DROP TABLE t");', 'db.js')
        self.assertFalse(facts.links or facts.signals)

    def test_dynamic_never_claims_resolved_table(self):
        for path, text in [('db.py', 'cur.execute(f"DELETE FROM {table}")'),
                           ('db.go', 'db.Exec("UPDATE " + table + " SET n=1")'),
                           ('db.js', 'db.query(`SELECT * FROM ${table}`)'),
                           ('db.py', 'sql = "DELETE FROM {}".format(table)'),
                           ('db.py', 'cur.execute(query)'), ('db.go', 'db.QueryContext(ctx, q)'),
                           ('db.js', 'db.query(sql)'), ('db.sql', 'EXECUTE stmt;')]:
            with self.subTest(path=path, text=text):
                facts = inspect_sql(text, path)
                self.assertEqual(facts.gaps['SQL_DYNAMIC'], 1)
                self.assertFalse(facts.links)

    def test_unreadable_or_incomplete_sql_is_not_verified(self):
        for text in (b'\xff', 'SELECT * FROM', 'UPDATE "abc', '/* unfinished', 'unsupported dialect'):
            with self.subTest(text=text):
                self.assertIn('SQL_PARSE_GAP', inspect_sql(text).gaps)

    def test_schema_controls_and_dynamic_placeholders(self):
        facts = inspect_sql('''ALTER TABLE items ADD COLUMN note TEXT DEFAULT 'not null';
            ALTER TABLE items RENAME TO goods;
            DROP INDEX IF EXISTS by_count;
            UPDATE items SET note = 'where' WHERE id=$1;''')
        self.assertEqual(sorted(facts.signals.values()), [2, 3])
        self.assertIn(('table:goods', 'write', 2), facts.links)
        self.assertNotIn('SQL_DYNAMIC', facts.gaps)
        self.assertIn('SQL_DYNAMIC', inspect_sql('db.Exec(fmt.Sprintf("DELETE FROM %s", tab))',
                                                 'db.go').gaps)
        self.assertIn('SQL_DYNAMIC', inspect_sql('SELECT * FROM ${table}').gaps)

    def test_where_in_quoted_names_is_not_a_filter(self):
        facts = inspect_sql('''UPDATE orders SET "where" = 1;
            SELECT $$; DELETE FROM fake;$$ FROM real;
            UPDATE records SET qty=1 WHERE id = ?;''')
        self.assertEqual(list(facts.signals.values()), [1])
        self.assertEqual(facts.links, {('table:orders', 'write', 1), ('table:real', 'read', 2),
                                       ('table:records', 'write', 3)})

    def test_cte_outer_filter_and_query_prose(self):
        facts = inspect_sql('''WITH ready AS (SELECT id FROM stock WHERE n=1)
            UPDATE items SET qty=1 WHERE id IN (SELECT id FROM ready);
            WITH ready AS (SELECT id FROM stock WHERE n=1)
            DELETE FROM items;''')
        self.assertEqual(list(facts.signals.values()), [4])
        self.assertIn(('table:items', 'write', 2), facts.links)
        self.assertIn(('table:stock', 'read', 1), facts.links)
        self.assertNotIn('SQL_PARSE_GAP', inspect_sql('msg = "With care"', 'db.py').gaps)

    def test_bound_parameters_and_dynamic_table_prefixes(self):
        facts = inspect_sql('db.execute("SELECT id FROM items WHERE id=%s", (n,))', 'db.py')
        self.assertNotIn('SQL_DYNAMIC', facts.gaps)
        self.assertIn(('table:items', 'read', 1), facts.links)
        for text in ('SELECT * FROM items_${region}', 'DELETE FROM {{name}}',
                     'SELECT * FROM tabs_{{suffix}}'):
            facts = inspect_sql(text)
            self.assertIn('SQL_DYNAMIC', facts.gaps)
            self.assertFalse(facts.links)


class Migration(unittest.TestCase):
    def test_fault_loses_zero_but_controls_survive(self):
        import migration
        with self.assertRaisesRegex(ValueError, '^ZERO_LOST$'):
            migration.exercise(fault=True)
        for _ in range(2):
            result = migration.exercise()
            self.assertEqual(result['afterFallback'], [(1, 0, 'integer'), (2, None, 'null'),
                                                       (3, 17, 'integer'), (4, 9, 'integer')])
            self.assertEqual(result['invalidWrite'], 'ROLLED_BACK')
            self.assertEqual(result['neighbor'], [(1, 42, 'integer')])
            self.assertFalse(result['authorized'])

    def test_no_external_input(self):
        command = [sys.executable, '-IB', str(SKILL / 'examples' / 'migration.py')]
        rejected = subprocess.run(command + ['outside.sql'], capture_output=True, check=False)
        self.assertEqual(rejected.returncode, 2)
        self.assertEqual(json.loads(rejected.stdout)['status'], 'NO_ARGUMENTS_EXPECTED')
        run = subprocess.run(command, capture_output=True, check=True)
        result = json.loads(run.stdout)
        self.assertEqual(result['fault'], 'ZERO_LOST')
        self.assertEqual(result['rounds'], 2)
        self.assertFalse(result['authorized'])
