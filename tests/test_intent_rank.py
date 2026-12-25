from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1]/'skills/quality-first/scripts'), *sys.path]):
    from practice_catalog import load_catalog
    from practice_match import suggest


class IntentRank(unittest.TestCase):
    def test_direction_time_and_isolation(self):
        cards = load_catalog()
        profile = dict(languages=[], frameworks=[], stores=[], platforms=[], signals=[])
        for text, topic in [('网关只有一家模型供应商超时，别的也跟着停了', 'host-ejection'),
                            ('回调重复投递了两遍，流水多了一笔', 'webhook-delivery'),
                            ('微信支付迟来的成功通知覆盖取消单', 'order-late-payment-transition'),
                            ('用户重复点击购买被扣两回', 'payment-idempotency'),
                            ('SSE 断开后模型还在生成', 'inference-stop-propagation'),
                            ('Order refund restores inventory even on partial price adjustment', 'order-refund')]:
            with self.subTest(text=text):
                rows, _ = suggest(cards, profile, task=text)
                self.assertEqual(rows[0]['topic'] if rows else None, topic)
        for text in ('只改提示语，账本不动', '请翻译支付回调通知', '写一段熔断器的宣传文案'):
            self.assertFalse(suggest(cards, profile, task=text)[0])
