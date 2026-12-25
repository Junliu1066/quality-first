"""General retrieval behaviour on public material, independent of the replay set."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1] / 'skills/quality-first/scripts'), *sys.path]):
    from practice_catalog import load_catalog
    from practice_match import suggest
    from practice_terms import contains, searchable


class GeneralRankTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = load_catalog()
        cls.profile = dict(languages=[], frameworks=[], platforms=[], stores=[], signals=[], partial=False)

    def test_chinese_question_evidence_stays_public(self):
        refs, _ = suggest(self.cards, self.profile,
                          task='在 TetraVoc 里，小容器从堆缓冲缩回内联空间以后，剩余元素还能保持原来的顺序吗？')
        self.assertIn('inline-shrink', [r['topic'] for r in refs])
        self.assertNotIn('tetravoc', json.dumps(refs).lower())

    def test_split_inflected_terms_across_public_fields(self):
        refs, _ = suggest(self.cards, self.profile, task=(
            'The collector batches spans until a timer fires. Is the size triggering a send also '
            'the most records a processor can emit?'))
        self.assertIn('telemetry-batch-size', [r['topic'] for r in refs])

    def test_distant_single_noun_is_not_an_action(self):
        refs, _ = suggest(self.cards, self.profile, task=(
            'An isometric floor plan of a warehouse needs to show aisles and loading bays. '
            'How can I project the corners of each rectangle onto the grid?'))
        self.assertEqual([], refs)
        short, _ = suggest(self.cards, self.profile, task='warehouse')
        self.assertIn('stock-allocation', [r['topic'] for r in short])

    def test_generic_prose_does_not_supply_a_missing_subject(self):
        refs, _ = suggest(self.cards, self.profile,
                          task='为什么程序上次成功启动之后，今天打开又遇到问题了？请帮我看看什么地方引起的。')
        self.assertEqual([], refs)

    def test_ambiguous_word_pair_or_subject_list_is_not_a_failure(self):
        for text in ('Can you suggest a textbook on a storm in the Pacific that mentions how fishing '
                     'fleets survive bad weather and where sailors seek shelter?',
                     'The aircraft company is designing a new display around a control tower. It features '
                     'a fleet of replicas of the first planes, set in a circle with a gateway between them.'):
            with self.subTest(text=text):
                refs, _ = suggest(self.cards, self.profile, task=text)
                self.assertEqual([], refs)

    def test_separated_object_and_action_keep_the_original_reference(self):
        refs, _ = suggest(self.cards, self.profile, task=(
            'When our fleets were reconnecting to the gateway, the staggered delay was gone. '
            'Each replica triggered a new storm of retries together.'))
        result = next(r for r in refs if r['topic'] == 'retry-wave-control')
        self.assertTrue(result['why']['objects'] and result['why']['events'])
        self.assertEqual('synthetic-comparison', result['kind'])
        self.assertEqual(len(refs), len({r['repo'] for r in refs}))

    def test_inflections_do_not_turn_substrings_into_words(self):
        text = searchable('stopped batches writes merging retries')
        for term in ('stop', 'batch', 'write', 'merge', 'retry'):
            self.assertTrue(contains(text, term), term)
        for term in ('top', 'bat', 'writ', 'ging', 'try'):
            self.assertFalse(contains(text, term), term)
