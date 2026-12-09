"""↩️ Honest scorecard (owner 2026-12-09): 📈/📉 calls scored from the OPEN of the alert day, in the called direction."""
import unittest
from datetime import date, datetime
from unittest import mock

import morning


def chart(rows):
    """rows: [(date, open, close)] → Yahoo-like chart."""
    ts = [datetime(d.year, d.month, d.day, 15, 0, tzinfo=morning.movers.NY).timestamp() for d, _, _ in rows]
    return {"timestamp": ts, "indicators": {"quote": [{"open": [o for _, o, _ in rows], "close": [c for _, _, c in rows]}]}}


class Score(unittest.TestCase):
    def test_line_texts(self):
        self.assertEqual(morning.score_line([("A", "up", 0.10), ("B", "down", 0.02), ("C", "up", -0.06)], (16, 31, -21.4, "Dec 4")),
                         "↩️ Yesterday from the open: 📈📉 calls 2 of 3 right (avg +2.0%) · since Dec 4: 16/31, avg -0.7%")
        self.assertEqual(morning.score_line([], (14, 28, -27.4, "Dec 4")), "↩️ Calls from the open, since Dec 4: 14/28, avg -1.0%")
        self.assertEqual(morning.score_line([], [0, 0]), "")

    def test_scored_from_open_in_direction(self):
        d0, d1 = date(2026, 12, 7), date(2026, 12, 8)
        data = {"UPX": [(d0, 10, 10), (d1, 13, 11.7)],     # gapped +30% before the alert, then −10% after the open
                "DNX": [(d0, 10, 10), (d1, 8, 7.6)],       # called down: −5% after the open = +5% right
                "EIT": [(d0, 10, 10), (d1, 10, 12)]}       # ↕️ either way: not scored
        rows = morning._score_rows([["UPX", "up"], ["DNX", "down"], ["EIT", "either"], "OLD"], d1,
                                   chart_fn=lambda s, *a: chart(data[s]))
        self.assertEqual([(s, l) for s, l, _ in rows], [("UPX", "up"), ("DNX", "down")])
        self.assertAlmostEqual(rows[0][2], -0.10)
        self.assertAlmostEqual(rows[1][2], 0.05)

    def test_tally_seeded_and_updated(self):
        w = morning.MorningWatch.__new__(morning.MorningWatch)
        st, sent = {}, []
        w.held, w.send = set(), lambda m, *a: sent.append(m)
        res = {"day": "2026-12-10", "picks": [{"ticker": "AAA", "reason": "x", "chance": "high", "lean": "up"}],
               "score": [("UPX", "up", -0.10), ("DNX", "down", 0.05)], "n_cands": 1}
        with mock.patch.object(morning, "my_events", lambda *a: []):
            w.finish(st, res, {})
        self.assertEqual(st["tally2"][:2], [15, 30])
        self.assertAlmostEqual(st["tally2"][2], -32.4)
        self.assertEqual(st["last"]["syms"], [["AAA", "up"]])
        self.assertIn("since Dec 4: 15/30", sent[0])
