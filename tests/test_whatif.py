"""💭 What if… note for the 💼 channel (owner 2026-12-04). Made-up tickers, prices and chat data; no network, no AI."""
import json
import os
import tempfile
import unittest
from datetime import date, datetime
from zoneinfo import ZoneInfo
from unittest import mock

import whatif

ROWS = [(f"2026-{m:02d}-01", 10.0) for m in range(6, 12)] + [("2026-12-01", 8.0), ("2026-12-02", 9.0),
                                                             ("2026-12-03", 9.0)]
PICK = {"ticker": "ZNTX", "take": "The market prices a CRL; approval would be a squeeze.",
        "up": {"trigger": "FDA approves on Dec 12", "low": 40, "high": 80, "odds": 35},
        "down": {"trigger": "Complete response letter", "low": -25, "high": -45, "odds": 50},
        "wildcard": "A partner deal could land before the date."}


class Facts(unittest.TestCase):
    def test_position_facts(self):
        f = whatif.position_facts({"t": "ZNTX", "qty": 100, "cost_usd": 1200}, ROWS)
        self.assertEqual(f["price"], 9.0)
        self.assertEqual(f["vs_buy_pct"], -25.0)
        self.assertEqual(f["value_usd"], 900)
        self.assertEqual(f["move_1d_pct"], 0.0)
        self.assertEqual(f["range_6m"], [8.0, 10.0])

    def test_no_cost(self):
        f = whatif.position_facts({"t": "ZNTX", "qty": 10}, ROWS)
        self.assertIsNone(f["vs_buy_pct"])
        self.assertIsNone(whatif.position_facts({"t": "ZNTX", "qty": 10}, []))

    def test_headlines_last_week_only(self):
        now = 2_000_000_000
        st = {"_news": {"recent": {"ZNTX": [[now - 10 * 86400, "old"], [now - 3600, "fresh"]]}}}
        self.assertEqual(whatif.headlines(st, "ZNTX", now), ["fresh"])

    def test_gather_events_and_skip_failed_price(self):
        h = {"positions": [{"t": "ZNTX", "qty": 100, "cost_usd": 1200}, {"t": "BBB", "qty": 1}]}

        def closes(t):
            if t == "BBB":
                raise OSError
            return ROWS
        with mock.patch.object(whatif.morning, "my_events",
                               lambda st, held, today, full: ["📅 ★ <b>$ZNTX</b> FDA decision Sat Dec 12"]):
            out = whatif.gather(h, {}, date(2026, 12, 4), 2_000_000_000, closes)
        self.assertEqual([f["ticker"] for f in out], ["ZNTX"])
        self.assertEqual(out[0]["events"], ["$ZNTX FDA decision Sat Dec 12"])


class Message(unittest.TestCase):
    def test_message(self):
        facts = [dict(whatif.position_facts({"t": "ZNTX", "qty": 100, "cost_usd": 1200}, ROWS), ticker="ZNTX")]
        text = whatif.message([PICK], facts, date(2026, 12, 4))
        self.assertIn("💭 <b>What if…</b> · Fri Dec 4", text)
        self.assertIn("<b>$ZNTX</b> · your $900 · −25.0% vs your buy", text)
        self.assertIn("🚀 FDA approves on Dec 12 → +40%…+80% (+$360…+$720) · ~35%", text)
        self.assertIn("💥 Complete response letter → −25%…−45% (−$225…−$405) · ~50%", text)
        self.assertIn("🎲 A partner deal", text)
        self.assertNotIn("buy more", text.lower())

    def test_html_escaped(self):
        facts = [dict(whatif.position_facts({"t": "ZNTX", "qty": 1}, ROWS), ticker="ZNTX")]
        text = whatif.message([dict(PICK, take="<b>x</b> & y")], facts, date(2026, 12, 4))
        self.assertIn("🗣 x &amp; y", text)          # tags dropped, & escaped


