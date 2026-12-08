"""Nasdaq option chain as the backup when CBOE's free file is old or failing (2026-12-08)."""
import json
import unittest
from datetime import date
from unittest import mock

import options

NQ = {"data": {"lastTrade": "LAST TRADE: $2.175 (AS OF DEC 8, 2026 10:29 AM ET)", "table": {"rows": [
    {"expirygroup": "December 11, 2026", "strike": None, "drillDownURL": None},
    {"expirygroup": "", "expiryDate": "Dec 11", "strike": "2.00", "c_Openinterest": "1,404", "c_Volume": "2,310",
     "c_Bid": "0.30", "c_Ask": "0.40", "p_Openinterest": "12", "p_Volume": "--", "p_Bid": "--", "p_Ask": "0.05",
     "drillDownURL": "/market-activity/stocks/zntx/option-chain/call-put-options/zntx--261211c00002000"},
    {"expirygroup": "", "expiryDate": "Jan 15", "strike": "2.50", "c_Openinterest": "5", "c_Volume": "1",
     "c_Bid": "0.10", "c_Ask": "0.20", "p_Openinterest": "0", "p_Volume": "0", "p_Bid": "0.4", "p_Ask": "0.6",
     "drillDownURL": "/market-activity/stocks/zntx/option-chain/call-put-options/zntx--270115c00002500"}]}}}

CBOE_OLD = {"timestamp": "2026-11-23 15:00:56", "data": {"current_price": 7.7, "options": [
    {"option": "ZNTX261211C00002000", "open_interest": 1, "volume": 1, "bid": 1, "ask": 2}]}}


class _Resp:
    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def read(self, n=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class ParseNasdaq(unittest.TestCase):
    def test_rows(self):
        price, iv30, rows, day = options.parse_nasdaq(NQ)
        self.assertEqual((price, iv30, day), (2.175, None, date(2026, 12, 8)))
        self.assertEqual(len(rows), 4)                       # header row skipped, call + put per strike
        self.assertIn((date(2026, 12, 11), "C", 2.0, 1404.0, 2310.0, 0.30, 0.40), rows)
        self.assertIn((date(2026, 12, 11), "P", 2.0, 12.0, 0.0, 0.0, 0.05), rows)   # "--" = 0
        self.assertIn((date(2027, 1, 15), "P", 2.5, 0.0, 0.0, 0.4, 0.6), rows)

    def test_garbage_is_empty(self):
        self.assertEqual(options.parse_nasdaq({"data": None})[2], [])


class LoadFallback(unittest.TestCase):
    def setUp(self):
        self.calls = []

    def urlopen(self, cboe, nq):
        def f(req, timeout=None):
            url = req.full_url
            self.calls.append(url)
            body = nq if "nasdaq.com" in url else cboe
            if isinstance(body, Exception):
                raise body
            return _Resp(body)
        return f

    def run_load(self, cboe, nq, min_day=date(2026, 12, 7)):
        with mock.patch("urllib.request.urlopen", self.urlopen(cboe, nq)), \
                mock.patch.object(options, "_fresh") as fr:
            try:
                return options.load("ZNTX", min_day), fr
            except Exception as e:
                return e, fr

    def test_stale_cboe_uses_nasdaq(self):
        got, fr = self.run_load(CBOE_OLD, NQ)
        price, iv30, rows = got
        self.assertEqual(price, 2.175)
        self.assertEqual(len(rows), 4)
        fr.assert_called_once_with("ok", "ZNTX")

    def test_cboe_error_uses_nasdaq(self):
        got, _ = self.run_load(OSError("403"), NQ)
        self.assertEqual(got[0], 2.175)

    def test_both_old_still_stale(self):
        old = json.loads(json.dumps(NQ))
        old["data"]["lastTrade"] = "LAST TRADE: $2.175 (AS OF NOV 23, 2026 10:29 AM ET)"
        got, fr = self.run_load(CBOE_OLD, old)
        self.assertIsInstance(got, options.Stale)
        self.assertEqual(fr.call_args[0][0], "bad")

    def test_nasdaq_down_keeps_cboe_error(self):
        got, _ = self.run_load(OSError("403"), OSError("down"))
        self.assertIsInstance(got, OSError)

    def test_fresh_cboe_never_asks_nasdaq(self):
        fresh = dict(CBOE_OLD, timestamp="2026-12-08 10:00:00")
        got, _ = self.run_load(fresh, NQ)
        self.assertEqual(got[0], 7.7)
        self.assertFalse(any("nasdaq.com" in u for u in self.calls))

    def test_switch_off(self):
        with mock.patch.object(options, "NASDAQ_ON", False):
            got, _ = self.run_load(CBOE_OLD, NQ)
        self.assertIsInstance(got, options.Stale)


if __name__ == "__main__":
    unittest.main()
