"""2026-12-06: ⏰ Extended-hours practice portfolio (Trading 212 trades pre-market / after-hours)."""
import unittest

import paper
from tests.helpers import data_of, ny, session

TUE = (2026, 11, 3)


def sig(tk="AAA", c="medium", p0=10.0):
    return {"tk": tk, "src": "news", "d": "up", "c": c, "p0": p0}


def chart(bars, cur="USD"):
    return {"meta": {"currency": cur, "exchangeTimezoneName": "America/New_York", "currentTradingPeriod": {}},
            "timestamp": [b[0] for b in bars],
            "indicators": {"quote": [{"open": [b[1] for b in bars], "close": [b[2] for b in bars],
                                      "volume": [1000] * len(bars)}]}}


class ExtendedHours(unittest.TestCase):
    def test_parse_chart_keeps_pre_and_after_hours_drops_overnight(self):
        bars = [(ny(*TUE, 2), 9, 9), (ny(*TUE, 7), 10, 10), (ny(*TUE, 10), 11, 11), (ny(*TUE, 17), 12, 12),
                (ny(*TUE, 21), 13, 13)]
        d = paper.parse_chart(chart(bars), ext=True)
        self.assertEqual([b[1] for b in d["bars"]], [10, 11, 12])
        self.assertEqual(d["ext_ts"], {ny(*TUE, 7), ny(*TUE, 17)})
        self.assertEqual(paper.parse_chart(chart(bars))["ext_ts"], set())   # regular data unchanged

    def test_ext_buys_in_pre_market_likely_waits_for_open(self):
        st = paper.new_state(ny(*TUE, 5))
        paper.on_signal(st, sig())
        for pf in st["pf"].values():
            for o in pf["pending"].values():
                o["t"] = ny(*TUE, 6)
        reg = session(TUE, [(10.0, 10.0)] * 78)
        pre = session(TUE, [(9.5, 9.5)] * 12, start=(7, 0))
        data = data_of({"AAA": reg})
        ext = {"AAA": {"bars": pre + reg, "open_end": None, "live": True, "cur": "USD", "dollar_vol": 5e7,
                       "ext_ts": {b[0] for b in pre}}}
        paper.step(st, ny(*TUE, 8), data, lambda tk: ext.get(tk))
        self.assertIn("AAA", st["pf"]["likely"]["pending"])          # regular portfolio: waits for 09:30
        pos = st["pf"]["ext"]["open"]["AAA"]                          # ⏰ bought at 07:00 pre-market
        self.assertEqual(pos["t"], ny(*TUE, 7))
        self.assertAlmostEqual(pos["p0"], 9.5 * (1 + paper.slip(ext["AAA"], 9.5) * paper.EXT_SLIP_X))

    def test_ext_starts_as_copy_of_likely(self):
        st = paper.new_state(ny(*TUE, 5))
        st["pf"].pop("ext")
        st["pf"]["likely"]["cash"] = 77.0
        paper.add_portfolios(st, ny(*TUE, 6))
        self.assertEqual(st["pf"]["ext"]["cash"], 77.0)


if __name__ == "__main__":
    unittest.main()
