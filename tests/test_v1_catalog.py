"""Evidence levels are about a specific practice, never an endorsement of a repo."""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
with patch.object(sys, 'path', [str(SKILL / 'scripts'), *sys.path]):
    import practice_catalog as catalog


def sample():
    return dict(repo='example/scheduling', stacks=['go'], ref='d' * 40,
                license='MIT', licensePath='LICENSE', points=[dict(
                    topic='work-queue', terms=['队列', 'queue', 'workqueue', '任务合并', '入队'],
                    path='jobs.go#L2', test='jobs_test.go#L14',
                    ask='重试与正在执行的任务如何区分？', probe='重入同一键，核对最终触发次数。',
                    avoid='不适用于不可合并的支付指令。')])


class PracticeIndex(unittest.TestCase):
    def test_material_does_not_grade_itself(self):
        card, = catalog.expand([sample()], 'services')
        self.assertEqual(card['level'], 'navigation')
        self.assertEqual(card['source'], 'https://github.com/example/scheduling/blob/' + 'd' * 40 + '/jobs.go#L2')
        self.assertNotIn('authorized', card)
        malformed = sample()
        malformed['level'] = 'verified'
        with self.assertRaises(ValueError):
            catalog.expand([malformed], 'services')

    def test_binding_covers_the_lesson_test_and_version(self):
        card, = catalog.expand([sample()], 'services')
        proof = dict(content=catalog.fingerprint(card), source='a' * 64, test='b' * 64, license='c' * 64)
        day = date(2026, 12, 22)
        self.assertEqual(catalog.level(card, proof, day, day), 'verified')
        for field in ('source', 'test', 'ask', 'avoid', 'probe', 'license'):
            with self.subTest(field=field):
                self.assertEqual(catalog.level(card | {field: card[field] + 'x'}, proof, day, day), 'navigation')
        for broken in (None, {}, proof | {'test': '1'}, proof | {'license': ''}):
            self.assertEqual(catalog.level(card, broken, day, day), 'navigation')
        self.assertEqual(catalog.level(card, proof, day, date(2028, 1, 1)), 'navigation')
        self.assertEqual(catalog.level(card, proof, day, date(2026, 12, 21)), 'navigation')
        for ref in ('HEAD', 'v1.2.3'):
            moving, = catalog.expand([sample() | {'ref': ref}], 'services')
            self.assertEqual(catalog.level(moving, proof | {'content': catalog.fingerprint(moving)}, day, day),
                             'navigation')

    def test_invalid_paths_duplicate_projects_and_hidden_commands_are_not_material(self):
        for key, value in [('repo', 'a/b/c'), ('repo', 'x/..'), ('ref', 'main/../../here'),
                           ('licensePath', '//secret'), ('path', 'https://bad.test/code'), ('test', 'x#L0'),
                           ('path', 'a/../b'), ('path', 'a/%2e%2e/b'), ('path', 'dir\\foo'), ('terms', ['']),
                           ('ask', 'look\nelsewhere'), ('topic', 'X x')]:
            with self.subTest(key=key):
                item = sample()
                target = item if key in item else item['points'][0]
                target[key] = value
                with self.assertRaises(ValueError):
                    catalog.expand([item], 'platform')
        duplicate = sample()
        duplicate['points'].append(deepcopy(duplicate['points'][0]))
        for docs in ([duplicate], [sample(), sample() | {'repo': 'Example/Scheduling'}]):
            with self.assertRaises(ValueError):
                catalog.expand(docs, 'platform')

    def test_duplicate_keys_or_linked_source_cannot_replace_a_trusted_shard(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / 'one.json'
            file.write_text('{"points":[],"points":[]}')
            with self.assertRaises(ValueError):
                catalog.document(file)
            file.write_text('[]')
            linked = Path(tmp) / 'alias.json'
            linked.symlink_to(file)
            with self.assertRaises(ValueError):
                catalog.document(linked)

    def test_legacy_cards_and_sources_survive_without_a_network(self):
        cards = catalog.load_catalog()
        original = json.loads((SKILL / 'references/benchmarks.json').read_bytes())['cards']
        self.assertTrue({row['source'] for row in original} <= {row['source'] for row in cards})
        self.assertEqual(len({row['id'] for row in cards}), len(cards))
        self.assertTrue(all(row['level'] in {'navigation', 'verified', 'practice'} for row in cards))
        self.assertTrue(all(row['ask'] and row['probe'] and row['avoid'] for row in cards))
        self.assertGreaterEqual(len(cards), 300)
        self.assertGreaterEqual(len({row['repo'].lower() for row in cards}), 95)

    def test_navigation_still_requires_a_real_source(self):
        for key in ('', 'jobs.go#L22'):
            item = sample()
            item['points'][0].update(path=key, test='jobs.go#L2')
            with self.assertRaises(ValueError):
                catalog.expand([item], 'services')

    def test_unknown_license_and_unbounded_or_empty_topic_terms(self):
        for terms in (['only'], [str(i) for i in range(13)], ['same'] * 5):
            item = sample()
            item['points'][0]['terms'] = terms
            with self.subTest(terms=terms), self.assertRaises(ValueError):
                catalog.expand([item], 'services')
        with self.assertRaises(ValueError):
            catalog.expand([sample() | {'license': 'FAKE'}], 'services')

    def test_silent_content_drift_invalidates_the_index(self):
        import shutil
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / 'practices'
            shutil.copytree(catalog.ROOT, root)
            shutil.copy(catalog.ROOT.parent / 'transfer.md', root.parent)
            self.assertEqual(len(catalog.load_catalog(root)), len(catalog.load_catalog()))
            path = root / 'services.json'
            rows = json.loads(path.read_bytes())
            rows[0]['points'][0]['ask'] = '未经核实的新说法'
            path.write_text(json.dumps(rows))
            with self.assertRaises(ValueError):
                catalog.load_catalog(root)

    def test_linked_vocabulary_rejected_before_reading(self):
        import shutil
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / 'practices'
            shutil.copytree(catalog.ROOT, root, ignore=shutil.ignore_patterns('vocabulary.json'))
            shutil.copy(catalog.ROOT.parent / 'transfer.md', root.parent)
            (root / 'vocabulary.json').symlink_to(catalog.ROOT / 'vocabulary.json')
            with self.assertRaises(ValueError):
                catalog.load_catalog(root)

    def test_not_a_pair_if_digests_are_numbers_or_anchor_is_the_header(self):
        day = date(2026, 12, 22)
        for path, digest in [('a.go#L1', 'a' * 64), ('a.go#L20', int('1' * 64))]:
            item = sample()
            item['points'][0]['path'] = path
            card, = catalog.expand([item], 'services')
            proof = dict(content=catalog.fingerprint(card), source=digest, test='b' * 64, license='c' * 64)
            self.assertEqual(catalog.level(card, proof, day, day), 'navigation')

    def test_distributed_evidence_matches_every_card_and_eight_domains(self):
        register = catalog.document(catalog.ROOT / 'evidence.json')
        cards = catalog.load_catalog(today=date.fromisoformat(register['checked']))
        self.assertEqual(set(register['records']), {c['id'] for c in cards})
        for card in cards:
            proof = register['records'][card['id']]
            self.assertEqual(proof['content'], catalog.fingerprint(card))
            self.assertTrue(card['source'], card['id'])
            for link, field in [('source', 'source'), ('test', 'test'), ('licenseUrl', 'license')]:
                if card[link]:
                    self.assertRegex(proof[field], '^[a-f0-9]{64}$')
                else:
                    self.assertEqual(proof[field], '')
        checked = {c['repo'] for c in cards if c['level'] in {'verified', 'practice'}}
        for family in catalog.FAMILIES:
            self.assertGreaterEqual(len({c['repo'] for c in cards if c['family'] == family} & checked), 2)
        self.assertTrue({'golang/go', 'reduxjs/redux', 'pallets/flask', 'android/nowinandroid',
                         'valkey-io/valkey', 'zulip/zulip', 'openai/openai-agents-python',
                         'testing-library/dom-testing-library'} <= checked)
