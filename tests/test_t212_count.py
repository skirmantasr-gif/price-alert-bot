"""Only trades on markets Trading 212 offers count for the record and the real-money rule (2026-12-08)."""
import unittest
from unittest import mock

import paper


def tr(tk, ret=0.02, vs=0.02):
    return {"tk": tk, "ret": ret, "vs": vs, "eur": 0.2, "t0": 0, "t": 1, "why": "x", "src": "contract"}


class T212(unittest.TestCase):
    def test_markets(self):
        for tk in ("ZNTX", "BRK.B", "AAA.DE", "AAA.L", "AAA.PA", "AAA.ST"):
            self.assertTrue(paper.t212_ok(tk), tk)
        for tk in ("0861.HK", "DOW.AX", "AAA.T", "AAA.TO", "AAA.NS", "AAA.KS", "600000.SS"):
            self.assertFalse(paper.t212_ok(tk), tk)

    def test_stats_leave_out_untradable(self):
        pf = paper._pf()
        pf["closed"] = [tr("ZNTX", 0.05), tr("AAA.DE", -0.02), tr("0861.HK", 0.30), tr("DOW.AX", 0.20)]
        line = paper.stats(pf)
        self.assertIn("1/2 won", line)
        self.assertIn("avg trade +1.5%", line)
        self.assertIn("🚫 2 trade(s) on markets Trading 212 doesn't offer not counted", line)

    def test_only_untradable(self):
        pf = paper._pf()
        pf["closed"] = [tr("0861.HK")]
        self.assertIn("🚫 1 closed trade(s)", paper.stats(pf))

    def test_rule_counts_only_t212(self):
        pf = paper._pf()
        pf["closed"] = [tr("ZNTX")] * 25 + [tr("AAA.HK")] * 10
        st = {"pf": {"likely": pf}}
        with mock.patch.object(paper, "_bench", lambda *a: 100.0), \
                mock.patch.object(paper, "value", lambda p, now, data: 120.0):
            t = paper.money_rule(st, 0, None)
        self.assertIn("❌ not yet", t)
        self.assertIn("25/30 closed", t)
        self.assertIn("Trading 212 markets", t)


if __name__ == "__main__":
    unittest.main()


class BuyRules1208(unittest.TestCase):
    def fresh(self):
        return paper.new_state(0)

    def pending(self, st):
        return {k for k, pf in st["pf"].items() if pf.get("pending")}

    def test_news_calls_not_bought_by_likely_family(self):
        st = self.fresh()
        paper.on_signal(st, {"tk": "ZNTX", "src": "news", "d": "up", "c": "high", "p0": 10.0}, now=100)
        got = self.pending(st)
        self.assertNotIn("likely", got)
        self.assertNotIn("calm", got)
        self.assertNotIn("ext", got)
        self.assertIn("strong", got)                      # 💪 rule unchanged

    def test_sec_calls_still_bought(self):
        st = self.fresh()
        paper.on_signal(st, {"tk": "ZNTX", "src": "sec", "d": "up", "c": "medium", "p0": 10.0}, now=100)
        self.assertTrue({"likely", "calm", "ext"} <= self.pending(st))

    def test_no_buys_outside_t212_markets(self):
        st = self.fresh()
        paper.on_signal(st, {"tk": "0861.HK", "src": "contract", "d": "up", "c": "high", "p0": 10.0}, now=100)
        paper.on_signal(st, {"tk": "DOW.AX", "src": "contract", "d": "up", "c": "high", "p0": 10.0}, now=100)
        self.assertEqual(self.pending(st), set())
        paper.on_signal(st, {"tk": "SNG.DE", "src": "contract", "d": "up", "c": "high", "p0": 10.0}, now=100)
        self.assertIn("strong", self.pending(st))
