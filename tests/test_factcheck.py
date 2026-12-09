"""🔍 Fact-check (2026-12-08): A rule checks, B AI review of loud alerts, C track-record lines. No network."""
import json
import unittest
from types import SimpleNamespace
from unittest import mock

import factcheck
import insiders
import learn

F144 = """<edgarSubmission><formData><issuerInfo><nameOfPersonForWhoseAccountTheSecuritiesAreToBeSold>Zeta Fund SPC
</nameOfPersonForWhoseAccountTheSecuritiesAreToBeSold><relationshipToIssuer>May be deemed affiliate</relationshipToIssuer>
</issuerInfo><securitiesInformation><aggregateMarketValue>1200000.00</aggregateMarketValue></securitiesInformation>
<securitiesInformation><aggregateMarketValue>300000</aggregateMarketValue></securitiesInformation></formData></edgarSubmission>"""


class RuleChecks(unittest.TestCase):
    def setUp(self):
        factcheck._cache.clear()

    def test_parse_144(self):
        self.assertEqual(factcheck.parse_144(F144), ("Zeta Fund SPC", "May be deemed affiliate", 1500000.0))

    def test_planned_sales_line(self):
        fs = [("144", "2026-12-05", "0001-26-1", "xsl/primary_doc.xml"), ("4", "2026-12-05", "0001-26-2", "f.xml"),
              ("144", "2026-12-04", "0001-26-3", "primary_doc.xml")]
        with mock.patch.object(factcheck, "ON", True), \
                mock.patch.object(factcheck, "_sec", lambda url, timeout=15: F144.encode()):
            ps = factcheck.planned_sales(7, fs)
        self.assertEqual((ps["usd"], ps["n"]), (3_000_000.0, 2))
        line = factcheck.planned_sales_line(ps)
        self.assertIn("Planned SALES filed in the last 2 weeks (Form 144): $3.0M — Zeta Fund Spc $3.0M", line)

    def test_fund_family_grouped(self):
        ps = {"usd": 5e6, "n": 3, "read": 3, "sellers": {"Kapa Fund A": 3e6, "Kapa Fund B": 1e6, "Roe Rick": 1e6}}
        self.assertIn("Kapa (2 accounts) $4.0M, Roe Rick $1.0M", factcheck.planned_sales_line(ps))

    def test_planned_sales_off_or_failing_is_silent(self):
        self.assertIsNone(factcheck.planned_sales(7, []))              # ON is False in tests (no SEC contact)
        with mock.patch.object(factcheck, "ON", True), mock.patch.object(factcheck, "recent_filings",
                                                                          side_effect=OSError):
            self.assertIsNone(factcheck.planned_sales(7))
        self.assertEqual(factcheck.planned_sales_line(None), "")

    def test_against_move(self):
        with mock.patch.object(factcheck, "ON", True), \
                mock.patch.object(factcheck, "prices", lambda tk: {"day_pct": -12.0, "now": 1, "closes": []}):
            self.assertIn("called UP, but the stock is already -12% today", factcheck.against_move("ZNTX", "up"))
            self.assertEqual(factcheck.against_move("ZNTX", "down"), "")
            self.assertEqual(factcheck.against_move("ZNTX", "neutral"), "")
        with mock.patch.object(factcheck, "ON", True), \
                mock.patch.object(factcheck, "prices", lambda tk: {"day_pct": -3.0, "now": 1, "closes": []}):
            self.assertEqual(factcheck.against_move("ZNTX", "up"), "")

    def test_latest_price_sees_after_hours_crash(self):
        # close $2.97 at 21:00 UTC, after-hours bars down to $0.46 (IVA, Dec 8)
        chart = {"chart": {"result": [{
            "meta": {"regularMarketPrice": 2.97,
                     "currentTradingPeriod": {"regular": {"start": 1796740200, "end": 1796763600}}},
            "timestamp": [1796760000, 1796763600 + 600, 1796763600 + 3600],
            "indicators": {"quote": [{"close": [3.1, 0.6, 0.46]}]}}]}}
        with mock.patch.object(factcheck, "_yahoo", lambda url, timeout=10: json.dumps(chart).encode()):
            lt = factcheck.latest("ZNTX")
        self.assertEqual(lt["price"], 0.46)
        self.assertEqual(lt["session"], "after-hours")
        self.assertEqual(lt["change_vs_last_regular_close_pct"], -84.5)
        chart["chart"]["result"][0]["timestamp"] = [1796740200 - 900, 1796740200 - 600]
        chart["chart"]["result"][0]["indicators"]["quote"][0]["close"] = [3.0, 3.2]
        with mock.patch.object(factcheck, "_yahoo", lambda url, timeout=10: json.dumps(chart).encode()):
            self.assertEqual(factcheck.latest("ZNTX")["session"], "pre-market")
        with mock.patch.object(factcheck, "_yahoo", side_effect=OSError):
            self.assertIsNone(factcheck.latest("ZNTX"))

    def test_facts_include_latest_price(self):
        with mock.patch.object(factcheck, "prices", lambda tk: {"day_pct": -11.6, "now": 2.97, "closes": []}), \
                mock.patch.object(factcheck, "latest", lambda tk: {"price": 0.46, "session": "after-hours"}), \
                mock.patch.object(factcheck, "cik_for", lambda tk: None), \
                mock.patch.object(factcheck, "headlines", lambda tk: []):
            f = factcheck.facts("ZNTX")
        self.assertEqual(f["latest_price_incl_premarket_afterhours"]["price"], 0.46)
        self.assertIn("after-hours", factcheck.SYSTEM)
        self.assertIn("outside that window", factcheck.SYSTEM)

    def test_others_sold_line_in_insider_post(self):
        rows = [["2026-12-05", "Smith John", "CEO", 400000, False, "a1", 1000],
                ["2026-12-06", "Doe Jane", "Director", 300000, False, "a2", 900]]
        text, _ = insiders.message("ZNTX", "Zentrox", 2, 700000, rows,
                                   sold={"Roe Rick": 2_500_000, "Small Sam": 20_000})
        self.assertIn("🔍 Other insiders SOLD $2.5M in the same 2 weeks: Roe Rick $2.5M", text)
        self.assertNotIn("Small Sam", text)


