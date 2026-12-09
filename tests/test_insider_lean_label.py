"""2026-12-09 (owner, SRTS): the post said '↔️ coin flip, lottery-like' but the 🧪 practice buy said 'Expected UP'.
Insider trades now carry the post's own 🔮 verdict."""
import unittest
from unittest import mock

import insiders
import paper
from tests.helpers import data_of, ny, session

TUE = (2026, 11, 3)


class LeanShort(unittest.TestCase):
    def test_matches_the_post(self):
        for n, px in ((2, 2.0), (3, 2.0), (2, 30.0), (3, 30.0)):
            short = insiders.lean_short(n, px).replace("🔮 ", "").split(",")[0]
            self.assertIn(short, insiders.expectation(n, px).replace("<b>", "").replace("</b>", ""), (n, px))

    def test_cases(self):
        self.assertEqual(insiders.lean_short(2, 2.0), "🔮 coin flip, lottery-like")     # SRTS
        self.assertEqual(insiders.lean_short(3, 37.0), "🔮 leans UP, slightly")         # CTRN
        self.assertEqual(insiders.lean_short(2, 30.0), "🔮 no real edge")
        self.assertEqual(insiders.lean_short(2, None), "")

    def test_score_passes_lean_to_learning(self):
        with mock.patch("learn.record") as rec:
            insiders._score({}, "AAA", "high", "2 insiders bought $142k", 2.0, n=2)
        self.assertEqual(rec.call_args.kwargs["extra"], {"n": 2, "lean": "🔮 coin flip, lottery-like"})


class TradeLine(unittest.TestCase):
    def sig(self, **kw):
        return dict({"tk": "AAA", "src": "insider", "d": "up", "c": "high", "p0": 10.0}, **kw)

    def test_order_and_buy_show_the_lean(self):
        st = paper.new_state(ny(*TUE, 6))
        paper.on_signal(st, self.sig(lean="🔮 coin flip, lottery-like"))
        pf = st["pf"]["insider"]
        order = paper._line(pf["log"][-1], "")
        self.assertIn("coin flip, lottery-like", order)
        self.assertNotIn("Expected UP", order)
        pf["pending"]["AAA"]["t"] = ny(*TUE, 7)
        paper.step(st, ny(*TUE, 16, 30), data_of({"AAA": session(TUE, [(10.0, 10.0)] * 78)}))
        buy = [e for e in pf["log"] if e["a"] == "buy"][-1]
        self.assertIn("coin flip, lottery-like", paper._line(buy, ""))
        self.assertNotIn("Expected UP", paper._line(buy, ""))

    def test_old_entries_keep_conf_words(self):
        self.assertIn("Expected UP", paper._line({"a": "buy", "tk": "AAA", "p": 10.0, "src": "insider", "c": "high"}, ""))
        st = paper.new_state(ny(*TUE, 6))
        paper.on_signal(st, self.sig(src="sec"))
        self.assertIn("Expected UP", paper._line(st["pf"]["strong"]["log"][-1], ""))
