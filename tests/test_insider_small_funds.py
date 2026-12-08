"""👥 2026-12-08: buyers under $10k don't make a cluster; investment funds / BDCs aren't posted."""
import json
import unittest
from unittest import mock

import insiders
from tests.test_insiders import CEO, DIR, f4


class SmallBuyers(unittest.TestCase):
    def book(self, *fs):
        b = {}
        for i, f in enumerate(fs):
            insiders.add_buys(b, f, f"a{i}", "2026-12-08")
        return b["ZNTX"]

    def test_tiny_second_buyer_no_cluster(self):
        rows = self.book(f4("Stark Eugene", DIR, [("2026-12-07", "P", 4000, 54.0)]),
                         f4("Majmudar Anang", CEO, [("2026-12-01", "P", 40, 55.0)]))      # $2.2k
        self.assertIsNone(insiders.cluster(rows, "2026-12-08"))

    def test_tiny_buyer_dropped_from_bigger_cluster(self):
        rows = self.book(f4("Smith John", CEO, [("2026-12-02", "P", 20000, 5.0)]),
                         f4("Doe Jane", DIR, [("2026-12-03", "P", 20000, 5.0)]),
                         f4("Roe Rick", DIR, [("2026-12-04", "P", 500, 5.0)]))            # $2.5k
        n, total, win = insiders.cluster(rows, "2026-12-08")
        self.assertEqual((n, total), (2, 200000))
        self.assertNotIn("Roe Rick", {r[1] for r in win})

    def test_small_buys_add_up_per_insider(self):
        rows = self.book(f4("Smith John", CEO, [("2026-12-02", "P", 20000, 5.0)]),
                         f4("Doe Jane", DIR, [("2026-12-03", "P", 1200, 5.0)]),
                         f4("Doe Jane", DIR, [("2026-12-05", "P", 1200, 5.0)]))           # $6k + $6k = $12k
        self.assertEqual(insiders.cluster(rows, "2026-12-08")[0], 2)


class Funds(unittest.TestCase):
    def sub(self, sic, forms):
        return {"sic": sic, "filings": {"recent": {"form": forms}}}

    def test_is_fund(self):
        self.assertTrue(insiders.is_fund(self.sub("0000", ["N-CSR", "4", "N-PX"])))      # closed-end fund
        self.assertTrue(insiders.is_fund(self.sub("", ["10-K", "N-2ASR", "4"])))         # BDC
        self.assertFalse(insiders.is_fund(self.sub("6022", ["10-K", "4"])))              # bank
        self.assertFalse(insiders.is_fund(self.sub("", ["10-K", "8-K"])))               # no code, no fund forms

    def test_fund_cluster_not_posted_and_cached(self):
        a = f4("Smith John", CEO, [("2026-11-10", "P", 20000, 5.0)])
        b = f4("Doe Jane", DIR, [("2026-11-11", "P", 20000, 5.0)])
        st, main, other, calls = {}, [], [], []
        w = insiders.InsiderWatch(lambda t, s: main.append(t), lambda t, s: other.append(t), ("ZNTX",))

        def get(url, timeout=30):
            calls.append(url)
            return json.dumps(self.sub("0000", ["N-CSR"])).encode()
        with mock.patch.object(insiders, "price_now", lambda tk: 5.0), \
                mock.patch.object(insiders, "market_cap", lambda tk, *a: 3e8), \
                mock.patch.object(insiders, "_get", get), \
                mock.patch.object(insiders, "datetime", wraps=insiders.datetime) as dt:
            dt.now.return_value = insiders.datetime(2026, 11, 12, 12, tzinfo=insiders.timezone.utc)
            w._finish(st, [("x0", None)], now=0)
            w._finish(st, [("a1", a, 7), ("a2", b, 7)], now=1000)
            w._finish(st, [], now=1000 + insiders.HOLD_SECONDS)
            w._finish(st, [("a3", f4("Roe Rick", DIR, [("2026-11-12", "P", 30000, 5.0)]), 7)], now=5000)
            w._finish(st, [], now=5000 + insiders.HOLD_SECONDS)
        self.assertEqual((main, other), ([], []))
        self.assertEqual(st["fund"], {"7": True})
        self.assertEqual(len(calls), 1)                                   # looked up once

    def test_lookup_failure_still_posts(self):
        st = {}
        with mock.patch.object(insiders, "_get", side_effect=OSError):
            self.assertIsNone(insiders.fund_cik(st, 7))
        self.assertNotIn("7", st.get("fund", {}))


if __name__ == "__main__":
    unittest.main()