class AIReview(unittest.TestCase):
    def setUp(self):
        factcheck._ai_day.update(d="", n=0, seen=set())

    def test_only_loud_ticker_alerts_once_a_day(self):
        with mock.patch.object(factcheck, "ON", True):
            self.assertTrue(factcheck.wants_review("👥🚨 <b>$ZNTX</b> INSIDER CLUSTER BUY\nx", "ZNTX"))
            self.assertFalse(factcheck.wants_review("👥🚨 <b>$ZNTX</b> INSIDER CLUSTER BUY\ny", "ZNTX"))  # same
            self.assertFalse(factcheck.wants_review("📰 <b>$ZNTX</b> quiet news", "ZNTX"))
            self.assertFalse(factcheck.wants_review("🚨 server down", None))
            with mock.patch.object(factcheck, "AI_MAX_DAY", 1):
                self.assertFalse(factcheck.wants_review("🚨 <b>$AAA</b> big", "AAA"))   # cap reached
        self.assertFalse(factcheck.wants_review("🚨 <b>$BBB</b> big", "BBB"))           # off without SEC contact

    def test_review_line(self):
        self.assertIn("⚠️ Director sold $18.6M", factcheck.review_line({"verdict": "warn",
                                                                       "warning": "Director sold $18.6M"}))
        self.assertIn("✅", factcheck.review_line({"verdict": "ok", "warning": ""}))
        self.assertIn("✅", factcheck.review_line({"verdict": "warn", "warning": "  "}))   # no named fact = no warning
        self.assertEqual(factcheck.review_line(None), "")
        self.assertIn("&lt;b&gt;", factcheck.review_line({"verdict": "warn", "warning": "<b>x"}))

    def test_review_sends_facts_to_judge_model(self):
        seen = {}

        def fake_call(client, kind, kwargs):
            seen.update(kind=kind, content=kwargs["messages"][0]["content"])
            return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(
                type="text", text=json.dumps({"verdict": "warn", "warning": "Director sold $18.6M the same week"}))])
        import impact
        with mock.patch.object(impact, "ai_enabled", lambda: True), mock.patch.object(impact, "call", fake_call), \
                mock.patch.object(factcheck, "_client", lambda: None), \
                mock.patch.object(factcheck, "facts", lambda tk: {"ticker": tk, "insider": {"X": {"sold_usd": 1}}}):
            line = factcheck.review("👥🚨 <b>$ZNTX</b> INSIDER CLUSTER BUY", "ZNTX")
        self.assertEqual(seen["kind"], "judge")
        self.assertIn("INSIDER CLUSTER BUY", seen["content"])
        self.assertIn('"sold_usd": 1', seen["content"])
        self.assertIn("⚠️ Director sold $18.6M", line)

    def test_review_failure_is_silent(self):
        with mock.patch.object(factcheck, "facts", side_effect=OSError):
            self.assertEqual(factcheck.review("🚨 <b>$ZNTX</b> x", "ZNTX"), "")

    def test_bot_replies_to_the_alert(self):
        import bot
        sent = []

        def fake_call(method, params, chat=None):
            sent.append(params)
            bot._tl.msg_id = 555
            return True
        with mock.patch.object(bot, "telegram_call", fake_call), \
                mock.patch.object(factcheck, "wants_review", lambda text, tk: tk == "ZNTX"), \
                mock.patch.object(factcheck, "review_later", lambda text, tk, reply: reply("🔍 Fact-check (AI): ✅ x")):
            bot.send_telegram("👥🚨 <b>$ZNTX</b> INSIDER CLUSTER BUY\nline")
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[1]["reply_to_message_id"], 555)
        self.assertEqual(sent[1]["disable_notification"], "true")


