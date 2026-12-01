"""💰 Follow-up when insiders keep buying after a posted cluster (COHR, Nov 2026)."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import insiders

T0 = datetime(2026, 11, 24, tzinfo=timezone.utc)


def filing(owner, usd, day, tk="COHR"):
    return {"ticker": tk, "company": "COHERENT CORP.", "officer_or_director": True, "owner": owner, "role": "Director",
            "plan": False, "buys": [(day, usd / 200, 200.0)]}


class Follow(unittest.TestCase):
    def setUp(self):
        self.out, self.st, self.k = [], {"init": True}, 0
        self.w = insiders.InsiderWatch.__new__(insiders.InsiderWatch)
        self.w.send_main = self.w.send_other = lambda t, s: self.out.append((t, s))
        self.w.watch = set()

    def scan(self, plus, *fs):
        """One scan bringing the filings, then one after the hold time, `plus` days after T0."""
        day = T0 + timedelta(days=plus)
        items = []
        for f in fs:
            self.k += 1
            items.append((f"acc{self.k}", f))
        with mock.patch.object(insiders, "datetime", wraps=datetime) as dt, \
                mock.patch.object(insiders, "price_now", return_value=200.0), \
                mock.patch.object(insiders, "market_cap", return_value=None), \
                mock.patch.object(insiders, "dollar_volume", return_value=2.18e9), \
                mock.patch.object(insiders, "daily_sigma", return_value=None):
            dt.now.return_value = day
            self.w._finish(self.st, items, None, now=day.timestamp())
            self.w._finish(self.st, [], None, now=day.timestamp() + insiders.HOLD_SECONDS + 1)

    def post(self):
        self.scan(0, filing("Digirolomo", 223e3, "2026-11-10"), filing("Pagliuca", 15.2e6, "2026-11-20"))
        self.assertEqual(len(self.out), 1)
        self.assertIn("CLUSTER BUY", self.out[0][0])

    def test_cohr_first_buyer_left_window(self):
        self.post()
        self.scan(1, filing("Pagliuca", 34.65e6, "2026-11-24"))
        self.assertEqual(len(self.out), 2)
        self.assertIn("KEEP BUYING — $34.6M more", self.out[1][0].replace("$34.7M", "$34.6M"))
        self.assertIn("$50.1M in total", self.out[1][0])
        self.assertIn("not a buy signal", self.out[1][0])
        self.scan(6, filing("Pagliuca", 2.2e6, "2026-11-25"))       # small top-up: quiet
        self.assertEqual(len(self.out), 2)

    def test_under_5m_or_not_doubled_is_quiet(self):
        self.post()
        self.scan(1, filing("Pagliuca", 10e6, "2026-11-24"))
        self.assertEqual(len(self.out), 1)
        self.scan(3, filing("Pagliuca", 6e6, "2026-11-27"))         # 16M added in two steps: doubled
        self.assertEqual(len(self.out), 2)

    def test_slow_buying_adds_up_after_rows_leave_book(self):
        self.post()
        self.scan(1, filing("Pagliuca", 10e6, "2026-11-24"))
        self.scan(24, filing("Pagliuca", 6e6, "2026-12-17"))
        self.assertEqual(len(self.out), 2)

    def test_joint_filing_counted_once(self):
        self.post()
        self.scan(1, filing("Pagliuca", 10e6, "2026-11-24"), filing("Fund LP", 10e6, "2026-11-24"))
        self.assertEqual(sum("KEEP BUYING" in t for t, _ in self.out), 0)

    def test_small_cluster_needs_5m(self):
        self.scan(0, filing("A", 1e5, "2026-11-20"), filing("B", 1e5, "2026-11-20"))
        self.scan(1, filing("B", 1e6, "2026-11-24"))
        self.assertEqual(len(self.out), 1)

    def test_unposted_stock_and_limits(self):
        self.scan(0, filing("Solo", 50e6, "2026-11-20"))
        self.assertEqual(self.out, [])
        self.st = {"init": True}
        self.post()
        for i in range(5):
            self.scan(i + 1, filing("Pagliuca", 20e6 * 2 ** i * 2, (T0 + timedelta(days=i)).strftime("%Y-%m-%d")))
        self.assertEqual(len(self.out), 1 + insiders.FOLLOW_MAX)

    def test_forgotten_after_30_days(self):
        self.post()
        self.scan(32)
        self.assertEqual(self.st["follow"], {})

    def test_old_state_without_follow(self):
        self.st = {"init": True, "posted": {"COHR": ["2026-11-20", 2, 1]}, "book": {}}
        self.scan(0, filing("Pagliuca", 50e6, "2026-11-24"))
        self.assertEqual(self.out, [])


class Size(unittest.TestCase):
    def test_cohr(self):
        a, b = insiders.size_lines(15.4e6, 42.5e9, 2.18e9)
        self.assertIn("0.04% of the company · 0.71% of one normal day's trading ($2.2B a day)", a)
        self.assertIn("1,351 past clusters at under 10%", b)

    def test_buckets_edges_and_missing(self):
        for r, lab in ((.1, "10–50%"), (.44, "10–50%"), (.5, "50–200%"), (1.04, "50–200%"), (2, "over 200%")):
            self.assertIn(lab, insiders.size_lines(r * 1e7, None, 1e7)[1])
        self.assertEqual(insiders.size_lines(1e6, None, None), [])
        self.assertEqual(len(insiders.size_lines(1e6, 1e9, None)), 1)

    def test_volume_uses_finished_days_only(self):
        ts = [int((T0 - timedelta(days=k)).timestamp()) + 54000 for k in range(30, -1, -1)]
        j = {"chart": {"result": [{"meta": {"currency": "USD", "gmtoffset": -18000}, "timestamp": ts, "indicators":
             {"quote": [{"close": [10.0] * 31, "volume": [100] * 30 + [10 ** 9]}]}}]}}
        self.assertEqual(insiders.parse_dollar_volume(j, "2026-11-24"), 1000)
        j["chart"]["result"][0]["meta"]["currency"] = "EUR"
        self.assertIsNone(insiders.parse_dollar_volume(j, "2026-11-24"))
        self.assertIsNone(insiders.parse_dollar_volume({}, "2026-11-24"))

    def test_in_both_messages_but_not_for_other_share_class(self):
        rows = [["2026-11-20", "A", "Director", 15e6, False, "a", 1], ["2026-11-20", "B", "Director", 4e5, False, "b", 1]]
        f = lambda avg: insiders.message("COHR", "C", 2, 15.4e6, rows, 42.5e9, 196.0, avg, 2.18e9)[0]
        self.assertIn("⚖️ Size", f(186.0))
        self.assertNotIn("⚖️", f(10.0))
        m = insiders.follow_message("COHR", "C", rows, 34e6, 50e6, 200.0, 196.0, 42.5e9, 2.18e9)
        self.assertIn("2.3% of one normal day", m)
        self.assertNotIn("past clusters", m)


if __name__ == "__main__":
    unittest.main()
