"""2026-12-03 Telegram check: 📰 buyout-list headlines repeated with different wording (one restructuring story
posted 4x in a day, one stake story 2x). Now: one 📰 per stock per day, and within 24 h one shared name = same story."""
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import buyout


def head(title, hours_ago=0.2):
    return {"title": title, "desc": "", "link": "https://example.com/x", "source": "Wire",
            "date": datetime.now(timezone.utc) - timedelta(hours=hours_ago)}


class MajorRepeats(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.w = buyout.BuyoutWatch(lambda t, q: self.sent.append(t))
        self.seen = set()

    def new(self, key, src):
        if key in self.seen:
            return False
        self.seen.add(key)
        return True

    def post(self, bo, titles):
        with mock.patch.object(buyout.extras, "remember", lambda *a: None):
            self.w._post_heads(bo, "ZNTX", "Zentex Media", [head(x) for x in titles], self.new)

    def test_restructuring_reworded_once(self):
        bo = {}
        self.post(bo, ["Zentex Media Announces Strategic Restructuring to Cut Costs and Focus on Growth"])
        self.post(bo, ["Zentex Media restructuring plan targets $50M-$60M in savings"])
        self.post(bo, ["Zentex Media cuts workforce in restructuring"])
        self.assertEqual(len(self.sent), 1)

    def test_one_major_per_day_even_if_different(self):
        bo = {}
        self.post(bo, ["Zentex Media announces restructuring"])
        self.post(bo, ["Zentex Media Names Lara Quist Chief Executive Officer"])
        self.assertEqual(len(self.sent), 1)

    def test_takeover_news_not_limited(self):
        bo = {}
        self.post(bo, ["Zentex Media announces restructuring"])
        self.post(bo, ["Zentex Media receives $40 per share takeover offer from Brightwave"])
        self.assertEqual(len(self.sent), 2)
        self.assertIn("🎯", self.sent[1])

    def test_rows_have_time(self):
        bo = {}
        self.post(bo, ["Zentex Media announces restructuring"])
        row = bo["ev"]["ZNTX"][-1]
        self.assertEqual(len(row), 4)
        self.assertLess(abs(row[3] - time.time()), 60)


class RepeatRule(unittest.TestCase):
    def test_yesterday_shared_name_within_24h(self):
        now = time.time()
        prev = [["2026-12-02", ["stake", "tether"], False, int(now - 6 * 3600)]]
        self.assertTrue(buyout.repeat_major(prev, {"tether", "usdt"}, "2026-12-03", now))

    def test_old_or_unrelated_kept(self):
        now = time.time()
        prev = [["2026-12-01", ["stake", "tether"], False, int(now - 30 * 3600)],
                ["2026-12-02", ["2026", "december"], False, int(now - 3600)]]
        self.assertFalse(buyout.repeat_major(prev, {"tether"}, "2026-12-03", now))
        self.assertFalse(buyout.repeat_major(prev, {"2026", "december", "dividend"}, "2026-12-03", now))

    def test_old_rows_without_time(self):
        prev = [["2026-12-02", ["tether"], False]]
        self.assertFalse(buyout.repeat_major(prev, {"tether"}, "2026-12-03", time.time()))
        self.assertTrue(buyout.repeat_major(prev, {"other"}, "2026-12-02", time.time()))

    def test_takeover_row_does_not_use_daily_slot(self):
        prev = [["2026-12-03", ["brightwave"], True, int(time.time() - 3600)]]
        self.assertFalse(buyout.repeat_major(prev, {"dividend"}, "2026-12-03", time.time()))


if __name__ == "__main__":
    unittest.main()