class TrackLines(unittest.TestCase):
    def calls(self, n, src, r, d="up", m=2, r3=None):
        return [{"t": i, "tk": "AAA", "src": src, "by": "rules", "d": d, "c": "high", "p0": 10, "r": r, "m": m,
                 **({"r3": r3} if r3 is not None else {})} for i in range(n)]

    def test_source_line_uses_fair_scores_and_3rd_close(self):
        st = {"p": self.calls(20, "insider", 1.0, r3=-2.0) + self.calls(20, "insider", 1.0, r3=3.0)
              + self.calls(50, "insider", 9.0, m=None)}                       # old-way scores ignored
        x = learn.source_line("insider", st)
        self.assertIn("The bot's last 40 insider-cluster posts: went the called way in 50% by the 3rd close", x)
        self.assertIn("average +0.5%", x)

    def test_source_line_hidden_when_few(self):
        self.assertEqual(learn.source_line("insider", {"p": self.calls(29, "insider", 1.0)}), "")

    def test_track_line_ignores_unfair_scores(self):
        st = {"p": [dict(p, by="ai", c="medium") for p in self.calls(40, "news", 2.0, m=None)]}
        self.assertEqual(learn.track_line("news", ("up", "medium", "x", "ai"), st), "")


if __name__ == "__main__":
    unittest.main()


class BiggerPicture(unittest.TestCase):
    RUN = {"first": "2026-11-18", "owners": {"A": 848_000, "B": 650_000, "C": 540_000, "D": 110_000, "E": 1},
           "usd": 2_148_001}

    def test_run_line(self):
        line = factcheck.run_line(self.RUN, 967_000, "2026-11-30")
        self.assertIn("4 insiders bought $2.1M since Nov 18", line)
        self.assertEqual(factcheck.run_line(self.RUN, 2_000_000, "2026-11-30"), "")   # not clearly bigger
        self.assertEqual(factcheck.run_line(self.RUN, 967_000, "2026-11-18"), "")     # no earlier start
        self.assertEqual(factcheck.run_line(None, 967_000, "2026-11-30"), "")

    def test_buying_run_from_form4s(self):
        fs = [("4", "2026-12-08", "a1", "x.xml"), ("8-K", "2026-12-03", "a2", "y.htm"), ("4", "2026-11-20", "a3", "z")]
        parsed = {"a1": {"owner": "Shiiba", "officer_or_director": True, "buys": [("2026-12-07", 100, 4.0)]},
                  "a3": {"owner": "Eu", "officer_or_director": True, "buys": [("2026-11-18", 1000, 3.83),
                                                                            ("2026-11-19", 10, 0.5)]}}
        factcheck._cache.clear()
        with mock.patch.object(factcheck, "ON", True), mock.patch.object(factcheck, "recent_filings", lambda c, d: fs), \
                mock.patch.object(insiders, "filing_xml", lambda cik, acc: acc), \
                mock.patch.object(insiders, "parse_form4", lambda acc: parsed[acc]):
            r = factcheck.buying_run(7)
        self.assertEqual(r["first"], "2026-11-18")
        self.assertEqual(r["usd"], 400 + 3830)

    def test_eightk(self):
        sub = {"form": ["4", "8-K", "8-K"], "filingDate": ["2099-12-08", "2099-12-03", "2099-11-25"],
               "items": ["", "1.01,3.02,3.03,7.01,8.01,9.01", "5.02,7.01,9.01"]}
        factcheck._cache.clear()
        with mock.patch.object(factcheck, "ON", True), mock.patch.object(factcheck, "_subs", lambda c: sub):
            k8 = factcheck.recent_8k(7)
        line = factcheck.eightk_line(k8)
        self.assertIn("Dec 03 new agreement, new shares issued (unregistered), shareholder rights changed", line)
        self.assertIn("Nov 25 officer/director change", line)
        self.assertEqual(factcheck.eightk_line([("2099-12-01", ["7.01", "9.01"])]), "")
