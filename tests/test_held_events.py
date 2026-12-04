"""📅 Owner 2026-12-04: held-stock events every two days (not only Mondays), drug names, and an FDA decision for one
drug must not close another drug's date (Gilead: Biktarvy vs anito-cel). Made-up tickers."""
import unittest
from datetime import date
from unittest import mock

import catalysts
import morning

SNIP = ("License Application for anito-cel in 4L+ R/R MM has been accepted by FDA, with a PDUFA target action date of "
        "December 23, 2026.")


def state():
    return {"_fdacal": {"ev": {"ZNTX:2026-12-23": {"t": "ZNTX", "name": "Zentex Bio", "date": "2026-12-23", "snip": SNIP},
                               "AAA:2026-12-12": {"t": "AAA", "name": "Aaa Pharma", "date": "2026-12-12", "snip": ""}}},
            "_readouts": {"ev": {"r1": {"t": "BBB", "drug": "zentimab", "phase": "3", "when": "December 2026",
                                        "a": "2026-12-01", "b": "2026-12-31", "pivotal": True, "lead": True},
                                 "r2": {"t": "BBB", "drug": "Zentimab", "phase": "3", "when": "December 2026",
                                        "a": "2026-12-01", "b": "2026-12-31", "pivotal": True, "lead": True}},
                          "told": {}}}


class DrugMatch(unittest.TestCase):
    def test_other_drug_approval_keeps_date_open(self):
        st = state()
        self.assertFalse(catalysts.mark_decided(st, "ZNTX", "FDA approves Zentex's Biktarvy® for children",
                                                today=date(2026, 12, 4)))
        self.assertTrue(catalysts.mark_decided(st, "ZNTX", "Zentex receives FDA approval for anito-cel",
                                               today=date(2026, 12, 4)))
        self.assertIn("ZNTX:2026-12-23", catalysts.decided_keys(st))

    def test_saved_wrong_drug_decision_ignored(self):
        st = state()
        st["_fdacal"]["decided"] = {"ZNTX:2026-12-23": {"title": "FDA approves Zentex's Biktarvy® for kids",
                                                        "at": "2026-12-01", "approved": True}}
        self.assertEqual(catalysts.decided_keys(st), {})

    def test_no_drug_named_still_counts(self):
        self.assertTrue(catalysts.same_drug("Zentex wins FDA approval", SNIP))
        self.assertTrue(catalysts.same_drug("FDA approves Aaa's imsidolimab", ""))


class Events(unittest.TestCase):
    def test_full_list_every_two_days(self):
        st = {}
        self.assertTrue(morning.full_due(st, date(2026, 12, 4)))
        st["mine_full"] = "2026-12-04"
        self.assertFalse(morning.full_due(st, date(2026, 12, 5)))
        self.assertTrue(morning.full_due(st, date(2026, 12, 6)))

    def test_lines(self):
        full = morning.my_events(state(), {"ZNTX", "AAA", "BBB"}, date(2026, 12, 4), True)
        text = "\n".join(full)
        self.assertIn("FDA decision on anito-cel Wed Dec 23 (in 19 days)", text)
        self.assertIn("$AAA</b> FDA decision Sat Dec 12 (in 8 days) — weekend", text)
        self.assertEqual(text.count("$BBB"), 1)               # same trial from two filings shown once
        self.assertIn("any day now, by Dec 31", text)
        short = morning.my_events(state(), {"ZNTX", "AAA"}, date(2026, 12, 11), False)
        self.assertEqual(len(short), 1)
        self.assertIn("tomorrow", short[0])

    def test_alert_without_result_keeps_trial(self):
        st = state()
        st["_readouts"]["told"] = {"BBB": "2026-12-02"}       # a 🧬 alert, not the results
        self.assertIn("$BBB", "\n".join(morning.my_events(st, {"BBB"}, date(2026, 12, 4), True)))
        st["_readouts"]["ev"]["r1"]["out"] = st["_readouts"]["ev"]["r2"]["out"] = "2026-12-03"
        self.assertEqual(morning.my_events(st, {"BBB"}, date(2026, 12, 4), True), [])

    def test_events_sent_when_picks_fail(self):
        sent = []
        w = morning.MorningWatch(lambda t, s: sent.append(t) or True, {"AAA"})
        st = state()
        with mock.patch.object(morning, "_ny_now", return_value=mock.Mock(
                date=lambda: date(2026, 12, 4), strftime=lambda f: "Fri Dec 04")):
            self.assertTrue(w.events_only(st.setdefault("_morning", {}), st))
        self.assertIn("Your stocks' coming events", sent[0])
        self.assertIn("$AAA", sent[0])
        self.assertEqual(st["_morning"]["mine_full"], "2026-12-04")


if __name__ == "__main__":
    unittest.main()
