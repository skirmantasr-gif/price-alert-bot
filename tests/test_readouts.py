import json
import unittest
from datetime import date, datetime, timedelta, timezone

import readouts as R

DAY = date(2026, 11, 30)
SMMT = ("• Enrollment in both the squamous and non-squamous NSCLC cohorts of the global HARMONi-3 study is complete. "
        "The number of PFS events needed in the squamous cohort for the primary analysis is expected to be reached in "
        "the fourth quarter of 2026, and a planned early interim analysis for OS is expected to take place in "
        "conjunction with the primary PFS analysis. An interim analysis for OS independent of PFS is planned for the "
        "first half of 2027. ")
SENT = ("The number of PFS events needed in the squamous cohort for the primary analysis is expected to be reached in "
        "the fourth quarter of 2026")


def ev(**k):
    e = {"t": "SMMT", "name": "Summit Therapeutics Inc.", "filed": "2026-11-04", "drug": "ivonescimab",
         "disease": "squamous NSCLC", "trial": "HARMONi-3", "phase": "3", "when": "fourth quarter of 2026",
         "a": "2026-10-01", "b": "2026-12-31", "pivotal": True, "lead": True, "rival": "Keytruda"}
    return {**e, **k}


def ai(**k):
    return {**{"drug": "ivonescimab", "disease": "squamous NSCLC", "trial": "HARMONi-3", "phase": "3", "pivotal": True,
               "lead": True, "rival": "Keytruda", "same_as": "", "when_quote": "fourth quarter of 2026", "sentence": SENT}, **k}


class Window(unittest.TestCase):
    def test_words(self):
        f = date(2026, 11, 4)
        for txt, a, b in (("the fourth quarter of 2026", "2026-10-01", "2026-12-31"), ("Q1 2027", "2027-01-01", "2027-03-31"),
                          ("1Q27", "2027-01-01", "2027-03-31"), ("first half of 2027", "2027-01-01", "2027-06-30"),
                          ("2H 2027", "2027-07-01", "2027-12-31"), ("H1 2027", "2027-01-01", "2027-06-30"),
                          ("December 2026", "2026-12-01", "2026-12-31"), ("mid-December 2026", "2026-12-10", "2026-12-20"),
                          ("late January 2027", "2027-01-20", "2027-01-31"),
                          ("by year-end 2026", "2026-10-01", "2026-12-31"), ("the end of 2026", "2026-10-01", "2026-12-31"),
                          ("mid-2027", "2027-05-01", "2027-08-31"), ("early 2027", "2027-01-01", "2027-04-30"),
                          ("January 8, 2027", "2027-01-08", "2027-01-08"), ("by the end of this year", "2026-11-04", "2026-12-31"),
                          ("later this year", "2026-11-04", "2026-12-31"), ("2027", "2027-01-01", "2027-12-31"),
                          ("fourth quarter of 2026 or first quarter of 2027", "2026-10-01", "2027-03-31"),
                          ("fourth calendar quarter of 2026", None, None)):
            w = R.parse_window(txt, f)
            if a is None:
                continue
            self.assertIsNotNone(w, txt)
            self.assertEqual((w[0].isoformat(), w[1].isoformat()), (a, b), txt)

    def test_none(self):
        for txt in ("soon", "", "third quarter of 2026", "in due course"):
            self.assertIsNone(R.parse_window(txt, date(2026, 11, 4)), txt)


