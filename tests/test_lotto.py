"""🎰 strategic-review watch (2026-12-18, after JUNS): tiny strategic-review stocks are watched, not posted;
one quiet ping on 5x volume or +30% in 2 days; traded only by the 🎰 practice portfolio."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
from zoneinfo import ZoneInfo

import buyout
import paper

NY = ZoneInfo("America/New_York")
NOW = datetime.now(timezone.utc)


def head(title):
    return {"title": title, "source": "GlobeNewswire", "link": "https://x/1", "date": NOW - timedelta(hours=2)}


def bars(closes, vols, end=datetime(2026, 12, 17, 15, 0, tzinfo=NY)):
    n = len(closes)
    return [(int((end - timedelta(days=n - 1 - i)).timestamp()), c, v) for i, (c, v) in enumerate(zip(closes, vols))]


class Job(unittest.TestCase):
    def run_job(self, cap, kind="strategic_review", seed=False):
        answer = {"items": [{"id": 0, "company": "Zentrox", "ticker": "ZNTX", "type": kind, "offer_price": 0}]}
        client = mock.Mock()
        client.messages.create.return_value = mock.Mock(stop_reason="end_turn",
                                                        content=[mock.Mock(type="text", text=json.dumps(answer))])
        client.beta.messages.create.return_value = client.messages.create.return_value
        row = {"t": "ZNTX", "score": 2, "hits": [], "name": "Zentrox, Inc.", "price": 1.0, "mcap": cap,
               "off_high": -0.4, "avg_vol": 1e4}
        with mock.patch.dict("sys.modules", {"anthropic": mock.Mock(Anthropic=lambda **k: client), "alpaca": None}), \
                mock.patch.object(buyout.impact, "ai_enabled", lambda: True), \
                mock.patch.object(buyout, "google", lambda q: [head("Zentrox explores strategic options")]), \
                mock.patch.object(buyout.time, "sleep"), \
                mock.patch.object(buyout, "yahoo_find", lambda c, h: ("ZNTX", "Zentrox, Inc.")), \
                mock.patch.object(buyout, "score", lambda t: row), \
                mock.patch.object(buyout.BuyoutWatch, "_old_news", staticmethod(lambda *a: "stock already moved")):
            return buyout.BuyoutWatch(lambda *a: True)._signals_job(set(), google_too=True, seed=seed)

    def test_tiny_review_goes_to_watch_even_if_it_moved(self):
        res = self.run_job(2e6)
        self.assertEqual(res["hits"], [])
        self.assertEqual([x["t"] for x in res["lotto"]], ["ZNTX"])

    def test_normal_size_not_on_watch(self):
        self.assertEqual(self.run_job(300e6)["lotto"], [])

    def test_tiny_offer_is_not_lotto(self):
        self.assertEqual(self.run_job(2e6, kind="unsolicited_offer")["lotto"], [])

    def test_seed_keeps_only_watch_and_marks_nothing_seen(self):
        res = self.run_job(2e6, seed=True)
        self.assertTrue(res["seed"])
        self.assertEqual(res["seen"], [])
        self.assertEqual([x["t"] for x in res["lotto"]], ["ZNTX"])

    def test_options_wording_searched(self):
        self.assertTrue(any('"strategic options"' in q for q in buyout.SIGNAL_QUERIES))


class Finish(unittest.TestCase):
    def test_add_quiet_note_and_seed_silent(self):
        sent = []
        w = buyout.BuyoutWatch(lambda text, silent=None: sent.append((text, silent)) or True)
        lot = [{"t": "ZNTX", "name": "Zentrox", "title": "Zentrox explores strategic options", "link": "l", "cap": 2e6,
                "date": "2026-10-06"}]
        bo = {}
        w._finish_signals(bo, {"seen": [], "hits": [], "n": 1, "lotto": lot, "seed": True}, first=False)
        self.assertIn("ZNTX", bo["lotto"])
        self.assertTrue(bo["lotto_seeded"])
        self.assertEqual(sent, [])
        bo2 = {}
        with mock.patch.dict("sys.modules", {"context": mock.Mock(lines=lambda *a, **k: [])}):
            w._finish_signals(bo2, {"seen": [], "hits": [], "n": 1, "lotto": lot, "seed": False}, first=False)
        self.assertEqual(len(sent), 1)
        self.assertIn("🎰 <b>$ZNTX</b> added", sent[0][0])
        self.assertTrue(sent[0][1])


class Trigger(unittest.TestCase):
    T = "2026-12-17"

    def test_two_day_rise(self):   # JUNS Dec 15-17: 0.72 -> 0.86 -> 1.00
        b = bars([0.8] * 18 + [0.72, 0.862, 1.001], [15000] * 18 + [56300, 77200, 90900])
        two, vx, _ = buyout.BuyoutWatch.lotto_trigger(b, self.T)
        self.assertAlmostEqual(two, 1.001 / 0.72 - 1, 3)

    def test_volume_spike_needs_dollars(self):
        b = bars([1.0] * 20 + [1.05], [1000] * 20 + [6000])           # 6x but only $6k
        self.assertIsNone(buyout.BuyoutWatch.lotto_trigger(b, self.T))
        b = bars([1.0] * 20 + [1.05], [10000] * 20 + [60000])         # 6x and $63k
        self.assertIsNotNone(buyout.BuyoutWatch.lotto_trigger(b, self.T))

    def test_quiet_day_and_stale_bar(self):
        b = bars([1.0] * 21, [10000] * 21)
        self.assertIsNone(buyout.BuyoutWatch.lotto_trigger(b, self.T))
        b = bars([0.72] * 19 + [0.862, 1.001], [10000] * 21)
        self.assertIsNone(buyout.BuyoutWatch.lotto_trigger(b, "2026-12-18"))   # no bar for today yet


class Check(unittest.TestCase):
    def test_ping_once_records_practice_call(self):
        sent = []
        w = buyout.BuyoutWatch(lambda text, silent=None: sent.append((text, silent)) or True)
        bo = {"lotto": {"ZNTX": {"since": "2026-12-01", "name": "Zentrox", "title": "Zentrox explores strategic options",
                                 "link": "l", "cap": 2e6}}}
        ny_now = datetime(2026, 12, 17, 15, 0, tzinfo=NY)
        b = bars([0.8] * 18 + [0.72, 0.862, 1.001], [15000] * 18 + [56300, 77200, 90900], end=ny_now)
        rec = mock.Mock()

        class FakeDT(datetime):
            @classmethod
            def now(cls, tz=None):
                return ny_now.astimezone(tz) if tz else ny_now.replace(tzinfo=None)
        with mock.patch.object(buyout, "datetime", FakeDT), \
                mock.patch.object(buyout, "daily_chart", lambda t: (b, {})), \
                mock.patch.object(buyout.time, "sleep"), \
                mock.patch.object(buyout.extras, "related", lambda t, hours=3: []), \
                mock.patch.dict("sys.modules", {"learn": mock.Mock(record=rec)}):
            self.assertTrue(w._lotto_check(bo, {}))
            self.assertFalse(w._lotto_check(bo, {}))                  # once per 3 days
        self.assertEqual(len(sent), 1)
        self.assertIn("STRATEGIC-REVIEW WATCH: +39% in 2 days", sent[0][0])
        self.assertIn("No news found", sent[0][0])
        self.assertTrue(sent[0][1])
        self.assertEqual(rec.call_args[0][1:5], ("lotto", "ZNTX", "up", "low"))


class Portfolio(unittest.TestCase):
    def test_lotto_only_in_its_own_portfolio(self):
        now = datetime(2026, 12, 17, 15, 0, tzinfo=NY).timestamp()
        st = paper.new_state(now)
        with mock.patch.object(paper, "t212_ok", lambda t: True):
            paper.on_signal(st, {"tk": "ZNTX", "src": "lotto", "d": "up", "c": "low", "p0": 1.0}, now=now)
        self.assertEqual([k for k, pf in st["pf"].items() if pf["pending"]], ["lotto"])
        self.assertEqual(paper.exits("lotto")["days"], 20)


if __name__ == "__main__":
    unittest.main()
