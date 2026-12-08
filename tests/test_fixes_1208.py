"""2026-12-08 check: trial-failure 8-K labelled Neutral, statement 'worst drop' counted top-ups, crash ping-pong alerts."""
import unittest
from datetime import datetime, timezone
from unittest import mock

import bot
import filings
import impact
import paper


class FilingEffect(unittest.TestCase):
    IT = {"form": "8-K", "items": ["7.01", "8.01"], "cik": 1, "acc": "0001-26-000999", "doc": "a.htm", "ticker": "ZNTX"}

    def summarize(self, answer):
        filings._cache.clear()
        with mock.patch.object(filings, "SEC_CONTACT", "x"), mock.patch.object(filings, "filing_text", lambda it: "x" * 500), \
                mock.patch.object(filings, "_ask", lambda *a: answer), mock.patch("impact.ai_enabled", lambda: True):
            return filings.summarize(dict(self.IT), "Zentrix")

    def sec_item(self, s):
        return dict(self.IT, kind="sec", title="SEC filing: 8-K", ai_sum=s)

    def test_failed_trial_is_down(self):
        s = self.summarize({"summary": "Both Phase 3 trials missed their primary endpoint.", "dilution": "no",
                            "dilution_why": "", "effect": "down", "effect_why": "both <b>Phase 3</b> trials failed http://x.com"})
        it = self.sec_item(s)
        impact.assign([it], {}, lambda m: None)
        d, conf, why, by = it["impact"]
        self.assertEqual((d, conf, by), ("down", "medium", "ai"))
        self.assertNotIn("<", why)
        self.assertNotIn("http", why)
        self.assertIn("🔴 Likely DOWN", impact.label(it["impact"]))

    def test_rules_win_when_they_have_a_view(self):
        s = {"summary": "x", "dilution": "no", "why": "", "effect": "up", "effect_why": "fine"}
        it = dict(self.sec_item(s), items=["1.03"])            # bankruptcy: rules say down/high
        impact.assign([it], {}, lambda m: None)
        self.assertEqual(it["impact"][:2], ("down", "high"))

    def test_neutral_or_old_answer_stays_neutral(self):
        for s in ({"summary": "x", "dilution": "no", "why": "", "effect": "neutral"},
                  {"summary": "x", "dilution": "no", "why": ""},          # cached before this change
                  None):
            it = self.sec_item(s)
            impact.assign([it], {}, lambda m: None)
            self.assertEqual(it["impact"][0], "neutral")

    def test_bad_effect_value_is_neutral(self):
        s = self.summarize({"summary": "x", "dilution": "no", "dilution_why": "", "effect": "sideways", "effect_why": ""})
        self.assertEqual(s["effect"], "neutral")


class StatementDrawdownWithTopups(unittest.TestCase):
    def test_uses_money_in_curve_not_raw_values(self):
        pf = paper._pf()
        pf.update(cash=0.0, topup=100.0)
        pf["open"] = {"AAA": {"p0": 10.0, "eur": 200.0, "cost": 200.0, "t": 0}}
        # raw values: €300 top before a €100 refund-like dip would read -50%; per money in it is only -5%
        pf["eq"] = [100.0, 300.0, 190.0]
        pf["eqb"] = [100.0, 300.0, 200.0]
        txt = paper.account({"pf": {"insider": pf}}, "insider", 100, lambda t: None)
        self.assertIn("worst drop -5.0%", txt)
        self.assertNotIn("-36.7%", txt)


class ExtremeDayDamping(unittest.TestCase):
    # IMUX 2026-12-08 (prev close $7.70): alerts at these LT times/prices after the -84% open
    IMUX = [("14:47", 1.25), ("15:03", 1.41), ("15:28", 1.58), ("15:44", 1.37), ("16:01", 1.51), ("16:31", 1.29)]

    @staticmethod
    def _ts(hm):
        h, m = map(int, hm.split(":"))
        return datetime(2026, 12, 8, h - 2, m, tzinfo=timezone.utc).timestamp()

    def test_imux_bounces_mostly_quiet(self):
        ref, ref_time, sent = 8.22, datetime(2026, 12, 7, 23, 0, tzinfo=timezone.utc).isoformat(), []
        for hm, p in self.IMUX:
            change, day = p / ref - 1, p / 7.70 - 1
            if abs(change) >= 0.035 and not bot.big_day_hold(change, day, 0.035, ref_time, now=self._ts(hm)):
                sent.append(hm)
                ref, ref_time = p, datetime.fromtimestamp(self._ts(hm), timezone.utc).isoformat()
        self.assertEqual(sent[0], "14:47")          # the crash itself at once
        self.assertLessEqual(len(sent), 2, sent)    # was 6

    def test_extreme_day_rules(self):
        now = datetime.now(timezone.utc)
        t = now.timestamp()
        self.assertTrue(bot.big_day_hold(0.14, -0.84, 0.035, now.isoformat(), now=t + 3600))   # < 20%: wait
        self.assertTrue(bot.big_day_hold(0.22, -0.84, 0.035, now.isoformat(), now=t + 1200))   # 20%+ but < 30 min
        self.assertFalse(bot.big_day_hold(0.22, -0.84, 0.035, now.isoformat(), now=t + 1801))  # 20%+ and 30 min
        self.assertFalse(bot.big_day_hold(-0.30, -0.84, 0.035, now.isoformat(), now=t + 60))   # new 25%+ leg
        # a merely big day (-30%) keeps the old 10% / 15 min rule
        self.assertFalse(bot.big_day_hold(0.12, -0.30, 0.035, now.isoformat(), now=t + 901))


if __name__ == "__main__":
    unittest.main()
