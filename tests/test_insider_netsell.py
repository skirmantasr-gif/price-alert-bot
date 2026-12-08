"""Insiders who sold as much as they bought in the window don't count as cluster buyers (AUGO, 2026-12-08)."""
import unittest
from unittest import mock

import insiders
from tests.test_insiders import CEO, DIR, f4


class NetSellers(unittest.TestCase):
    def test_parse_keeps_sales(self):
        f = f4("Mauad Bruno", DIR, [("2026-12-07", "P", 50000, 70.57), ("2026-12-07", "S", 60000, 71.35),
                                     ("2026-12-07", "C", 140998, 71.0)])
        self.assertEqual(f["buys"], [("2026-12-07", 50000.0, 70.57)])
        self.assertEqual(f["sells"], [("2026-12-07", 60000.0, 71.35)])

    def augo(self):
        book, sells, today = {}, {}, "2026-12-08"
        big = f4("Mauad Bruno", DIR, [("2026-12-07", "P", 50000, 70.57), ("2026-12-07", "S", 60000, 71.35)])
        earlier = f4("Mauad Bruno", DIR, [("2026-12-04", "S", 67798, 72.80)])
        small = f4("Fenn Richmond", DIR, [("2026-11-30", "P", 1000, 67.53)])
        for acc, f in (("a1", big), ("a0", earlier), ("a2", small)):
            insiders.add_buys(book, f, acc, today)
            insiders.add_sells(sells, f, acc, today)
        return book, sells, today

    def test_augo_net_seller_is_no_cluster(self):
        book, sells, today = self.augo()
        self.assertIsNotNone(insiders.cluster(book["ZNTX"], today))                 # buys alone: "cluster"
        self.assertIsNone(insiders.cluster(book["ZNTX"], today, sells=sells["ZNTX"]))

    def test_buyer_who_sold_less_still_counts_with_warning(self):
        book, sells, today = {}, {}, "2026-11-12"
        a = f4("Smith John", CEO, [("2026-11-10", "P", 40000, 5.0), ("2026-11-10", "S", 2000, 5.0)])
        b = f4("Doe Jane", DIR, [("2026-11-11", "P", 20000, 5.0)])
        for acc, f in (("x1", a), ("x2", b)):
            insiders.add_buys(book, f, acc, today)
            insiders.add_sells(sells, f, acc, today)
        n, total, rows = insiders.cluster(book["ZNTX"], today, sells=sells["ZNTX"])
        self.assertEqual(n, 2)
        text, _ = insiders.message("ZNTX", "Zentrox", n, total, rows, sold=insiders.sold_by(sells["ZNTX"], today))
        self.assertIn("⚠️ Also SOLD in the same 2 weeks: Smith John $10k", text)

    def test_old_sales_outside_window_ignored(self):
        book, sells, today = {}, {}, "2026-12-08"
        a = f4("Smith John", CEO, [("2026-12-05", "P", 40000, 5.0)])
        old = f4("Smith John", CEO, [("2026-11-01", "S", 900000, 5.0)])
        b = f4("Doe Jane", DIR, [("2026-12-06", "P", 20000, 5.0)])
        for acc, f in (("y1", a), ("y0", old), ("y2", b)):
            insiders.add_buys(book, f, acc, today)
            insiders.add_sells(sells, f, acc, today)
        self.assertEqual(insiders.cluster(book["ZNTX"], today, sells=sells["ZNTX"])[0], 2)

    def test_finish_records_sales_and_skips_post(self):
        big = f4("Mauad Bruno", DIR, [("2026-11-11", "P", 50000, 70.57), ("2026-11-11", "S", 60000, 71.35)])
        small = f4("Fenn Richmond", DIR, [("2026-11-10", "P", 1000, 67.53)])
        st, main, other = {}, [], []
        w = insiders.InsiderWatch(lambda t, s: main.append(t), lambda t, s: other.append(t), ("ZNTX",))
        with mock.patch.object(insiders, "price_now", lambda tk: 70.0), \
                mock.patch.object(insiders, "market_cap", lambda tk, *a: 5e9), \
                mock.patch.object(insiders, "dollar_volume", lambda tk: 5e7), \
                mock.patch.object(insiders, "datetime", wraps=insiders.datetime) as dt:
            dt.now.return_value = insiders.datetime(2026, 11, 12, 12, tzinfo=insiders.timezone.utc)
            w._finish(st, [("x0", None)], now=0)
            w._finish(st, [("b1", big), ("b2", small)], now=1000)
            w._finish(st, [], now=1000 + insiders.HOLD_SECONDS)
        self.assertEqual((main, other), ([], []))
        self.assertIn("ZNTX", st["sells"])

    def test_history_lookup_rereads_seen_filings(self):
        w = insiders.InsiderWatch(lambda *a: None, lambda *a: None, ())
        buy = f4("Fenn Richmond", DIR, [("2026-11-10", "P", 1000, 67.53)])
        calls = []
        with mock.patch.object(insiders, "feed_page_retry", lambda start: [("new1", 7)] if start == 0 else []), \
                mock.patch.object(insiders, "filing_xml", lambda cik, acc: calls.append(acc) or b"x"), \
                mock.patch.object(insiders, "parse_form4", lambda x: buy), \
                mock.patch.object(insiders, "recent_form4", lambda cik: ["old_sale", "new1"]), \
                mock.patch.object(insiders, "SEC_PAUSE", 0), mock.patch.object(insiders.time, "sleep", lambda s: None):
            res = w._scan(["old_sale", "zzz"])
        self.assertIn("old_sale", calls)                       # seen before, read again for its sales
        self.assertEqual(calls.count("new1"), 1)


if __name__ == "__main__":
    unittest.main()
