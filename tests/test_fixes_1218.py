"""2026-12-18: third market-value source (SEC shares x Yahoo price) after Yahoo AND Nasdaq went empty;
Nasdaq paused after 3 failures in a row."""
import json
import unittest
from unittest import mock

import context
import movers
import news

EMPTY = json.dumps({"timeseries": {"result": [{"meta": {"symbol": ["ZNTX"]}}]}}).encode()
CHART = json.dumps({"chart": {"result": [{"meta": {"regularMarketPrice": 4.0}}]}}).encode()


def sec_doc(rows):
    return json.dumps({"units": {"shares": rows}}).encode()


class FakeResp:
    def __init__(self, body):
        self.body = body

    def read(self, *a):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_get(url, timeout=30):
    if "nasdaq.com" in url:
        raise TimeoutError
    return CHART if "/chart/" in url else EMPTY


US_ROWS = [{"end": "2026-07-31", "filed": "2026-08-05", "form": "10-Q", "val": 40_000_000},
           {"end": "2026-10-31", "filed": "2026-11-06", "form": "10-Q", "val": 50_000_000},
           {"end": "2026-12-01", "filed": "2026-12-02", "form": "8-K", "val": 999}]


class SecMarketValue(unittest.TestCase):
    def setUp(self):
        movers._CAPS.clear()
        movers._SEC_SH.clear()
        context._c.clear()
        movers._NQ_FAILS, movers._NQ_OFF_UNTIL = 0, 0.0
        self.p = [mock.patch.object(news, "SEC_CONTACT", "test@example.com"),
                  mock.patch.object(news, "sec_cik", lambda t: 123 if t == "ZNTX" else None)]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        movers._NQ_FAILS, movers._NQ_OFF_UNTIL = 0, 0.0

    def _sec(self, rows):
        return mock.patch.object(movers.urllib.request, "urlopen", lambda req, timeout=20: FakeResp(sec_doc(rows)))

    def test_movers_uses_sec_shares_times_price(self):
        with mock.patch.object(movers, "_get", fake_get), self._sec(US_ROWS):
            self.assertEqual(movers.market_cap("ZNTX"), 200_000_000.0)    # latest 10-Q 50M x $4

    def test_context_uses_sec_too(self):
        with mock.patch.object(context, "_get", fake_get), mock.patch.object(movers, "_get", fake_get), \
                self._sec(US_ROWS):
            self.assertEqual(context.market_cap("ZNTX"), 200_000_000.0)

    def test_foreign_filer_gives_none(self):
        rows = [{"end": "2025-12-31", "filed": "2026-04-01", "form": "20-F", "val": 5_000_000_000}]
        with mock.patch.object(movers, "_get", fake_get), self._sec(rows):
            self.assertIsNone(movers.market_cap("ZNTX"))

    def test_unknown_ticker_and_no_contact(self):
        with mock.patch.object(movers, "_get", fake_get), self._sec(US_ROWS):
            self.assertIsNone(movers.sec_cap("AAA"))
            self.assertIsNone(movers.sec_cap("ZNTX.AX"))
            with mock.patch.object(news, "SEC_CONTACT", ""):
                self.assertIsNone(movers.sec_cap("ZNTX"))

    def test_sec_shares_cached(self):
        calls = []

        def op(req, timeout=20):
            calls.append(1)
            return FakeResp(sec_doc(US_ROWS))
        with mock.patch.object(movers.urllib.request, "urlopen", op):
            movers.sec_shares_us(123)
            movers.sec_shares_us(123)
        self.assertEqual(len(calls), 1)

    def test_nasdaq_paused_after_three_failures(self):
        calls = []

        def g(url, timeout=30):
            calls.append(url)
            raise TimeoutError
        with mock.patch.object(movers, "_get", g):
            for s in ("AAA", "BBB", "OTHR", "ZNTX"):
                self.assertIsNone(movers.nasdaq_cap(s))
        self.assertEqual(len(calls), 3)          # 4th stock skipped
        self.assertGreater(movers._NQ_OFF_UNTIL, 0)


if __name__ == "__main__":
    unittest.main()
