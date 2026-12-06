"""2026-12-06: 23/5 trading — overnight trades (20:00-04:00 New York) alert only on big moves; no volume checks."""
import unittest
from unittest import mock

import bot
from tests.helpers import ny


def chart(ts, close, reg_price=10.0, prev=9.0):
    return {"chart": {"result": [{"meta": {"regularMarketPrice": reg_price, "chartPreviousClose": prev,
                                           "currentTradingPeriod": {}},
                                  "timestamp": [ts], "indicators": {"quote": [{"close": [close]}]}}]}}


class Overnight(unittest.TestCase):
    def test_is_overnight(self):
        self.assertTrue(bot.is_overnight(ny(2026, 12, 6, 21, 5)))    # Sunday night
        self.assertTrue(bot.is_overnight(ny(2026, 12, 8, 2, 0)))     # Tuesday 02:00
        self.assertTrue(bot.is_overnight(ny(2026, 12, 8, 20, 30)))   # Tuesday after 20:00
        self.assertFalse(bot.is_overnight(ny(2026, 12, 8, 4, 0)))    # pre-market
        self.assertFalse(bot.is_overnight(ny(2026, 12, 8, 19, 59)))  # after-hours

    def test_fetch_price_labels_overnight_vs_last_close(self):
        with mock.patch.object(bot, "http_get_json", lambda url: chart(ny(2026, 12, 8, 1, 0), 11.0)):
            price, prev, session = bot.fetch_price("ZNTX")
        self.assertEqual((price, prev, session), (11.0, 10.0, "overnight"))

    def test_after_hours_bar_seen_at_night_is_not_overnight(self):
        with mock.patch.object(bot, "http_get_json", lambda url: chart(ny(2026, 12, 8, 19, 55), 11.0)):
            self.assertNotEqual(bot.fetch_price("ZNTX")[2], "overnight")

    def _check(self, price, session="overnight"):
        sent, vol = [], mock.Mock(**{"check.return_value": False})
        st = {"ZNTX": {"ref": 10.0, "ref_time": "2026-12-08T00:00:00+00:00"}}
        with mock.patch.object(bot, "fetch_price", lambda t: (price, 10.0, session)), \
                mock.patch.object(bot, "send_telegram", lambda m, *a, **k: sent.append(m) or True), \
                mock.patch.dict(bot.THRESHOLDS, {"ZNTX": 0.03}), \
                mock.patch.object(bot, "catalysts", None), mock.patch.object(bot, "context", None), \
                mock.patch.object(bot, "options", None), mock.patch.object(bot, "scoreboard", None), \
                mock.patch.object(bot.extras, "related", lambda t: []), \
                mock.patch.dict(bot.LAST_CHART, {"ZNTX": {}}):
            bot.check("ZNTX", st, {}, volume=vol)
        return sent, vol, st

    def test_small_overnight_move_is_quiet(self):
        sent, vol, st = self._check(10.4)            # +4% with a 3% step: under 2x
        self.assertEqual(sent, [])
        vol.check.assert_not_called()
        self.assertEqual(st["ZNTX"]["ref"], 10.0)    # reference stays

    def test_big_overnight_move_alerts_with_moon_label(self):
        sent, _, st = self._check(10.7)              # +7% >= 2 x 3%
        self.assertEqual(len(sent), 1)
        self.assertIn("🌙 overnight", sent[0])
        self.assertEqual(st["ZNTX"]["ref"], 10.7)

    def test_regular_session_unchanged(self):
        sent, vol, _ = self._check(10.4, "after-hours")
        self.assertEqual(len(sent), 1)
        vol.check.assert_called_once()


if __name__ == "__main__":
    unittest.main()
