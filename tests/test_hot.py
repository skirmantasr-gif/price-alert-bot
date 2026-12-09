"""🔥 Hot list (owner 2026-12-09): FDA date soon, trial results due, or added by hand → checked fastest, with sound."""
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

import bot
import extras
import hot
import news

TODAY = date(2026, 12, 9)


def state(fda=(), trials=(), decided=()):
    ev = {f"{t}:{d}": {"t": t, "date": d} for t, d in fda}
    return {"_fdacal": {"ev": ev, "decided": {k: {"title": "FDA approves Zentrox drug zentromab", } for k in decided}},
            "_readouts": {"ev": {f"r{i}": {"t": t, "drug": "zentromab (ZX-1)", "a": a, "b": b, **({"out": True} if out else {})}
                                 for i, (t, a, b, out) in enumerate(trials)}}}


class Reasons(unittest.TestCase):
    def setUp(self):
        hot._reset()

    def test_fda_date_within_a_week(self):
        st = state(fda=[("ZNTX", "2026-12-12"), ("AAA", "2026-12-30"), ("BBB", "2026-12-08")])
        r = hot.reasons(st, ["ZNTX", "AAA", "BBB"], TODAY)
        self.assertEqual(r, {"ZNTX": "FDA decision Dec 12", "BBB": "FDA decision Dec 08"})

    def test_decided_date_is_not_hot(self):
        st = state(fda=[("ZNTX", "2026-12-12")], decided=["ZNTX:2026-12-12"])
        with mock.patch("catalysts.decided_keys", lambda s: {"ZNTX:2026-12-12": {}}):
            self.assertEqual(hot.reasons(st, ["ZNTX"], TODAY), {})

    def test_trial_window_open_or_opening_soon(self):
        st = state(trials=[("ZNTX", "2026-10-01", "2026-12-31", False),   # open now
                           ("AAA", "2026-12-14", "2027-01-31", False),    # opens in 5 days
                           ("BBB", "2027-01-01", "2027-06-30", False),    # too far
                           ("CCC", "2026-12-01", "2026-12-31", True),     # already reported
                           ("DDD", "2026-07-01", "2026-09-30", False)])   # window over
        r = hot.reasons(st, ["ZNTX", "AAA", "BBB", "CCC", "DDD"], TODAY)
        self.assertEqual(sorted(r), ["AAA", "ZNTX"])
        self.assertEqual(r["ZNTX"], "zentromab results due by Dec 31")

    def test_manual_and_only_watchlist(self):
        with mock.patch.object(hot, "MANUAL", ["ZNTX", "OTHR"]):
            self.assertEqual(hot.reasons({}, ["ZNTX"], TODAY), {"ZNTX": "added by hand"})


class Announce(unittest.TestCase):
    def test_posts_only_on_change_and_is_quiet(self):
        st = {}
        self.assertIsNone(hot.announce(st, {}))                       # nothing hot at the start: silence
        msg = hot.announce(st, {"ZNTX": "FDA decision Dec 12"})
        self.assertIn("$ZNTX</b> — FDA decision Dec 12", msg)
        self.assertTrue(extras.is_quiet(msg))
        self.assertIsNone(hot.announce(st, {"ZNTX": "FDA decision Dec 12"}))
        self.assertIn("empty", hot.announce(st, {}))


class Effects(unittest.TestCase):
    def watcher(self, hot_set):
        w = news.NewsWatcher(["ZNTX"], lambda *a: True)
        w.hot = hot_set
        return w

    def test_press_release_of_hot_stock_is_loud(self):
        it = {"kind": "news", "ticker": "ZNTX", "title": "Zentrox to present at investor conference",
              "link": "https://x", "source": "GlobeNewswire", "date": datetime.now(timezone.utc)}
        self.assertTrue(extras.is_quiet(self.watcher({})._format(dict(it))))
        self.assertTrue(self.watcher({"ZNTX": "x"})._format(dict(it)).startswith("🚨"))
        blog = dict(it, source="Some Blog")
        self.assertTrue(extras.is_quiet(self.watcher({"ZNTX": "x"})._format(blog)))

    def test_every_filing_of_hot_stock_is_loud(self):
        f = {"kind": "sec", "ticker": "ZNTX", "form": "SC 13G", "items": [], "link": "https://x", "desc": "",
             "date": datetime.now(timezone.utc)}
        self.assertTrue(self.watcher({})._format(dict(f)).startswith("📄"))
        self.assertTrue(self.watcher({"ZNTX": "x"})._format(dict(f)).startswith("🚨"))

    def test_hot_stocks_get_tradingview_every_round(self):
        w = news.NewsWatcher([f"T{i:02d}" for i in range(14)], lambda *a: True)
        asked = []
        patches = [mock.patch.object(news, n, lambda *a: []) for n in
                   ("google_news", "seekingalpha_news", "yahoo_news", "google_calendar", "fda_news",
                    "prnewswire_news", "benzinga_news", "sec_filings")]
        patches += [mock.patch.object(news, "tradingview_news", lambda t: asked.append(t) or []),
                    mock.patch.object(news.time, "sleep"),
                    mock.patch.object(hot, "current", lambda s, t: {"T13": "FDA decision Dec 12"})]
        for p in patches:
            p.start()
        try:
            for _ in range(3):
                w.check({"_news": {}})
        finally:
            for p in patches:
                p.stop()
        self.assertEqual(asked.count("T13"), 3)

    def _price(self, hot_set):
        sent = []
        st = {"ZNTX": {"ref": 10.0, "ref_time": "2026-12-08T00:00:00+00:00"}}
        with mock.patch.object(bot, "fetch_price", lambda t: (10.25, 10.0, "after-hours")), \
                mock.patch.object(bot, "send_telegram", lambda m, *a, **k: sent.append(m) or True), \
                mock.patch.dict(bot.THRESHOLDS, {"ZNTX": 0.035}), \
                mock.patch.object(bot, "catalysts", None), mock.patch.object(bot, "context", None), \
                mock.patch.object(bot, "options", None), mock.patch.object(bot, "scoreboard", None), \
                mock.patch.object(bot.extras, "related", lambda t: []), \
                mock.patch.object(hot, "current", lambda s, t: hot_set):
            bot.check("ZNTX", st, {})
        return sent

    def test_hot_stock_uses_smaller_price_step(self):
        self.assertEqual(self._price({}), [])                             # +2.5% < 3.5% step
        self.assertTrue(any("UP" in m for m in self._price({"ZNTX": "FDA decision Dec 12"})))