class Watch(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.file = os.path.join(self.dir, "holdings.json")
        with open(self.file, "w") as f:
            json.dump({"positions": [{"t": "ZNTX", "qty": 100, "cost_usd": 1200}]}, f)
        self.sent = []

    def watch(self, hhmm, day=4):
        h, m = map(int, hhmm.split(":"))
        now = datetime(2026, 12, day, h, m, tzinfo=ZoneInfo("Europe/Vilnius"))
        return whatif.WhatIfWatch(lambda t, s: self.sent.append(t) or True, self.file, now=lambda: now)

    def run_once(self, w, state):
        with mock.patch.object(whatif, "gather", lambda *a: [dict(whatif.position_facts(
                {"t": "ZNTX", "qty": 100, "cost_usd": 1200}, ROWS), ticker="ZNTX")]), \
                mock.patch.object(whatif, "ask", lambda facts, covered, sold=(): ([PICK], [])):
            self.assertTrue(w.check(state))
            w.thread.join(5)
            return w.check(state)

    def test_sends_once_a_day_and_records_coverage(self):
        state = {}
        w = self.watch("10:05")
        self.assertTrue(self.run_once(w, state))
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(state["_whatif"]["covered"], {"ZNTX": "2026-12-04"})
        self.assertFalse(w.check(state))          # same day: nothing more

    def test_not_before_time_or_on_weekend(self):
        self.assertFalse(self.watch("09:30").check({}))
        self.assertFalse(self.watch("10:30", day=5).check({}))     # Saturday

    def test_no_holdings_file(self):
        os.remove(self.file)
        self.assertFalse(self.watch("10:05").check({}))

    def test_ai_failure_sends_nothing(self):
        state = {}
        w = self.watch("10:05")
        with mock.patch.object(whatif, "gather", lambda *a: [{"ticker": "ZNTX", "value_usd": 1}]), \
                mock.patch.object(whatif, "ask", mock.Mock(side_effect=RuntimeError)):
            self.assertTrue(w.check(state))
            w.thread.join(5)
            self.assertFalse(w.check(state))
        self.assertEqual(self.sent, [])

    def test_ask_drops_unknown_tickers(self):
        resp = mock.Mock(stop_reason="end_turn", content=[mock.Mock(type="text", text=json.dumps(
            {"items": [PICK, dict(PICK, ticker="NOPE")]}))])
        with mock.patch.object(whatif.impact, "call", lambda c, k, kw: resp), \
                mock.patch.object(whatif, "_client", object()):
            out, sold = whatif.ask([{"ticker": "ZNTX", "value_usd": 900}], [])
        self.assertEqual([p["ticker"] for p in out], ["ZNTX"])
        self.assertEqual(sold, [])

    def test_all_holdings_biggest_first_and_sold_section(self):
        seen = {}
        resp = mock.Mock(stop_reason="end_turn", content=[mock.Mock(type="text", text=json.dumps(
            {"items": [PICK, dict(PICK, ticker="BIG")],
             "sold": [{"ticker": "OLD", "since": "Fell after a weak trial", "radar_if": "New data in spring",
                       "glad_if": "Cash runs out"}, {"ticker": "NOPE", "since": "x", "radar_if": "x", "glad_if": "x"}]}))])

        def call(c, k, kw):
            seen.update(kw)
            return resp
        facts = [dict(whatif.position_facts({"t": "ZNTX", "qty": 1}, ROWS), ticker="ZNTX"),
                 dict(whatif.position_facts({"t": "BIG", "qty": 1000}, ROWS), ticker="BIG")]
        sold = [{"ticker": "OLD", "since_sale_pct": -12.5}]
        with mock.patch.object(whatif.impact, "call", call), mock.patch.object(whatif, "_client", object()):
            out, notes = whatif.ask(facts, [], n=None, sold=sold)
        self.assertEqual([p["ticker"] for p in out], ["BIG", "ZNTX"])
        self.assertEqual([r["ticker"] for r in notes], ["OLD"])
        self.assertIn("EVERY holding", seen["system"])
        text = whatif.message(out, facts, date(2026, 12, 9), notes, sold)
        self.assertIn("👀 <b>Sold recently</b>", text)
        self.assertIn("<b>$OLD</b> · −12.5% since you sold", text)
        self.assertIn("🔎 Worth a fresh look if: New data in spring", text)
        self.assertNotIn("buy back", text.replace("not a call to buy back", ""))


if __name__ == "__main__":
    unittest.main()
