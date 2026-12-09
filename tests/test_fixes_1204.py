"""2026-12-04: 🔭 morning list (short message, links), 📅 own events, 💲 buy-price lines, FDA review steps are not
decisions, 🧪 practice copies to 💼. Made-up tickers."""
import unittest
from datetime import date
from unittest import mock

import bot
import catalysts
import holdings
import morning


class Morning(unittest.TestCase):
    def res(self, picks, score=()):
        return {"picks": picks, "cands": {}, "score": list(score), "n_cands": 3, "n_ah": 1, "n_earn": 1, "ai": True}

    def test_short_message_with_link_and_star(self):
        p = [{"ticker": "ZNTX", "reason": "FDA decision due today", "chance": "high", "lean": "either",
              "link": "https://example.com/n"},
             {"ticker": "AAA", "reason": "Q3 beat", "chance": "medium", "lean": "up", "link": ""}]
        text = morning.message(self.res(p, [("ZNTX", "up", 0.08), ("BBB", "down", -0.01)]), {"ZNTX"}, [],
                               (15, 30, -24.4, "Dec 4"),
                               "💶 <b>Real-money rule</b> (...): ❌ not yet — most trades: 👍 18/30 closed, €95")
        self.assertIn("★ <b>$ZNTX</b> 🔥↕️ FDA decision due today", text)
        self.assertIn('<a href="https://example.com/n">news</a>', text)
        self.assertNotIn("$AAA</b> 📈 Q3 beat <a", text)
        self.assertIn("Yesterday from the open: 📈📉 calls 1 of 2 right (avg +3.5%) · since Dec 4: 15/30, avg -0.8%", text)
        self.assertIn("Real-money rule: not yet (18/30 trades)", text)
        self.assertLess(len(text.split("\n")), 9)

    def test_calendar_and_my_events(self):
        st = {"_fdacal": {"ev": {"ZNTX:2026-12-04": {"t": "ZNTX", "date": "2026-12-04"},
                                 "AAA:2026-12-20": {"t": "AAA", "date": "2026-12-20"}}},
              "_readouts": {"ev": {"r1": {"t": "BBB", "drug": "x", "phase": "3", "when": "Dec 2026", "a": "2026-12-01",
                                          "b": "2026-12-06", "pivotal": True, "lead": True}}, "told": {}}}
        fda, trials = morning.MorningWatch._calendar(st, date(2026, 12, 4))
        self.assertEqual(fda, {"ZNTX": "FDA decision due today"})
        self.assertEqual(trials["BBB"]["days_left"], 2)
        daily = morning.my_events(st, {"ZNTX", "AAA", "BBB"}, date(2026, 12, 4), False)
        self.assertEqual(len(daily), 2)            # ZNTX today + BBB window ending; AAA too far for a weekday
        monday = morning.my_events(st, {"AAA"}, date(2026, 12, 7), True)
        self.assertIn("FDA decision Sun Dec 20 (in 13 days) — weekend", monday[0])

    def test_refs_dedupe(self):
        c = {"heads": [(None, "Zentex wins FDA nod", "Wire", "https://a")], "news": [("Zentex wins FDA nod", "https://b")]}
        self.assertEqual(morning.refs(c), [("Zentex wins FDA nod", "https://a")])


class NotDecision(unittest.TestCase):
    def test_priority_review_is_not_a_decision(self):
        st = {"_fdacal": {"ev": {"ZNTX:2026-12-23": {"t": "ZNTX", "name": "Zentex Bio", "date": "2026-12-23"}}}}
        self.assertFalse(catalysts.mark_decided(st, "ZNTX", "U.S. FDA Grants Priority Review to Zentex drug",
                                                date(2026, 12, 1)))
        self.assertTrue(catalysts.mark_decided(st, "ZNTX", "FDA approves Zentex drug", date(2026, 12, 20)))
        old = {"_fdacal": {"decided": {"ZNTX:1": {"title": "FDA Grants Priority Review to Zentex"}}}}
        self.assertEqual(catalysts.decided_keys(old), {})


class BuyPrice(unittest.TestCase):
    def run_day(self, w, st, price, day):
        w.closes = lambda t: [("2026-12-01", price)]
        from datetime import datetime
        from zoneinfo import ZoneInfo
        w.now = lambda: datetime(2026, 12, day, 17, 0, tzinfo=ZoneInfo("America/New_York"))
        return w._cost({"positions": [{"t": "ZNTX", "qty": 10, "cost_usd": 100}]}, st, w.now())

    def test_bands(self):
        sent = []
        w = holdings.HoldingsWatch(lambda t, s: sent.append(t), trading_day=lambda d: True)
        st = {}
        self.run_day(w, st, 9.5, 1)        # first run: learn only
        self.run_day(w, st, 8.5, 2)        # -15%: past -10%
        self.run_day(w, st, 8.4, 3)        # same band: quiet
        self.run_day(w, st, 7.5, 4)        # -25%
        self.run_day(w, st, 10.2, 7)       # back above buy price
        self.assertEqual(len(sent), 3, sent)
        self.assertIn("-15% vs your buy price", sent[0])
        self.assertIn("back to your buy price", sent[2])


class PracticeCopy(unittest.TestCase):
    def test_practice_trades_not_copied_any_more(self):     # owner 2026-12-04: no duplicates in 💼
        calls = []
        with mock.patch.object(bot, "telegram_call", lambda m, p, chat=None: calls.append((chat, p["text"])) or True), \
                mock.patch.object(bot, "HOLD_CHAT", "-100999"), mock.patch.object(bot, "PAPER_CHAT_ID", "-100555"), \
                mock.patch.object(bot, "HELD", {"ZNTX"}), mock.patch.object(bot, "HOLD_ONLY", []):
            bot.send_telegram("🧪 <b>Practice trade</b>\n🟢 Bought <b>$ZNTX</b> €10 at 5\n<i>Now: …</i>", False, "-100555")
        self.assertEqual([c for c, _ in calls], ["-100555"])


if __name__ == "__main__":
    unittest.main()
