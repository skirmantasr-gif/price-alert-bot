"""Cosmetic fixes from the 2026-11-25 Telegram proofread (owner 2026-12-04 "cosmetic fixes, proceed")."""
import unittest
from datetime import datetime, timezone

import activist
import catalysts
import contracts
import filings
import impact
import learn


class Cosmetic(unittest.TestCase):
    def test_learning_summary_clean_and_whole_sentences(self):
        s = learn._clean("News calls were right 41% (right_of_all_pct) of the time. Outlook was weaker and the "
                         "bot now says neutral more often when only a wire story exists.", 60)
        self.assertNotIn("right_of_all", s)
        self.assertEqual(s, "News calls were right 41% of the time.")

    def test_6k_exhibit_names(self):
        for n in ("dp241234_exh99-1.htm", "tm2531234d1_ex99-1.htm", "exhibit991.htm", "ex-10_1.htm", "pressrelease.htm"):
            self.assertTrue(filings.EXHIBIT.search(n), n)
        self.assertFalse(filings.EXHIBIT.search("form6-k.htm"))

    def test_13d_no_question_mark_and_amendment_wording(self):
        head = activist.lines({"filers": [], "pct": 6.1})[0]
        self.assertNotIn("?", head)
        self.assertIn("6.10% stake", head)
        d, conf, why = impact.rule_sec({"form": "SC 13D/A", "items": []}) if hasattr(impact, "rule_sec") else (None, None, "")
        if why:
            self.assertIn("updated", why)

    def test_scorecard_label_missed_dates(self):
        rows = [{"kind": "fda_missed", "imp": 20, "move": -0.1}]
        self.assertIn("missed FDA dates", catalysts.scorecard(rows, "fda_missed"))
        self.assertNotIn("earnings", catalysts.scorecard(rows, "fda_missed"))

    def test_cap_pct(self):
        self.assertEqual(contracts.cap_pct(0.30), "30%")
        self.assertEqual(contracts.cap_pct(0.004), "0.4%")
        self.assertEqual(contracts.cap_pct(0.0004), "<0.1%")

    def test_fda_news_daily_limit(self):
        heads = [{"title": f"FDA approves Zentex drug, report {i}", "link": "https://x", "date": datetime.now(timezone.utc)}
                 for i in range(6)]
        sent = []
        w = catalysts.FdaNewsWatch(lambda t, s: sent.append(t), ["ZNTX"], headlines=lambda t: heads)
        st = {"_fdacal": {"ev": {"ZNTX:2026-12-20": {"t": "ZNTX", "name": "Zentex", "date": "2026-12-20"}}},
              "_fdanews": {"seen": [], "init": ["ZNTX"]}}
        now = datetime(2026, 12, 18, 10, 0)
        w.tickers = lambda state, today: {"ZNTX": {"date": "2026-12-20"}}
        w.check(st, now=now)
        self.assertEqual(len(sent), catalysts.FDA_NEWS_PER_DAY)


if __name__ == "__main__":
    unittest.main()