class Reading(unittest.TestCase):
    def test_passages(self):
        self.assertIn("fourth quarter of 2026", R.passages("Intro text here. " + SMMT + "Cash was fine."))
        self.assertEqual(R.passages("We sell shoes. Sales rose in the fourth quarter of 2025."), "")

    def test_verified(self):
        f = date(2026, 11, 4)
        ok, cash = R.verified({"events": [ai()], "cash_quote": "$629.8 million"}, SMMT + "cash of $629.8 million", f)
        self.assertEqual((ok[0]["a"], ok[0]["b"], cash), ("2026-10-01", "2026-12-31", 629.8e6))
        for bad in (ai(when_quote="first quarter of 2027"),                 # words not in the filing
                    ai(sentence="Topline results are expected in the fourth quarter of 2026"),   # invented sentence
                    ai(when_quote="soon"), ai(drug="unnamed")):
            self.assertEqual(R.verified({"events": [bad], "cash_quote": ""}, SMMT, f)[0], [], bad)
        self.assertIsNone(R.verified({"events": [], "cash_quote": "$900 million"}, SMMT, f)[1])
        # the time must stand near the sentence, not at the other end of the filing
        far = SENT.replace("fourth quarter of 2026", "second quarter of 2027")
        self.assertEqual(R.verified({"events": [ai(sentence=far)], "cash_quote": ""},
                                    "due in the fourth quarter of 2026." + " x" * 900 + far, f)[0], [])


class Picking(unittest.TestCase):
    def test_similar(self):
        self.assertTrue(R.similar(ev(), DAY))
        self.assertTrue(R.similar(ev(a="2027-01-01", b="2027-03-31"), DAY))
        self.assertTrue(R.similar(ev(phase="2", pivotal=False), DAY))
        for e in (ev(a="2027-01-01", b="2027-06-30"), ev(a="2026-01-01", b="2026-12-31"), ev(out="2026-11-30"),
                  ev(phase="2", pivotal=False, lead=False), ev(a="2026-07-01", b="2026-09-30")):
            self.assertFalse(R.similar(e, DAY), e)
        self.assertFalse(R.watched(ev(a="2027-01-01", b="2027-03-31"), DAY))
        self.assertTrue(R.watched(ev(), DAY))

    def test_size_and_stars(self):
        self.assertTrue(R.size_ok({"cap": 4e9}))
        for x in ({}, {"cap": None}, {"cap": 50e6}, {"cap": 130e9}):
            self.assertFalse(R.size_ok(x))
        self.assertEqual(len(R.stars(ev(), {"px": 10.6, "hi": 29.2, "cap": 4.2e9, "cash": 2.57e9})), 4)
        self.assertEqual(R.stars(ev(rival="", lead=False), {}), [])


class Results(unittest.TestCase):
    N = R.names_of("SMMT", [ev()])

    def test_headlines(self):
        for h in ("Summit Therapeutics surges 88% as lung cancer drug beats Merck's Keytruda in late-stage trial",
                  "Ivonescimab Plus Chemo Demonstrates Statistically Significant & Clinically Meaningful PFS Improvement",
                  "Summit's phase 3 trial fails to meet primary endpoint"):
            self.assertTrue(R.is_result(h, self.N), h)
        for h in ("Summit to present phase 3 trial results at conference", "Summit reports third quarter results, trial on track",
                  "Will Summit's phase 3 trial be positive?", "Rival Akebia's phase 3 trial met its endpoint",
                  "Summit completes enrollment in phase 3 trial", "Summit price target raised after positive trial"):
            self.assertFalse(R.is_result(h, self.N), h)

    def test_moves(self):
        now = 1_000_000
        per = {"pre": {"start": now - 9000, "end": now - 3600}, "regular": {"start": now - 3600, "end": now + 9},
               "post": {"start": now + 9, "end": now + 99}}

        def row(s, t, px):
            return {"symbol": s, "response": [{"meta": {"previousClose": 10, "regularMarketPrice": px, "currentTradingPeriod": per},
                                               "timestamp": [t - 300, t], "indicators": {"quote": [{"close": [10, px]}]}}]}
        got = R.moves(["A", "B", "C"], get=lambda u: json.dumps({"spark": {"result": [
            row("A", now - 60, 18.8), row("B", now - 5000, 20), {"symbol": "C", "response": [{}]}]}}).encode(), now=now)
        self.assertEqual(list(got), ["A"])
        self.assertAlmostEqual(got["A"][0], 0.88)
        self.assertEqual(got["A"][2], "regular")


