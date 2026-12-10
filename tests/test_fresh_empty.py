"""2026-12-10 ("4."): ⏳ warns when a source answers with NOTHING (Yahoo market value Dec 3–8), not only old data."""
import json
import unittest
from unittest import mock

import context
import fresh
import movers

EMPTY = json.dumps({"timeseries": {"result": [{"meta": {}, "trailingMarketCap": None}]}})
FULL = json.dumps({"timeseries": {"result": [{"meta": {}, "trailingMarketCap": [{"reportedValue": {"raw": 5e8}}]}]}})


def nasdaq(value):
    return json.dumps({"data": {"summaryData": {"MarketCap": {"value": value}}}})


class EmptyMarketValue(unittest.TestCase):
    def setUp(self):
        fresh._pending.clear()
        movers._CAPS.clear()
        self.st = {}

    def caps(self, yahoo, nq, syms=("AAA", "BBB", "CCC", "DDD", "EEE", "ZNTX")):
        def get(url, *a, **k):
            return nq if "nasdaq.com" in url else yahoo
        with mock.patch.object(movers, "_get", get):
            for s in syms:
                movers.market_cap(s)
        fresh.merge(self.st)

    def test_yahoo_empty_backup_ok(self):
        self.caps(EMPTY, nasdaq("$1,234,567"))
        self.assertIn("empty answers for 6 of 6", fresh.stale(self.st, "Yahoo market value"))
        self.assertEqual(fresh.stale(self.st, "Market value"), "")           # Nasdaq filled them in

    def test_both_empty(self):
        self.caps(EMPTY, nasdaq("N/A"))
        self.assertIn("no value from Yahoo or Nasdaq for 6 of 6", fresh.stale(self.st, "Market value"))

    def test_all_fine(self):
        self.caps(FULL, nasdaq("N/A"))
        self.assertEqual(fresh.stale(self.st, "Yahoo market value"), "")
        self.assertEqual(fresh.stale(self.st, "Market value"), "")

    def test_a_few_tiny_stocks_without_value_are_normal(self):
        self.caps(FULL, nasdaq("N/A"), syms=[f"S{i}" for i in range(20)])
        self.caps(EMPTY, nasdaq("N/A"), syms=["X1", "X2", "X3", "X4", "X5"])
        self.assertEqual(fresh.stale(self.st, "Yahoo market value"), "")     # 5 of 25 < 80%
        self.assertEqual(fresh.stale(self.st, "Market value"), "")           # 5 of 25 < 50%

    def test_market_value_one_warning_then_recovery(self):
        sent = []
        w = fresh.FreshWatch(lambda text, quiet: sent.append(text), now=lambda: 1_000_000.0)
        for s in ("AAA", "BBB", "CCC", "DDD", "EEE"):
            fresh.got("Market value", s, None)
        w.check(self.st)
        self.assertEqual(len(sent), 1)
        self.assertIn("Market value: returning NOTHING", sent[0])
        w.last = float("-inf")
        w.check(self.st)
        self.assertEqual(len(sent), 1)                                      # no repeat
        for s in ("AAA", "BBB", "CCC", "DDD", "EEE"):
            fresh.got("Market value", s, 1e9)
        w.last = float("-inf")
        w.check(self.st)
        self.assertIn("fresh data again", sent[-1])

    def test_yahoo_only_is_daily_line_not_a_ping(self):
        sent = []
        w = fresh.FreshWatch(lambda text, quiet: sent.append(text), now=lambda: 1_000_000.0)
        self.st = {"_fresh": {"Yahoo market value": {"ok": {}, "bad": {}, "beat": None, "alerted": True}}}
        for s in ("AAA", "BBB", "CCC", "DDD", "EEE"):
            fresh.got("Yahoo market value", s, None)
            fresh.got("Market value", s, 1e9)
        w.check(self.st)
        self.assertEqual(sent, [])                                          # no ⚠️, and no ✅ for the old flag
        line = fresh.line(self.st)
        self.assertIn("Yahoo market value — empty answers for 5 of 5", line)
        self.assertIn("non-US stocks have no size", line)

    def test_context_market_cap_reports(self):
        with mock.patch.object(context, "_get", lambda *a, **k: EMPTY), \
                mock.patch.object(context, "_nasdaq_cap", lambda s: 7e8), \
                mock.patch.object(context, "_cached", lambda key, ttl, f: f()):
            self.assertEqual(context.market_cap("ZNTX"), 7e8)
        fresh.merge(self.st)
        self.assertIn("ZNTX", self.st["_fresh"]["Yahoo market value"]["bad"])
        self.assertIn("ZNTX", self.st["_fresh"]["Market value"]["ok"])


if __name__ == "__main__":
    unittest.main()
