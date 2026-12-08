"""Calls made outside market hours are scored from the next open, not the previous close (2026-12-08)."""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

import learn

NY = ZoneInfo("America/New_York")


def ts(y, m, d, h=9, mi=30):
    return int(datetime(y, m, d, h, mi, tzinfo=NY).timestamp())


# Mon Nov 30 .. Fri Dec 4 2026: (open, close)
BARS = [((2026, 11, 30), 10.0, 10.0), ((2026, 12, 1), 11.0, 10.5), ((2026, 12, 2), 10.6, 10.8),
        ((2026, 12, 3), 10.9, 11.2), ((2026, 12, 4), 11.0, 11.5)]


def chart(_url):
    return {"chart": {"result": [{
        "meta": {"exchangeTimezoneName": "America/New_York",
                 "currentTradingPeriod": {"regular": {"start": ts(2026, 12, 4), "end": ts(2026, 12, 4, 16, 0)}}},
        "timestamp": [ts(*d) for d, _, _ in BARS],
        "indicators": {"quote": [{"open": [o for _, o, _ in BARS], "close": [c for _, _, c in BARS]}]}}]}}


def call(t, p0=10.0, src="insider", **kw):
    return dict({"t": t, "tk": "ZNTX", "src": src, "by": "rules", "d": "up", "c": "high", "p0": p0, "x": ""}, **kw)


class OpenScoring(unittest.TestCase):
    def run_eval(self, *ps):
        st = {"_learn": {"p": list(ps)}}
        n = learn._evaluate(st, chart)
        return st["_learn"]["p"], n

    def test_after_hours_call_scored_from_next_open(self):
        (p,), n = self.run_eval(call(ts(2026, 11, 30, 17, 30)))      # Mon after the close, p0 = Mon close 10.0
        self.assertEqual(n, 1)
        self.assertEqual(p["e"], 11.0)                                # Tue open (the gap up is not counted)
        self.assertAlmostEqual(p["r"], (10.5 / 11.0 - 1) * 100, places=2)
        self.assertAlmostEqual(p["r3"], (11.2 / 11.0 - 1) * 100, places=2)
        self.assertEqual(p["m"], learn.METHOD)

    def test_premarket_call_uses_that_days_open(self):
        (p,), _ = self.run_eval(call(ts(2026, 12, 1, 8, 0)))
        self.assertEqual(p["e"], 11.0)
        self.assertAlmostEqual(p["r"], (10.5 / 11.0 - 1) * 100, places=2)

    def test_weekend_call_uses_monday_open(self):
        (p,), _ = self.run_eval(call(ts(2026, 11, 29, 12, 0)))           # Sunday
        self.assertEqual(p["e"], 10.0)

    def test_call_during_session_keeps_alert_price(self):
        (p,), _ = self.run_eval(call(ts(2026, 12, 1, 11, 0), p0=10.8))
        self.assertNotIn("e", p)
        self.assertAlmostEqual(p["r"], (10.5 / 10.8 - 1) * 100, places=2)

    def test_old_score_is_redone_once(self):
        old = call(ts(2026, 11, 30, 17, 30), r=5.0, r3=12.0)            # scored from the close the old way
        (p,), n = self.run_eval(old)
        self.assertEqual(n, 0)                                        # not counted as a new result
        self.assertAlmostEqual(p["r"], (10.5 / 11.0 - 1) * 100, places=2)
        self.assertEqual(p["m"], learn.METHOD)
        before = dict(p)
        self.run_eval(p)
        self.assertEqual(p, before)                                   # nothing changes the second time

    def test_older_than_price_window_keeps_old_score(self):
        old = call(ts(2026, 10, 1, 17, 30), r=5.0, r3=12.0)
        (p,), _ = self.run_eval(old)
        self.assertEqual((p["r"], p["r3"], p["m"]), (5.0, 12.0, learn.METHOD))

    def test_outlook_unchanged(self):
        (p,), _ = self.run_eval(call(ts(2026, 12, 1, 11, 0), p0=10.8, src="outlook"))
        self.assertAlmostEqual(p["r"], (10.8 / 10.8 - 1) * 100, places=2)   # next day's close vs p0
        self.assertNotIn("m", p)

    def test_rescore_is_capped_per_review(self):
        calls = [dict(call(ts(2026, 11, 30, 17, 30), r=5.0), tk=f"Z{i:03d}") for i in range(learn.RESCORE_TICKERS + 5)]
        ps, _ = self.run_eval(*calls)
        self.assertEqual(sum(1 for p in ps if p.get("m") == learn.METHOD), learn.RESCORE_TICKERS)

    def test_closes_shape_unchanged(self):
        rows, tz, close_hm = learn._closes(chart, "ZNTX")
        self.assertEqual(rows[0], ("2026-11-30", 10.0))
        self.assertEqual(close_hm, (16, 0))


if __name__ == "__main__":
    unittest.main()
