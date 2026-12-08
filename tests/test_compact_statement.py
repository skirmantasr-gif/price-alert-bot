"""Hourly 🧪 statement: many holdings → summary + 3 best / 3 worst; full list in Monday's first statement (2026-12-08)."""
import unittest
from unittest import mock
from datetime import datetime
from zoneinfo import ZoneInfo

import paper

NY = ZoneInfo("America/New_York")


def state(n):
    st = paper.new_state(0)
    pf = st["pf"]["insider"]
    for i in range(n):
        pf["open"][f"T{i:02d}"] = {"p0": 10.0, "eur": 9.98, "cost": 10.0, "t": 0}
    return st


def data_for(prices):
    return lambda tk: {"bars": [(1, prices.get(tk, 10.0), 0, "2026-12-08")]}


class Compact(unittest.TestCase):
    def test_many_holdings_compact(self):
        st = state(20)
        prices = {"T00": 13.0, "T01": 12.0, "T02": 11.0, "T03": 7.0, "T04": 8.0, "T05": 9.0}
        with mock.patch.object(paper, "_last", lambda data, tk, now: prices.get(tk, 10.0)), \
                mock.patch.object(paper, "_peak", lambda data, tk, pos, now: 13.0):
            txt = paper.account(st, "insider", 3600, data_for(prices))
        self.assertIn("📋 20 holdings: 3 up · 17 down or flat (full list: Mondays)", txt)
        self.assertIn("🟢 best: $T00 +30", txt)
        self.assertLess(txt.index("$T01"), txt.index("$T02"))
        self.assertIn("🔴 worst: $T03", txt)
        self.assertNotIn("sells at:", txt)

    def test_few_holdings_listed(self):
        txt = paper.account(state(5), "insider", 3600, data_for({}))
        self.assertEqual(txt.count("sells at:"), 5)

    def test_full_flag(self):
        txt = paper.account(state(20), "insider", 3600, data_for({}), full=True)
        self.assertEqual(txt.count("sells at:"), 20)

    def test_monday_first_statement_full_once(self):
        sent = []
        pt = paper.Tracker.__new__(paper.Tracker)
        pt.send = lambda text, silent: sent.append(text) or True
        pt.data = data_for({})
        st = state(20)
        mon = datetime(2026, 12, 7, 10, 0, tzinfo=NY).timestamp()
        pt._post(st, mon, "a")
        pt._post(st, mon + 3600, "b")
        tue = datetime(2026, 12, 8, 10, 0, tzinfo=NY).timestamp()
        pt._post(st, tue, "c")
        self.assertEqual(sent[0].count("sells at:"), 20)
        self.assertNotIn("sells at:", sent[1])
        self.assertNotIn("sells at:", sent[2])


if __name__ == "__main__":
    unittest.main()
