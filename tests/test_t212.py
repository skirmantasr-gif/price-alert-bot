"""🔄 Trading 212 read-only sync → private holdings file; changes only to the 💼 channel (owner 2026-12-09)."""
import json
import os
import tempfile
import unittest
import urllib.error
from datetime import date
from unittest import mock

import extras
import t212


def row(t, q, avg, since="2026-11-30T10:00:00.000+02:00"):
    return {"ticker": f"{t}_US_EQ", "quantity": q, "averagePrice": avg, "initialFillDate": since}


OLD = {"as_of": "2026-12-03", "positions": [
    {"t": "AAA", "qty": 10, "cost_usd": 100, "where": ["Trading 212"]},
    {"t": "BBB", "qty": 5, "cost_usd": 50, "where": ["Trading 212"]},
    {"t": "VNX", "qty": 300, "cost_usd": 2000, "where": ["Revolut"]}],
       "manual": [{"t": "VNX", "qty": 300, "cost_usd": 2000, "where": ["Revolut"]}],
       "tax": {"realized_eur": 1804}}


class Sync(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.file = os.path.join(self.dir, "holdings.json")
        with open(self.file, "w") as f:
            json.dump(OLD, f)
        self.sent = []

    def sync(self, answers):
        answers = list(answers)

        def fetch():
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
        return t212.Sync(lambda m, s: self.sent.append((m, s)), self.file, fetch=fetch, today=lambda: date(2026, 12, 9),
                         names=lambda: {"HYAC4_US_EQ": "RMIX"})

    def read(self):
        with open(self.file) as f:
            return json.load(f)

    def test_symbols(self):
        self.assertEqual(t212.symbol("DXYZ_US_EQ"), "DXYZ")
        self.assertIsNone(t212.symbol("VODl_EQ"))
        self.assertEqual(t212.symbol("HYAC4_US_EQ", {"HYAC4_US_EQ": "RMIX"}), "RMIX")

    def test_old_spac_code_becomes_real_symbol(self):
        s = self.sync([[{"ticker": "HYAC4_US_EQ", "quantity": 5, "averagePrice": 7.15}]])
        s.check(now=1e9)
        self.assertIn("RMIX", [p["t"] for p in self.read()["positions"]])

    def test_changes_written_and_sent_quietly(self):
        s = self.sync([[row("AAA", 14, 10), row("NEW", 5, 7.15, "2026-12-04T15:00:00.000+02:00")]])
        self.assertTrue(s.check(now=1e9))
        d = self.read()
        self.assertEqual(sorted(p["t"] for p in d["positions"]), ["AAA", "NEW", "VNX"])   # Revolut kept
        new = next(p for p in d["positions"] if p["t"] == "NEW")
        self.assertEqual((new["qty"], new["cost_usd"], new["since"]), (5, 35.75, "2026-12-04"))
        self.assertEqual([x["t"] for x in d["sold"]], ["BBB"])
        self.assertEqual(d["tax"], {"realized_eur": 1804})
        msg, silent = self.sent[0]
        self.assertTrue(silent)
        for part in ("➕ <b>$NEW</b> new: 5 sh at $7.15", "🔼 <b>$AAA</b> 10 → 14 sh", "➖ <b>$BBB</b> sold (5 sh)"):
            self.assertIn(part, msg)
        self.assertEqual(oct(os.stat(self.file).st_mode & 0o777), "0o600")

    def test_no_change_no_message(self):
        s = self.sync([[row("AAA", 10, 10), row("BBB", 5, 10)]] * 2)
        s.check(now=1e9)
        self.sent.clear()
        self.assertFalse(s.check(now=1e9 + t212.SYNC_SECONDS))
        self.assertEqual(self.sent, [])

    def test_waits_between_syncs(self):
        s = self.sync([[row("AAA", 10, 10)]])
        s.check(now=1e9)
        self.assertFalse(s.check(now=1e9 + 10))

    def test_one_empty_answer_is_not_trusted(self):
        with open(self.file, "w") as f:
            json.dump(dict(OLD, t212=[{"t": "AAA", "qty": 10}]), f)
        s = self.sync([[], []])
        self.assertFalse(s.check(now=1e9))
        self.assertEqual(len(self.read()["positions"]), 3)
        self.assertTrue(s.check(now=1e9 + t212.SYNC_SECONDS))       # second empty answer: really sold
        self.assertEqual([p["t"] for p in self.read()["positions"]], ["VNX"])

    def test_same_stock_at_both_brokers_is_added_up(self):
        s = self.sync([[row("VNX", 10, 5)]])
        s.check(now=1e9)
        vnx = next(p for p in self.read()["positions"] if p["t"] == "VNX")
        self.assertEqual((vnx["qty"], vnx["cost_usd"], vnx["where"]), (310, 2050, ["Revolut", "Trading 212"]))

    def test_bad_key_warns_once_a_day_in_the_channel(self):
        err = urllib.error.HTTPError("u", 401, "x", {}, None)
        s = self.sync([err, err])
        s.check(now=1e9)
        s.check(now=1e9 + t212.SYNC_SECONDS)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("no longer accepts", self.sent[0][0])
        self.assertEqual(len(self.read()["positions"]), 3)

    def test_log_has_no_tickers(self):
        s = self.sync([[row("SECRETTK", 1, 1)]])
        with self.assertLogs("bot", level="INFO") as cm:
            s.check(now=1e9)
        self.assertFalse(any("SECRETTK" in line for line in cm.output))


class Channel(unittest.TestCase):
    def test_holdings_messages_never_fall_back_to_other_channels(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "bot.py")) as f:
            src = f.read()
        self.assertNotIn('HOLDINGS_CHAT_ID", "").strip() or PAPER_CHAT_ID', src)
        for name in ("holdings.HoldingsWatch(", "t212.Sync(", "morning.MorningWatch(", "whatif.WhatIfWatch("):
            i = src.index(name)
            self.assertIn("HOLD_CHAT", src[i:i + 200], name)