class Flow(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.w = R.Readouts(lambda text, silent=None: self.sent.append((text, silent)) or True, ["IMRX"],
                            enrich=lambda t: {"px": 150.0, "hi": 160.0, "cap": 4e9})
        self.w._bg = lambda *a: False
        self.st = {"_readouts": {"ev": {"r1": ev()}, "x": {"SMMT": {"px": 10.6, "hi": 29.2, "cap": 4e9, "at": "2026-11-30"}},
                                 "n": 1, "lv": R.LIST_V, "brief": "2026-12-30", "fix": 2, "scanned": "2026-11-30", "enriched": "2026-11-30", "settled": "2026-11-30"}}
        self.now = datetime(2026, 11, 30, 21, 0)

    def r(self):
        return self.st["_readouts"]

    def test_first_list_then_weekly(self):
        self.w.check(self.st, self.now)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("SMMT", self.sent[0][0])
        self.assertTrue(self.sent[0][1])                     # quiet
        self.assertEqual(self.r()["ev"]["r1"]["px0"], 10.6)
        self.w.check(self.st, self.now)
        self.assertEqual(len(self.sent), 1)
        self.w.check(self.st, datetime(2026, 12, 7, 8, 30))
        self.assertEqual(len(self.sent), 1)
        self.w.check(self.st, datetime(2026, 12, 7, 8, 45))
        self.assertEqual(len(self.sent), 2)

    def test_list_waits_for_sizes(self):
        self.r()["x"] = {}
        self.w.check(self.st, self.now)
        self.assertEqual(self.sent, [])

    def listed(self):
        self.r().update(listed_once=True, week="2026-W49")

    def filing(self, evs, outs=(), filed="2026-11-29"):
        self.w.q.put(("filing", ["d"], "SMMT", "Summit Therapeutics Inc.", filed, evs, None, list(outs)))

    def base(self, **k):
        return {**{x: ev()[x] for x in ev() if x not in ("t", "name", "filed")}, "same": "r1", **k}

    def test_delay_and_new(self):
        self.listed()
        self.filing([self.base(a="2027-01-01", b="2027-03-31", when="first quarter of 2027"),
                     self.base(same="", trial="HARMONi-9", disease="colorectal", a="2026-12-01", b="2026-12-31", when="December 2026")])
        self.w.check(self.st, self.now)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("DELAYED", self.sent[0][0])
        self.assertIn("\U0001f195", self.sent[0][0])
        self.assertEqual(len(self.r()["ev"]), 2)
        self.filing([self.base(a="2027-01-01", b="2027-03-31", when="first quarter of 2027")])
        self.w.check(self.st, self.now)
        self.assertEqual(len(self.sent), 1)                  # nothing changed: silence

    def test_older_filing_and_out(self):
        self.listed()
        self.filing([self.base(a="2027-01-01", b="2027-03-31")], filed="2026-10-01")
        self.w.check(self.st, self.now)
        self.assertEqual(self.r()["ev"]["r1"]["b"], "2026-12-31")
        self.filing([], outs=["r1", "zz"])
        self.w.check(self.st, self.now)
        self.assertEqual(self.r()["ev"]["r1"]["out"], "2026-11-29")
        self.assertEqual(self.sent, [])

    def test_big_or_tiny_company_stays_quiet(self):
        self.listed()
        self.r()["x"]["SMMT"]["cap"] = 130e9
        self.filing([self.base(a="2027-01-01", b="2027-03-31")])
        self.w.check(self.st, self.now)
        self.assertEqual(self.sent, [])

    def test_shock_once_a_day(self):
        self.listed()
        h = [{"title": "Summit <b>soars", "link": "https://x/y", "date": datetime.now(timezone.utc)}]
        for _ in range(2):
            self.w.q.put(("shock", "SMMT", 0.88, 19.9, "pre-market", h))
            self.w.check(self.st, self.now)
        self.assertEqual(len(self.sent), 1)
        self.assertIs(self.sent[0][1], False)                # loud
        self.assertIn("+88%", self.sent[0][0])
        self.assertIn("&lt;b&gt;soars", self.sent[0][0])
        self.assertNotIn("out", self.r()["ev"]["r1"])        # a jump alone proves nothing

    def test_result_closes_single_event(self):
        self.listed()
        self.w.q.put(("result", "SMMT", {"title": "Summit HARMONi-3 trial met endpoint", "link": "javascript:x"}))
        self.w.check(self.st, self.now)
        self.assertNotIn("javascript", self.sent[0][0])
        self.assertEqual(self.r()["ev"]["r1"]["out"], "2026-11-30")
        self.assertEqual(len(self.r()["rows"]), 1)

    def res(self, title, h=0.1):
        self.w.q.put(("result", "SMMT", {"title": title, "link": "", "date": datetime.now(timezone.utc) - timedelta(hours=h)}))
        self.w.check(self.st, self.now)

    def test_old_result_is_silent(self):
        self.listed()
        self.res("Summit HARMONi-3 trial met its endpoint", 7)
        self.assertIs(self.sent[0][1], True)
        self.assertIn("Published 7h ago", self.sent[0][0])
        self.assertEqual(self.r()["ev"]["r1"]["out"], "2026-11-30")

    def test_fresh_result_rings(self):
        self.listed()
        self.res("Summit HARMONi-3 trial met its endpoint", 0.2)
        self.assertIs(self.sent[0][1], False)

    def test_other_trial_closes_nothing(self):
        self.listed()
        self.res("Summit's STARBORN-1 trial met its endpoint")
        self.assertIn("maybe another trial", self.sent[0][0])
        self.assertNotIn("out", self.r()["ev"]["r1"])
        self.assertEqual(self.r()["rows"], [])

    def test_result_after_jump_same_day(self):
        self.listed()
        self.w.q.put(("shock", "SMMT", 0.2, 12.0, "pre-market", []))
        self.w.check(self.st, self.now)
        self.assertEqual(self.r()["rows"], [])
        for _ in range(3):
            self.res("Ivonescimab trial met its endpoint")
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(len(self.r()["rows"]), 1)
        self.assertEqual(self.r()["ev"]["r1"]["out"], "2026-11-30")

    def test_two_events_one_headline_closes_nothing(self):
        self.listed()
        self.r()["ev"]["r2"] = ev(trial="HARMONi-7", drug="ivonescimab")
        self.res("Ivonescimab trial met its endpoint")
        self.assertEqual(self.r()["rows"], [])
        self.res("Summit HARMONi-7 trial met its endpoint with ivonescimab")
        self.assertNotIn("out", self.r()["ev"]["r1"])

    def test_old_jump_rows_removed(self):
        self.r()["fix"] = None
        self.r()["rows"] = [{"t": "TARA", "kind": "shock", "day": "2026-11-30"}, {"t": "PHAT", "kind": "result", "day": "2026-11-30"}]
        self.w.check(self.st, self.now)
        self.assertEqual([x["t"] for x in self.r()["rows"]], ["PHAT"])

    def test_drug_code_is_not_the_ticker(self):
        h = "100% of Patients Achieved Clinical Success in Interim Analysis of the STARBORN-1 Trial of TARA-002"
        e = ev(t="TARA", name="Protara Therapeutics, Inc.", drug="IV Choline Chloride", trial="THRIVE-3")
        self.assertFalse(R.is_result(h, R.names_of("TARA", [e])))
        self.assertTrue(R.is_result("Protara's THRIVE-3 trial met its endpoint", R.names_of("TARA", [e])))
        self.assertTrue(R.named("Results of KSI-101 trial", "KSI-101"))

    def test_failed_send_is_retried(self):
        self.listed()
        self.w.send = lambda *a: None
        self.w.q.put(("result", "SMMT", {"title": "Summit trial met endpoint", "link": ""}))
        self.w.check(self.st, self.now)
        self.assertEqual(self.r()["told"], {})

    def test_old_events_dropped(self):
        self.listed()
        self.r()["ev"]["r1"].update(a="2026-07-01", b="2026-09-30")
        self.w.check(self.st, self.now)
        self.assertEqual(self.r()["ev"], {})

    def test_state_is_json(self):
        self.w.check(self.st, self.now)
        json.dumps(self.st)


class Brief(unittest.TestCase):
    X = {"cap": 1e9, "px": 5, "at": "2026-11-30"}

    def st(self, evs):
        return {"ev": {str(i): e for i, e in enumerate(evs)}, "x": {e["t"]: dict(self.X) for e in evs}, "rows": []}

    def test_area(self):
        for d, a in (("tumor hyperinsulinism", "endocrine"), ("squamous NSCLC", "cancer"), ("retinitis pigmentosa", "eye"),
                     ("wet AMD", "eye"), ("relapsing multiple sclerosis", "autoimmune"), ("major depressive disorder", "psychiatry"),
                     ("MASH", "gastro"), ("acute ischemic stroke", "neurology"), ("chronic hepatitis delta", "infectious disease"),
                     ("macular edema secondary to inflammation", "eye"), ("cardiovascular disease (MACE)", "heart"),
                     ("something odd", "average"), ("dry eye disease", "eye"), ("psoriatic arthritis", "autoimmune"),
                     ("focal epilepsy", "neurology"), ("emphysema", "respiratory"), ("chronic urticaria", "allergy")):
            self.assertEqual(R.area(d), a, d)

    def test_chance_range(self):
        for a in R.POS:
            p = R.POS[a] * R.UP_GOOD + (1 - R.POS[a]) * R.UP_BAD
            self.assertTrue(0.40 < p < 0.65, a)
        self.assertGreater(R.chance(ev(disease="hemophilia")), R.chance(ev(disease="breast cancer")))

    def test_closest(self):
        dec = {"a": "2026-12-01", "b": "2026-12-31"}
        st = self.st([ev(t="QFOUR", drug="a1"), ev(t="DEC", drug="a2", **dec), ev(t="MID", drug="a3", a="2026-12-10", b="2026-12-20"),
                      ev(t="TWO", drug="a4", phase="2", **dec), ev(t="SIDE", drug="a5", lead=False, **dec),
                      ev(t="DONE", drug="a6", when="Primary completion date in Q4 2026", **dec),
                      ev(t="BIG", drug="a3", **dec), ev(t="DEC", drug="a2", trial="other", a="2027-01-01", b="2027-03-31"),
                      ev(t="OUT", drug="a8", **dec), ev(t="NEXT", drug="a9", a="2027-01-01", b="2027-03-31")])
        st["x"]["BIG"]["cap"] = 6e9
        st["x"]["OUT"]["res"] = ["h", "2026-11-30"]
        self.assertEqual([e["t"] for _, e, _ in R.closest(st, DAY)], ["MID", "DEC", "QFOUR", "NEXT"])
        self.assertEqual(len(R.closest(st, DAY, 2)), 2)

    def test_message(self):
        m = R.brief_message([("1", ev(disease="lung cancer"), self.X)], [], DAY)
        self.assertIn("rise <b>~40%</b> / fall ~60%", m)
        self.assertIn("48% work", m)
        self.assertEqual(R.brief_message([], [], DAY), "")
        self.assertIn("2 results, 1 rose", R.score_line([{"p": .5, "react": .1}, {"p": .4, "react": -.6}, {"p": None, "react": 1}]))

    def test_every_two_days(self):
        sent = []
        w = R.Readouts(lambda m, silent=None: sent.append((m, silent)) or True, enrich=lambda t: {})
        st = {**self.st([ev()]), "listed_once": True}
        days = []
        for d, h in ((30, 21), (30, 22), (1, 9), (2, 8), (2, 9), (3, 9), (4, 9)):
            now = datetime(2026, 11 if d == 30 else 12, d, h, 0)
            st["x"]["SMMT"]["at"] = now.date().isoformat()
            if w._brief(st, now):
                days.append((d, h))
        self.assertEqual(days, [(30, 21), (2, 9), (4, 9)])
        self.assertTrue(all(x[1] is True for x in sent))
        self.assertEqual(st["ev"]["0"]["p"], round(R.chance(ev()), 3))
        st["x"]["SMMT"]["at"] = "2026-12-04"
        self.assertFalse(w._brief(st, datetime(2026, 12, 6, 9)))      # waits for today's prices
        R.Readouts._close(st, "SMMT", "2026-12-07", [("0", st["ev"]["0"])])
        self.assertEqual(st["rows"][0]["p"], st["ev"]["0"]["p"])

class Confidence(unittest.TestCase):
    def test_date(self):
        c = lambda **k: R.conf_date(ev(**k), DAY)[0]
        self.assertEqual(c(a="2026-12-01", b="2026-12-31"), "medium")
        self.assertEqual(c(), "medium")
        self.assertEqual(c(filed="2026-10-01"), "low")
        self.assertEqual(c(filed="2026-08-01", a="2026-12-01", b="2026-12-31"), "low")
        self.assertEqual(c(a="2026-07-01", b="2026-11-20"), "low")
        self.assertEqual(c(a="2027-01-01", b="2027-06-30"), "low")

    def test_rise(self):
        self.assertEqual(R.conf_rise(ev(), {"cap": 1e9}, [])[0], "low")
        self.assertEqual(R.conf_rise(ev(), {"cap": 7e9}, [])[0], "very low")
        self.assertEqual(R.conf_rise(ev(disease="odd"), {"cap": 1e9}, [])[0], "very low")
        good = [{"p": .6, "react": .1}] * 30
        self.assertEqual(R.conf_rise(ev(), {"cap": 1e9}, good)[0], "medium")
        self.assertEqual(R.conf_rise(ev(), {"cap": 1e9}, [{"p": .6, "react": -.1}] * 30)[0], "low")

    def test_alert(self):
        self.assertEqual(R.conf_alert("shock", [])[0], "low")
        self.assertEqual(R.conf_alert("result", [1], "Summit's HARMONi-3 trial met its endpoint")[0], "high")
        self.assertEqual(R.conf_alert("result", [1], "Summit stock soars on HARMONi-3 trial results")[0], "medium")
        self.assertEqual(R.conf_alert("result", [], "Summit trial met its endpoint")[0], "low")

    def test_in_every_message(self):
        x = {"cap": 1e9, "at": "2026-11-30", "px": 5}
        for m in (R.brief_message([("1", ev(), x)], [], DAY), R.list_message([("1", ev(), x)], [], DAY)):
            self.assertIn("My confidence", m)
        for item in (("shock", "SMMT", .3, 9.0, "regular", []), ("result", "SMMT", {"title": "Summit HARMONi-3 trial met endpoint", "link": ""})):
            sent = []
            w = R.Readouts(lambda m, silent=None: sent.append(m) or True)
            w._loud({"ev": {"r1": ev()}, "x": {"SMMT": x}, "told": {}, "rows": []}, DAY, item)
            self.assertIn("My confidence", sent[0])
        sent = []
        w = R.Readouts(lambda m, silent=None: sent.append(m) or True)
        w._announce({"ev": {"r1": ev()}, "x": {"SMMT": x}, "queue": [["new", "r1", "", "", ""]]}, DAY)
        self.assertIn("My confidence", sent[0])


class Scan(unittest.TestCase):
    def test_scan_end_to_end(self):
        doc = ("<p>Summit Reports Results.</p><p>" + SMMT + "</p>").encode()
        hit = {"_id": "0001-26-1:x.htm", "_source": {"display_names": ["Summit Therapeutics Inc.  (SMMT)  (CIK 0001599298)"],
               "ciks": ["0001599298"], "sics": ["2834"], "form": "8-K", "file_type": "EX-99.1", "items": ["2.02"],
               "file_date": "2026-11-04"}}
        other = {"_id": "0002-26-1:y.htm", "_source": {**hit["_source"], "sics": ["7372"]}}

        def sec(u):
            return json.dumps({"hits": {"hits": [hit, other]}}).encode() if "search-index" in u else doc
        asked = []
        real, R.time.sleep = R.time.sleep, lambda s: None
        try:
            w = R.Readouts(None, sec=sec, asker=lambda *a: asked.append(a) or {"events": [ai()], "out": [], "cash_quote": ""})
            w._scan(set(), {}, 5, DAY, 10)
            st = {"ev": {}, "x": {}, "docs": [], "rows": [], "told": {}, "queue": []}
            w._drain(st, DAY)
            self.assertEqual(len(asked), 1)
            self.assertEqual([(e["t"], e["b"]) for e in st["ev"].values()], [("SMMT", "2026-12-31")])
            self.assertEqual(st["scanned"], "2026-11-30")
            w._scan(set(st["docs"]), {}, 5, DAY, 10)          # already read: no second AI call
            self.assertEqual(len(asked), 1)
            w._scan(set(), {}, 5, DAY, 0)                     # no budget left
            self.assertEqual(len(asked), 1)
        finally:
            R.time.sleep = real

    def test_first_list_mistakes(self):
        for tr in ("Phase 2 two-year long-term safety study", "FOS open-label long-term safety extensio",
                   "ARCHER II sub-studies", "SIERRA1 Phase 1b cohort 1"):
            self.assertFalse(R.similar(ev(trial=tr), DAY), tr)
            self.assertFalse(R.watched(ev(trial=tr), DAY), tr)
        for tr in ("Phase 1/2 TRAIL", "ATMOSPHERE pivotal trial", "upLIFT", "X-NOVA2"):
            self.assertTrue(R.similar(ev(trial=tr), DAY), tr)
        self.assertEqual(R.when_text(ev(when="interim analysis of PREVAIL data in the fourth quarter of 20")), "Oct\u2013Dec 2026")
        rows = [("1", ev(t="OUT"), {"cap": 1e9, "res": ["x", "2026-11-30"]}),
                ("2", ev(t="PTWO", phase="2", pivotal=False), {"cap": 1e9, "cash": 9e8}), ("3", ev(t="LATE", rival=""), {"cap": 1e9})]
        m = R.list_message(rows, [], DAY)
        self.assertLess(m.index("$LATE"), m.index("$PTWO"))
        self.assertLess(m.index("$PTWO"), m.index("$OUT"))

    def test_corrected_list_once(self):
        sent = []
        w = R.Readouts(lambda m, silent=None: sent.append(m) or True, enrich=lambda t: {"px": 150.0})
        w._bg = lambda *a: False
        st = {"_readouts": {"ev": {"r1": ev(px0=9.9), "r2": ev(t="OLDX", trial="long-term safety", px0=5)},
                            "x": {"SMMT": {"px": 10.6, "cap": 4e9, "at": "2026-11-30"}}, "listed_once": True, "week": "2026-W49", "brief": "2026-11-30",
                            "scanned": "2026-11-30", "enriched": "2026-11-30", "settled": "2026-11-30"}}
        for _ in range(2):
            w.check(st, datetime(2026, 11, 30, 21, 0))
        self.assertEqual(len(sent), 1)
        self.assertIn("Corrected", sent[0])
        self.assertEqual(st["_readouts"]["ev"]["r1"]["px0"], 9.9)
        self.assertNotIn("px0", st["_readouts"]["ev"]["r2"])

    def test_maybe_already_out(self):
        x = {"cap": 1e9, "res": ["Summit trial met its endpoint", "2026-11-30"]}
        self.assertIn("maybe already out", "".join(R.event_lines(ev(), x, DAY)))
        self.assertNotIn("maybe already out", "".join(R.event_lines(ev(filed="2026-11-30"), x, DAY)))
        w = R.Readouts(None, enrich=lambda t: {"px": 1}, headlines=lambda t: [
            {"title": "Summit trial met its endpoint", "date": datetime.now(timezone.utc), "link": ""}])
        w._enrich({"SMMT": {"summit"}})
        self.assertEqual(w.q.get_nowait()[2]["res"][0], "Summit trial met its endpoint")

    def test_list_message_length_and_tally(self):
        rows = [(str(i), ev(t=f"T{i}"), {"cap": 1e9}) for i in range(60)]
        m = R.list_message(rows, [], DAY)
        self.assertIn("also:", m)
        self.assertEqual(R.list_message([], [], DAY), "")
        t = R.tally([{"px0": 10, "px1": 15, "xbi0": 100, "xbi1": 110}, {"px0": 10, "px1": 2, "xbi0": 100, "xbi1": 110}])
        self.assertIn("2 cases, 1 up", t)
        self.assertIn("-15.0%", t)
        self.assertIn("too few", t)


if __name__ == "__main__":
    unittest.main()
