import json
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

import alpaca
import movers


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


class Window(unittest.TestCase):
    def test_previous_close(self):
        for day, want in ((date(2026, 11, 24), utc(2026, 11, 23, 21)),    # normal day
                          (date(2026, 11, 23), utc(2026, 11, 20, 21)),    # Monday: Friday's close
                          (date(2026, 11, 27), utc(2026, 11, 25, 21)),    # after Thanksgiving: Wednesday's close
                          (date(2026, 11, 30), utc(2026, 11, 27, 18)),    # after the half day: 13:00 New York
                          (date(2026, 7, 14), utc(2026, 7, 13, 20))):     # summer time
            self.assertEqual(movers.prev_close_utc(day), want, day)


class Heads(unittest.TestCase):
    def test_first_headline_kept(self):
        h = [(i, f"Real headline {i}", "x", "") for i in range(40)]
        out = movers.pick_heads(h)
        self.assertEqual((len(out), out[0], out[-1]), (16, h[0], h[-1]))

    def test_list_headlines_dropped_first(self):
        h = [(0, "Company wins approval", "x", "")] + [(i, "Top midday gainers", "x", "") for i in range(1, 30)]
        self.assertEqual(movers.pick_heads(h), h[:1])
        self.assertEqual(movers.pick_heads(h[:5]), h[:5])
        self.assertEqual(len(movers.pick_heads(h[1:])), 16)   # nothing else: keep some

    def test_extra_merged_once(self):
        it = {"title": "Acme wins approval", "symbols": ["ACME"], "date": utc(2026, 11, 24, 12), "source": "B", "link": ""}
        with mock.patch.object(movers, "_get", side_effect=OSError), mock.patch.object(movers.alpaca, "ON", True), \
                mock.patch.object(movers.alpaca, "recent", return_value=[it]):
            self.assertEqual(len(movers.headlines("ACME", utc(2026, 11, 23), [it])), 1)

    def test_headlines_keeps_the_first(self):
        its = [{"title": f"Acme story number {i}", "symbols": ["ACME"], "date": utc(2026, 11, 24, 12, i), "source": "B",
                "link": ""} for i in range(30)]
        with mock.patch.object(movers, "_get", side_effect=OSError), mock.patch.object(movers.alpaca, "ON", True), \
                mock.patch.object(movers.alpaca, "recent", return_value=[]):
            out = movers.headlines("ACME", utc(2026, 11, 23), its)
        self.assertEqual((len(out), out[0][1]), (16, "Acme story number 0"))

    def test_lookup_failure_is_harmless(self):
        with mock.patch.object(movers.alpaca, "ON", True), \
                mock.patch.object(movers.alpaca, "for_symbols", side_effect=OSError):
            self.assertEqual(movers.bz_by_symbol(["A"], utc(2026, 11, 23)), {})


class Lookup(unittest.TestCase):
    def test_pages_and_limits(self):
        n = {"id": 1, "headline": "H", "created_at": "2026-11-24T12:00:00Z", "symbols": ["A"]}
        with mock.patch.object(alpaca, "ON", True), \
                mock.patch.object(alpaca, "_get", return_value={"news": [n], "next_page_token": "t"}) as g:
            self.assertEqual(len(alpaca.for_symbols(["A", "B"], utc(2026, 11, 23, 21))), 4)
        self.assertEqual(g.call_count, 4)   # never endless
        self.assertEqual(g.call_args_list[0][0][0]["start"], "2026-11-23T21:00:00Z")
        with mock.patch.object(alpaca, "ON", True), mock.patch.object(alpaca, "_get") as g:
            self.assertEqual(alpaca.for_symbols([], utc(2026, 11, 23)), [])
            g.assert_not_called()


class PreMarket(unittest.TestCase):
    NOW = datetime(2026, 11, 27, 8, 0, tzinfo=movers.NY)

    def test_stale_period_replaced(self):
        old = {"start": int(datetime(2026, 11, 25, 4, tzinfo=movers.NY).timestamp()), "end": 1}
        for meta in ({"currentTradingPeriod": {"pre": old}}, {}):
            w = movers.pre_window(meta, self.NOW)
            self.assertEqual(datetime.fromtimestamp(w["start"], movers.NY).strftime("%d %H:%M"), "27 04:00")
            self.assertEqual(datetime.fromtimestamp(w["end"], movers.NY).strftime("%d %H:%M"), "27 09:30")

    def test_todays_period_kept(self):
        p = {"start": int((self.NOW - timedelta(hours=4)).timestamp()), "end": int(self.NOW.timestamp()) + 5400}
        self.assertEqual(movers.pre_window({"currentTradingPeriod": {"pre": p}}, self.NOW), p)

    def test_retry_then_give_up(self):
        w = movers.MoversWatch(mock.Mock())
        mv = {"pre_day": "2026-11-27"}
        res = {"day": "2026-11-27", "up": [], "down": [], "checked": 3311}
        for _ in range(movers.PRE_TRIES - 1):
            mv["pre_day"] = "2026-11-27"
            w._finish_pre(mv, res, {})
            self.assertEqual(mv["pre_day"], "")
            self.assertGreater(mv["pre_next"], time.time() + 600)
        mv["pre_day"] = "2026-11-27"
        w._finish_pre(mv, res, {})
        self.assertEqual(mv["pre_day"], "2026-11-27")
        w.send.assert_not_called()


class Prompt(unittest.TestCase):
    def test_market_sent(self):
        msg = mock.Mock(stop_reason="end_turn", content=[mock.Mock(type="text", text='{"items": []}')])
        c = mock.Mock()
        c.messages.create.return_value = c.beta.messages.create.return_value = msg
        with mock.patch.object(movers, "_client", c), mock.patch.dict("sys.modules", {"anthropic": mock.Mock()}):
            movers.explain([{"s": "A", "name": "Acme", "pct": 20.0}], 2.7)
        call = c.messages.create.call_args or c.beta.messages.create.call_args
        body = json.loads(call[1]["messages"][0]["content"].split("\n", 1)[1])
        self.assertEqual((body["market_median_pct"], body["stocks"][0]["ticker"]), (2.7, "A"))


if __name__ == "__main__":
    unittest.main()
