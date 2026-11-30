import unittest
from datetime import date
from unittest import mock

import buyout
import catalysts
import context

DAY = date(2026, 11, 27)


class Pushed(unittest.TestCase):
    def state(self):
        ev = {}
        for t, n, d in (("VRTX", "VERTEX PHARMACEUTICALS INC / MA", "2026-11-30"),
                        ("VRTX", "VERTEX PHARMACEUTICALS INC / MA", "2026-12-20"),
                        ("VERA", "Vera Therapeutics", "2026-12-15")):
            ev[f"{t}:{d}"] = {"t": t, "name": n, "date": d}
        return {"_fdacal": {"ev": ev, "docs": []}}

    def test_marks_nearest_only(self):
        for h in ("Vertex Stocks Fall 7.06% as FDA Pushes Kidney Drug Decision to 2027",
                  "Vertex gets PDUFA extension for povetacicept"):
            st = self.state()
            self.assertTrue(catalysts.mark_missed(st, "VRTX", h, DAY), h)
            self.assertEqual(list(st["_fdacal"]["missed"]), ["VRTX:2026-11-30"])
            self.assertFalse(catalysts.mark_missed(st, "VRTX", h, DAY))      # never moves on to Dec 20
            self.assertEqual(list(st["_fdacal"]["missed"]), ["VRTX:2026-11-30"])

    def test_not_marked(self):
        for t, h in (("VERA", "Vera Therapeutics Is the Real Winner as FDA Pushes Vertex Decision to 2027"),
                     ("VERA", "Vera jumps as FDA pushes Vertex decision to 2027"),
                     ("VRTX", "Could FDA push Vertex decision? If FDA pushes the decision to 2027"),
                     ("VRTX", "FDA pushes kidney drug decision to 2027"),
                     ("VRTX", "Vertex falls after FDA delays decision")):
            self.assertFalse(catalysts.mark_missed(self.state(), t, h, DAY), h)


class Wen(unittest.TestCase):
    def test_names(self):
        for n in ("The Wendy's Company", "Wendy\u2019s Co", "Wendy's Co"):
            for h in ("JELD-WEN stock completes USD 834.2 million debt refinancing",
                      "Wendy Staudt - President CEO, Axxiome North America (2023)"):
                self.assertFalse(buyout.in_title(h, "WEN", n), h)
                self.assertFalse(buyout.major(h, "WEN", n), h)
            for h in ("Wendy's bids nearly $52 million for 163 restaurants", "Wendy\u2019s names new CEO",
                      "Wendys explores sale", "Fast food: Wendy's CEO leaves", "WEN stock plunges 15%",
                      "$WEN buyout talk", "Wendy's (NYSE:WEN) acquires sites"):
                self.assertTrue(buyout.in_title(h, "WEN", n), h)
        self.assertFalse(buyout.mentions("JELD-WEN refinancing", "WEN", "The Wendy's Company"))
        self.assertTrue(buyout.in_title("Omnicom Group names CEO", "OMC", "Omnicom Group Inc."))


class Finra(unittest.TestCase):
    def test_no_holiday_fetch(self):
        asked = []

        class D(date):
            @classmethod
            def today(cls):
                return cls(2026, 11, 30)
        with mock.patch.object(context, "date", D), \
                mock.patch.object(context, "_finra", lambda d: asked.append(d.isoformat()) or {"X": 0.5}), \
                mock.patch.object(context, "_c", {}):
            self.assertEqual(context.short_ratio("X", days=3), 0.5)
        self.assertEqual(asked, ["2026-11-27", "2026-11-25", "2026-11-24"])


if __name__ == "__main__":
    unittest.main()
