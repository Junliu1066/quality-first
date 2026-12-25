"""Public mechanism-level controls, separate from the held-out evaluation."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1]/'skills/quality-first/scripts'), *sys.path]):
    from practice_catalog import load_catalog
    from practice_match import suggest


class RetrievalContext(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = load_catalog()
        cls.profile = dict(languages=[], frameworks=[], platforms=[], stores=[], signals=[])

    def search(self, text):
        results, _ = suggest(self.cards, self.profile, task=text)
        self.assertLessEqual(len(results), 3)
        self.assertEqual(len(results), len({r['repo'] for r in results}))
        self.assertNotIn('opalatest', json.dumps(results).lower())
        return [r['topic'] for r in results]

    def test_scattered_action_and_inflected_or_irregular_verbs(self):
        for text, wanted in [
            ('A desktop window starts an OpalaTest background task and closes before the completion arrives. '
             'The notification is going to a different window.', 'closed-window-result-routing'),
            ('When a chat post was unsent, a delayed sync restored its text. Which message version is newer?',
             'chat-retraction-replay'),
            ('A Redis read began before invalidation. A slow reader repopulated the key with an older record.',
             'stale-cache-refill'),
            ('按时间分页查询，几十行有相同的时间戳，翻到下一页就有几条不见了。', 'stable-page-boundary')]:
            with self.subTest(text=text):
                self.assertIn(wanted, self.search(text))

    def test_specific_mechanism_beats_generic_advice_from_same_source(self):
        self.assertIn('independent-policy-thresholds', self.search(
            '两个业务规则当前数值相等，共用了一个常量。只想修改其中一个阈值，是否应该继续共用？'))
        self.assertIn('row-iteration-error', self.search(
            'In Go we got a partial list from sql.Rows when the driver disconnected; is Scan enough?'))

    def test_partial_phrases_do_not_invent_a_business_event(self):
        for text in ('请把年费账单中的数字改成等宽显示，百分比符号也要对齐，字体大小是原来的比例。',
                     '手机拍了一段视频，怎样从文件里读取旋转信息后重新计算横向和纵向画幅？',
                     'A cartographer needs a map of rock types. Which colours make the category codes easy to distinguish?',
                     'Write a one-line subtitle for the talk on duplicate webhook delivery and transaction rollback.',
                     'Draft release notes about the database retry queue.',
                     '请把对话标题“向量检索”改成“AI 搜索”'):
            with self.subTest(text=text):
                self.assertEqual([], self.search(text))
        self.assertIn('rotation-state-owner', self.search('Android 横屏旋转后页面重新加载，怎么保留草稿？'))
        self.assertIn('subscription-cutover', self.search('用户升级套餐，计费周期中间应该怎样按比例计算差价？'))

    def test_consumer_requests_and_language_tasks_are_not_engineering_queries(self):
        for text in ('请帮我写个退款申请书模板', '付款后多久能收到发票？', '哪家快递寄五公斤书运费多少钱？',
                     'How do I cancel my magazine subscription?', 'Convert this heading to uppercase: login retries',
                     'We need to order pizza for a large meeting. How many boxes are enough for our team?'):
            with self.subTest(text=text):
                self.assertFalse(self.search(text))
        self.assertIn('webhook-delivery', self.search('如何实现支付回调的验签和重复投递处理？'))
        self.assertTrue(self.search('How do I prevent a subscription renewal from racing with cancellation in the API?'))

    def test_reported_symptom_not_mistaken_for_requested_copy_edit(self):
        for text, expected in [('When I change the color on one item, all the undo snapshots are overwritten. Why?',
                                'detached-history-values'),
                               ('我们并发上传大文件，按完成时间拼接分片后顺序全乱了。如何核对？', 'upload-part-assembly'),
                               ('浏览器测试单跑正常，放在已登录用例之后竟然不需要登录，如何排查？', 'browser-context-cleanliness'),
                               ('用户订阅到期之前可以使用，为什么取消续订立刻就没有访问权限？', 'subscription-termination')]:
            with self.subTest(text=text):
                self.assertIn(expected, self.search(text))
        for text in ('给我写条委婉的短信，问问押金退到哪里了。', '数据库连接池这个词用英语怎么念？',
                     'Our poster says retry and rollback. Suggest an engaging title for the event.',
                     'Write a friendly reminder to confirm a reservation for our team.'):
            with self.subTest(text=text):
                self.assertFalse(self.search(text))

    def test_cross_language_technical_context_recovers_under_described_sources(self):
        for text, wanted in [
            ('How do we enforce an upload size cap on the HTTP body after decompression rather than just comparing the wire length?', 'decoded-body-limit'),
            ('Our local analytics must respect the visitor opting out. What identifiers should not be stored?', 'privacy-consent'),
            ('Kafka 的旧成员提交 offset 时分区已移交，如何检查消费者代次？', 'group-generation'),
            ('浏览器中异步校验用户名，旧请求返回的报错覆盖掉当前输入，怎么避免？', 'validator-race'),
            ('One device was stolen. How can the backend revoke all other sessions except this current login?', 'session-revocation-scope')]:
            with self.subTest(text=text):
                self.assertIn(wanted, self.search(text))
        for text in ('整理一张盘点库存的手工登记表供仓库打印。',
                     'How many bytes does one JPEG pixel occupy when decoded?',
                     'I have a visitor from out of town. What local analytics conference should I recommend?'):
            with self.subTest(text=text):
                self.assertFalse(self.search(text))

    def test_two_incidental_concepts_do_not_imply_an_engineering_failure(self):
        for text in ('Please calculate the total price for a pair of earrings and a scarf at the market.',
                     '一份晚餐聚会的收款表里，价格和总额分别应该填多少？',
                     'We need SQL to count page views by browser. Each row contains a visitor and a URL.'):
            with self.subTest(text=text):
                self.assertFalse(self.search(text))
        self.assertIn('privacy-consent', self.search('How should visitor tracking work without user consent?'))
        self.assertIn('lookup-latest-response', self.search(
            'A search bar shows stale suggestions after a slow response overwrites a later query.'))

    def test_software_names_and_reporting_dimensions_are_not_failures(self):
        for text in ('Could you help me find a Windows app to view photos on a second monitor?',
                     'How to get the IP address of my home router?',
                     'Write a query to get the total number of orders by account by calendar quarter.',
                     'Chrome 每次打开新标签显示搜索引擎，怎么换成空白页？'):
            with self.subTest(text=text):
                self.assertFalse(self.search(text))
        for text, topics in [
                ('收到流中的第一段就执行了工具，但后面的内容可能继续补参数，该等到什么时机？',
                 {'tool-stream-completion', 'stream-tool-arguments'}),
                ('同一用户在手机上没有退出，怎样在另一台设备撤销它的旧会话？', {'session-revocation-scope'}),
                ('We publish metrics in batches of 50 but sometimes see 100 samples in the outgoing request. '
                 'What should enforce that maximum?', {'telemetry-batch-size'}),
                ('Our Windows app restores its window off screen after disconnecting the external monitor.',
                 {'display-bounds-restore', 'monitor-workarea-recovery'})]:
            with self.subTest(text=text):
                self.assertTrue(topics.intersection(self.search(text)))

    def test_multi_step_effects_and_timing_without_named_apis(self):
        for text, topic in [
            ('A change to a parent row and a change to a child row are written in separate transactions. '
             'Can we see just the first after a failure?', 'atomic-multiwrite'),
            ('How should I make sure a background job that gets a permanent 400 is not retried forever?',
             'classify-outbound-retries'),
            ('Can two workers that see one seat available both finish the purchase? How should I test it?',
             'conditional-inventory-write'),
            ('Automation frequently fails because we wait 300 ms for the save toast. '
             'Can we reliably tell whether this save succeeded?', 'browser-event-wait'),
            ('A config change takes effect immediately and alters yesterday’s invoices. '
             'Where should we fix the billing policy effective date?', 'policy-effective-at-commitment'),
            ('如何让两个相关写入要么都回滚要么都提交，第二个写操作失败后不应该留下第一份记录？', 'atomic-multiwrite')]:
            with self.subTest(text=text):
                self.assertIn(topic, self.search(text))
        self.assertFalse(self.search('我在火车上，一个座位要让给老人，该找谁换座？'))
        self.assertFalse(self.search('Put the first and second rows of this seating chart on separate pages.'))

    def test_action_not_overridden_by_more_aliases_from_the_same_repo(self):
        self.assertIn('inference-stop-propagation', self.search(
            '为什么模型回答到一半用户就断开了连接，后台依然在生成并消耗额度？'))
        self.assertIn('model-partial-retry', self.search(
            '生成回答到一半失败，点击重试时新回答接在半截旧回答后面，怎么处理？'))
        self.assertIn('asgi-stream-error', self.search(
            'When an HTTP response starts before the model stream fails, can we still change the HTTP status?'))

    def test_writing_constraints_cannot_cancel_a_separate_engineering_request(self):
        for text in ('修复支付接口重复点击导致的重复扣款。不要只改文案。',
                     '实现支付接口幂等，防止重复点击导致重复扣款，最后用一句话说明原因。',
                     'Fix duplicate charges when a user double clicks pay. Summarize the fix in one sentence.'):
            with self.subTest(text=text):
                self.assertIn('payment-idempotency', self.search(text))
        for text in ('只改文案：支付重复扣款', '只改文案，不要修改支付接口，即使出现重复扣款。',
                     'Write a short announcement about how we fixed duplicate payments in the API.'):
            with self.subTest(text=text):
                self.assertFalse(self.search(text))

    def test_one_translated_action_is_not_two_independent_clues(self):
        for word in ('掉线', '断开'):
            with self.subTest(word=word):
                self.assertFalse(self.search('排查 Electron 蓝牙耳机' + word))
        for word in ('没了', '丢失'):
            with self.subTest(word=word):
                self.assertNotIn('telemetry-loss-boundary', self.search('Go 导出文档时字体' + word))
        self.assertIn('monitor-workarea-recovery', self.search('Electron 外接显示器断开后窗口跑到屏幕外'))
        self.assertIn('telemetry-loss-boundary', self.search('Go 链路追踪跨度丢失'))

    def test_competing_mechanisms_need_a_real_subject_and_event(self):
        for text, target, unrelated in [
            ('生成 CSV 时数据库连接断开，怎样防止导出文件被截断？', 'export', 'inference-stop-propagation'),
            ('核查支付服务中已过期的缓存为什么又被旧值回填。', 'stale-cache-refill', 'order-late-payment-transition')]:
            with self.subTest(text=text):
                topics = self.search(text)
                self.assertEqual(target, topics[0])
                self.assertNotIn(unrelated, topics)
        self.assertEqual('inference-stop-propagation', self.search('SSE 断开后模型还在生成')[0])
        self.assertEqual('order-late-payment-transition', self.search('订单已关闭，支付成功通知迟到如何处理？')[0])

    def test_explicit_editing_action_beats_its_underlying_data_structure(self):
        self.assertIn('detached-history-values', self.search(
            'Our undo stack is a shallow copy of an array. A nested edit changes earlier history '
            'even though we copied the list.'))
        self.assertIn('immutable-collections', self.search(
            'Does an ImmutableArray snapshot change when I mutate a shared object in the original array?'))
        self.assertIn('chat-retraction-replay', self.search(
            '群聊里往上翻看旧消息，明明已经撤回的内容却被旧页面重新插入。这是历史合并的问题吗？'))

    def test_printed_badges_and_authored_text_are_not_read_receipts(self):
        for text in ('Please write on the visitor badge that the meeting is in the room called Redis.',
                     'Write a visitor badge with my department, name, and meeting room.'):
            with self.subTest(text=text):
                self.assertFalse(self.search(text))
        self.assertIn('conversation-read-watermark', self.search(
            '聊天里的已读角标要跟着最新已读位置走，多个设备之间不要把进度倒退。'))

    def test_platform_and_action_correlate_without_a_literal_api_name(self):
        for text, topic in [
            ('Our Flutter back button opens a confirmation. If the route changes during the wait '
             'the new route is dismissed instead.', 'async-back-navigation'),
            ('Spring now wraps runtime errors in checked exceptions, and transaction changes survive '
             'even though we return an error.', 'rollback-rules'),
            ('Two git updates landed after our merge was reviewed. Can we reject if the branch head '
             'changed between approval and merge?', 'merge-commit'),
            ('How to calculate how long a recurring alert should wait for the rest of the group '
             'before the first notification?', 'alert-group-window')]:
            with self.subTest(text=text):
                self.assertIn(topic, self.search(text))
        self.assertFalse(self.search('How can I print a Git history diagram on a single page?'))

    def test_navigation_and_transfer_order_are_not_edit_history(self):
        for text, topic in [
            ('How can we keep an asynchronous route guard from taking over after the next navigation?',
             'navigation-race'),
            ('A slow access check in Vue Router finishes late and undoes the next navigation. '
             'It also adds a history entry.', 'navigation-race'),
            ('Our upload server needs to stitch transferred chunks in the declared part order, '
             'not the order in which workers finished them.', 'upload-part-assembly'),
            ('One window on desktop maximizes after launch. I want its original dimensions back on restore.',
             'window-normal-geometry')]:
            with self.subTest(text=text):
                self.assertIn(topic, self.search(text))

    def test_lease_renewal_does_not_authorize_a_former_writer(self):
        for text, topic in [
            ('After a lease expired and another worker took over, the previous leader wakes up. '
             'How can we prevent a stale write?', 'stale-lease-holder'),
            ('A leadership change happened during a lease renewal. Should we retry if renewal failed '
             'while the lease was being revoked?', 'lease-renewal'),
            ('My Go process has a lease that gets renewed every 15 seconds. What happens if a renewal '
             'arrives during a leader change?', 'lease-renewal'),
            ('How do we enforce a maximum batch size in an OpenTelemetry exporter when the send threshold '
             'is much smaller than a single input batch?', 'telemetry-batch-size')]:
            with self.subTest(text=text):
                self.assertIn(topic, self.search(text))

    def test_business_measures_and_accounting_actions_need_their_context(self):
        for text, topic in [
            ('批发商城按箱卖也按件卖，每箱十二件，满一百件才降价。怎么确保报价时整箱和散装都按同一基准数量判断？', 'pricelist-uom'),
            ('Customers get a different price when buying two cases of twelve instead of twenty four pieces. '
             'How can we apply wholesale rates in a single base unit?', 'pricelist-uom'),
            ('A bookkeeper wants to void an invoice after closing last month. How should the journal record '
             'the correction without changing the closed period?', 'ledger-reversal'),
            ('When we rescan archived letters, several contacts match. Keep the manually assigned sender '
             'and resolve ties consistently.', 'correspondent-match'),
            ('Two staff members issue returns against the same payment, and both receive confirmation later. '
             'Prevent paying back more money than the original charge.', 'refund-balance-reservation')]:
            with self.subTest(text=text):
                self.assertIn(topic, self.search(text))
        for text in ('请算一下八箱饮料每箱十二瓶一共有多少瓶。', '我买的书错印了，怎么申请退货退款？',
                     'Please write an email explaining the adjusted refund amount to a customer.'):
            with self.subTest(text=text):
                self.assertFalse(self.search(text))

    def test_specific_limit_and_window_modes_beat_incidental_technology(self):
        for text, topics in [
            ('Our desktop app records its window bounds on exit. After maximizing then closing, '
             'the restored dimensions are just the whole monitor. How can we preserve both?', {'window-normal-geometry'}),
            ('Our second display vanished after unplugging the dock. How should we adjust the window '
             'coordinates to keep it reachable?', {'monitor-workarea-recovery', 'display-bounds-restore'}),
            ('We want telemetry batches to flush after 100 records but never emit more than 200 per request, '
             'even when a bigger input arrives. Are these parameters independent?', {'telemetry-batch-size'}),
            ('When our telemetry exporter fails after a batch was accepted, how can we observe losses '
             'downstream?', {'telemetry-export-error', 'telemetry-loss-boundary'})]:
            with self.subTest(text=text):
                self.assertTrue(topics.intersection(self.search(text)))
