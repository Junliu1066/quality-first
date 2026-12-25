"""A proposed adaptation must never borrow the evidence level of its inspiration."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1] / 'skills/quality-first'
with patch.object(sys, 'path', [str(SKILL / 'scripts'), *sys.path]):
    import practice_catalog as catalog
    import practice_match as match
    from practice_analogy import expand, rank


def analogy():
    return dict(topic='window-load', ref='golang/go:export', stacks=['desktop'],
                object=['窗口', 'window', 'frame'], event=['写入', 'saving', 'save'],
                ask='窗口关闭会丢掉未保存的内容吗？', probe='先关闭窗口再读回尾部。',
                avoid='关闭窗口与进程退出不同。')


class Analogies(unittest.TestCase):
    def test_origins_are_explicit_and_never_self_graded(self):
        source = {card['id']:card for card in catalog.load_catalog()}
        valid, = expand([analogy()], 'clients', source)
        self.assertEqual(valid['inspiredBy'], 'golang/go:export')
        self.assertEqual(valid['level'], 'navigation')
        self.assertNotIn('test', valid)
        self.assertEqual(valid['source'], source['golang/go:export']['source'])
        self.assertIn('synthetic', valid['kind'])
        for change in [{'ref':'unknown/example:payments'}, {'level':'practice'}, {'object':[]},
                       {'event':['a', 'b', 'c']}, {'ref':'guide:../../../hidden#L9'},
                       {'ref':'guide:architecture#L99999'}, {'ref':'guide:architecture#L1'}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                expand([analogy() | change], 'clients', source)
        with self.assertRaises(ValueError):
            expand([analogy(), analogy()], 'clients', source)

    def test_scope_filters_a_near_identical_event(self):
        refs = {card['id']:card for card in catalog.load_catalog()}
        row, = expand([analogy()], 'clients', refs)
        profile = dict(languages=[], frameworks=[], platforms=['android','desktop'], stores=[], signals=[])

        def score(text):
            intent = match._intent(profile, text, '', set(), [], match.vocabulary())
            return rank(row, intent)

        self.assertIsNotNone(score('desktop window closed during save'))
        self.assertIsNone(score('Android window closed during save'))
        self.assertIsNone(score('Change window caption'))
        self.assertIsNone(score('save profile to server'))

    def test_adapted_source_must_retain_its_original_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp).resolve() / 'skill'
            shutil.copytree(SKILL, copy)
            guide = copy / 'references/engineering.md'
            guide.write_bytes(guide.read_bytes().replace(b'Python', b'Modified', 1))
            cmd = [sys.executable, '-IB', copy/'scripts/experience.py', '--task', '转屏后草稿丢失']
            response = json.loads(subprocess.run(cmd, capture_output=True, timeout=10).stdout)
            self.assertEqual(response['status'], 'UNVERIFIED')

    def test_task_beats_incidental_words_and_file_signals(self):
        cards = catalog.load_catalog()
        profile = dict(languages=['kotlin'], frameworks=[], platforms=['android'], stores=[], signals=['order'])
        for text, wanted in [('Rotate screen and duplicate requests', 'rotation-state-owner'),
                             ('job queue consumer lost acknowledgement', 'consumer-ack-window'),
                             ('用户退出后页面仍在接收消息，SwiftUI 视图消失了请求还在执行', 'view-task-replacement'),
                             ('Move billing rules out of controllers', 'shared-eligibility-decision'),
                             ('Two editors overwrite the same row', 'conditional-row-update'),
                             ('桌面程序在后台，点托盘图标没反应', 'tray-window-reentry')]:
            with self.subTest(text=text):
                rows, _ = match.suggest(cards, profile, task=text)
                self.assertIn(wanted, [r['topic'] for r in rows])
                self.assertEqual(len({r['repo'] for r in rows}), len(rows))
                self.assertNotIn('order-price-snapshot', [r['topic'] for r in rows])

    def test_identifier_spelling_and_verb_forms(self):
        from practice_terms import searchable
        text = searchable('SubscriptionIds duplicated; refreshing the cache, policies changed.')
        for word in ('subscription ids', 'duplicated', 'refresh', 'policy', 'change'):
            self.assertTrue(match.contains(text, word), word)
        self.assertFalse(match.contains(text, 'cat'))

    def test_descriptions_without_a_stack_or_exact_api(self):
        cards = catalog.load_catalog()
        blank = dict(languages=[], frameworks=[], platforms=[], stores=[], signals=[])
        for text, wanted in [('Reopen a window on a different display', 'monitor-workarea-recovery'),
                             ('job runs twice when the acknowledgement is lost', 'consumer-ack-window'),
                             ('which module owns this decision', 'decision-owner'),
                             ('how to avoid leaking subscriptions', 'observer-disposal'),
                             ('Vite build loads component icons only in dev', 'asset-discovery'),
                             ('Single instance application opened twice', 'single-instance-activation'),
                             ('SwiftUI 视图退出后请求还在更新', 'view-task-replacement'),
                             ('Android 进程死亡再打开', 'process-restored-draft')]:
            with self.subTest(text=text):
                rows, _ = match.suggest(cards, blank, task=text)
                self.assertIn(wanted, [r['topic'] for r in rows])
        rows, _ = match.suggest(cards, blank, task='shut down without dropping in-flight requests')
        self.assertNotIn('view-task-replacement', [r['topic'] for r in rows])

    def test_signal_can_resolve_a_specific_event_but_not_an_arbitrary_action(self):
        cards = catalog.load_catalog()
        profile = dict(languages=[], frameworks=[], platforms=[], stores=[], signals=['chat'])
        rows, _ = match.suggest(cards, profile, task='重新上线后漏消息')
        self.assertIn('chat-reconnect-gap', [r['topic'] for r in rows])
        self.assertEqual(match.suggest(cards, profile, task='转发会议纪要')[0], [])

    def test_corrupted_scenario_chapter_cannot_produce_candidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp).resolve() / 'installed'
            shutil.copytree(SKILL, copy)
            path = copy / 'references/practices/clients.json'
            path.write_text(json.dumps([analogy()]))
            cmd = [sys.executable,'-IB',copy/'scripts/experience.py','--task','desktop window closed during save']
            result = subprocess.run(cmd, cwd=tmp, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stdout)['status'], 'UNVERIFIED')

    def test_bilingual_readable_examples_instead_of_just_topic_links(self):
        for stack, text in [('desktop', 'Single instance application opened twice'),
                            ('python', 'Python resource leaks when a context manager raises'),
                            ('android', '转屏后发出两次请求'), ('ios', 'Dismiss a SwiftUI view before the loader finishes'),
                            ('go','Move billing rules out of controllers')]:
            with self.subTest(stack=stack):
                cmd = [sys.executable,'-IB',SKILL/'scripts/experience.py','--task',text,'--stack',stack]
                run = subprocess.run(cmd,capture_output=True,timeout=10)
                result = json.loads(run.stdout)
                examples = [x for x in result['references'] if x.get('kind') == 'synthetic-comparison']
                self.assertTrue(examples, [x['id'] for x in result['references']])
                for row in examples:
                    self.assertTrue(all(row[k] for k in ('probe','avoid','ask','source','inspiredBy','why')))
                    self.assertEqual(row['level'], 'navigation')

    def test_different_actions_stay_unmatched_in_technical_repositories(self):
        for text in ['换一下首页副标题颜色', 'Make the login text italic, no behavior changes',
                     '帮忙把支付按钮的文字翻译为日语', 'Rewrite this message as a birthday greeting',
                     'write a haiku about a window closing', '把订单导出这四个字换成英文',
                     '帮忙写会议纪要，内容涉及支付、消息重试', '写一封退款申请信']:
            with self.subTest(task=text):
                cmd = [sys.executable,'-IB',SKILL/'scripts/experience.py','--task',text,'--stack','react']
                run = subprocess.run(cmd,capture_output=True,timeout=10)
                self.assertEqual(json.loads(run.stdout)['status'], 'NO_REFERENCE')

    def test_implication_and_test_seam_from_everyday_verbs(self):
        cards = catalog.load_catalog()
        blank = dict(languages=[], frameworks=[], platforms=[], stores=[], signals=[])
        for stack, text, topics in [
                ('go', '让请求处理函数不再自己创建数据库连接，方便测试', {'consumer-owned-storage-port', 'construct-at-edge'}),
                ('electron', 'Prevent renderer from reading arbitrary local files', {'untrusted-content-bridge'}),
                ('swift', 'XCTest for code that schedules a delay without waiting', {'swift-async-boundary'}),
                ('python', 'Run tests in any order without touching production storage', {'per-test-workspace'}),
                ('python', 'How do I test an endpoint without starting a real server?', {'http-contract-integration', 'test-route-outbound'}),
                ('java', 'JUnit: mock the network, not the service under test', {'mock-decision-boundary', 'test-route-outbound'}),
                ('web', 'How can I split code that mixes I/O and calculations?', {'pure-domain-inputs', 'extract-calculation'}),
                ('android', '手机从竖屏改为横屏后内容清空', {'rotation-state-owner'}),
                ('', 'Prevent business code from importing an SDK we might replace', {'external-model-translation', 'construct-at-edge'}),
                ('sqlite', '升级加一列不能丢用户已经存好的笔记', {'legacy-row-upgrade', 'installed-room-upgrade'}),
                ('', '不要让工具在批准前写数据', {'model-action-authorization'})]:
            with self.subTest(text=text):
                rows, _ = match.suggest(cards, blank, task=text, stacks=[stack] if stack else [])
                self.assertTrue(topics.intersection(c['topic'] for c in rows), [c['topic'] for c in rows])

    def test_ranking_explains_only_public_keys(self):
        rows, _ = match.suggest(catalog.load_catalog(), dict(languages=['python'], frameworks=['django'],
                               platforms=[], stores=[], signals=[]), task='PrivateAlias999 写入数据库后缓存总是读到旧值')
        self.assertTrue(rows)
        self.assertNotIn('privatealias', json.dumps(rows).casefold())
        self.assertEqual(rows[0]['topic'], 'stale-cache-refill')
