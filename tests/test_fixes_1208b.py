"""2026-12-08 late fixes: market value backup from Nasdaq (Yahoo's came back empty), honest practice fill label."""
import json
import unittest
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

import context
import movers
import paper

NY = ZoneInfo("America/New_York")
EMPTY = json.dumps({"timeseries": {"result": [{"meta": {"symbol": ["ZNTX"]}}]}}).encode()
NASDAQ = json.dumps({"data": {"summaryData": {"MarketCap": {"label": "Market Cap", "value": "293,982,732,600"}}}}).encode()


def fake_get(url, timeout=30):
    return NASDAQ if "nasdaq.com" in url else EMPTY


class MarketValue(unittest.TestCase):
    def setUp(self):
        movers._CAPS.clear()
        context._c.clear()

    def test_movers_falls_back_to_nasdaq(self):
        with mock.patch.object(movers, "_get", fake_get):
            self.assertEqual(movers.market_cap("ZNTX"), 293_982_732_600.0)

    def test_context_falls_back_and_big_company_not_high(self):
        with mock.patch.object(context, "_get", fake_get), mock.patch.object(movers, "_get", fake_get):
            self.assertEqual(context.market_cap("ZNTX"), 293_982_732_600.0)

    def test_nasdaq_junk_is_none(self):
        bad = json.dumps({"data": {"summaryData": {"MarketCap": {"value": "N/A"}}}}).encode()
        with mock.patch.object(movers, "_get", lambda url, timeout=30: bad):
            self.assertIsNone(movers.nasdaq_cap("ZNTX"))
        self.assertIsNone(movers.nasdaq_cap("ZNTX.AX"))

    def test_context_none_not_cached_long(self):
        with mock.patch.object(context, "_get", side_effect=OSError), \
                mock.patch.object(movers, "_get", side_effect=OSError):
            self.assertIsNone(context.market_cap("ZNTX"))
        with mock.patch.object(context, "_get", fake_get), mock.patch.object(movers, "_get", fake_get):
            context._c.clear()   # after the 10-minute retry window
            self.assertIsNotNone(context.market_cap("ZNTX"))


class FillLabel(unittest.TestCase):
    def ts(self, *a):
        return datetime(*a, tzinfo=NY).timestamp()

    def test_in_hours_thin_stock(self):
        self.assertEqual(paper._late(self.ts(2026, 12, 8, 14, 46), self.ts(2026, 12, 8, 15, 14)), 28)
        self.assertIn("first trade 28 min after the order (thinly traded)", paper._late_text(28))

    def test_night_order_is_next_open(self):
        self.assertEqual(paper._late(self.ts(2026, 12, 8, 20, 0), self.ts(2026, 12, 9, 9, 30)), "open")
        self.assertEqual(paper._late(self.ts(2026, 12, 8, 7, 0), self.ts(2026, 12, 8, 9, 30)), "open")
        self.assertEqual(paper._late_text("open"), " — next opening price")
        self.assertEqual(paper._late_text(True), " — next opening price")      # old log entries

    def test_quick_fill_no_label(self):
        self.assertEqual(paper._late(self.ts(2026, 12, 8, 11, 0), self.ts(2026, 12, 8, 11, 5)), "")
        self.assertEqual(paper._late_text(""), "")


if __name__ == "__main__":
    unittest.main()
