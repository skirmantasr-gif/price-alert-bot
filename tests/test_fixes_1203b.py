"""💼 "My positions" channel: held stocks that the shared watchlist doesn't cover alert ONLY there. Since 2026-12-04
nothing is copied any more (owner: "the information duplicates in two channels"). Made-up tickers and chat ids."""
import unittest
from unittest import mock

import bot

MAIN, HOLD, PAPER, CONTRACTS = "-100111", "-100999", "-100555", "-100222"


class HoldRouting(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.patches = [
            mock.patch.object(bot, "telegram_call", lambda m, p, chat=None: self.calls.append((chat or MAIN, p["text"])) or True),
            mock.patch.object(bot, "CHAT_ID", MAIN), mock.patch.object(bot, "HOLD_CHAT", HOLD),
            mock.patch.object(bot, "CONTRACTS_CHAT_ID", CONTRACTS), mock.patch.object(bot, "BUYOUT_CHAT_ID", ""),
            mock.patch.object(bot, "HELD", {"ZNTX", "AAA"}), mock.patch.object(bot, "HOLD_ONLY", ["AAA"]),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def chats(self):
        return [c for c, _ in self.calls]

    def test_watched_and_held_goes_only_to_main(self):
        bot.send_telegram("🟢📈 <b>$ZNTX</b> UP +2.1%\nPrice: $5", True)
        self.assertEqual(self.chats(), [MAIN])

    def test_held_only_goes_only_to_hold_channel(self):
        bot.send_telegram("🔴📉 <b>$AAA</b> DOWN -2.4%\nPrice: $3", True)
        self.assertEqual(self.chats(), [HOLD])

    def test_not_held_unchanged(self):
        bot.send_telegram("🟢📈 <b>$BBB</b> UP +2.0%", True)
        self.assertEqual(self.chats(), [MAIN])

    def test_other_channels_not_copied(self):
        bot.send_telegram("👥 INSIDER CLUSTER BUY $ZNTX", True, CONTRACTS)
        bot.send_telegram("🧪 practice bought $ZNTX", True, PAPER)
        bot.send_telegram("👥 INSIDER CLUSTER BUY $AAA", True, CONTRACTS)
        self.assertEqual(self.chats(), [CONTRACTS, PAPER, CONTRACTS])

    def test_ticker_only_in_later_lines_stays_main(self):
        bot.send_telegram("🧭 Hourly outlook\n$ZNTX may go up", True)
        self.assertEqual(self.chats(), [MAIN])

    def test_off_without_channel(self):
        with mock.patch.object(bot, "HOLD_CHAT", ""):
            bot.send_telegram("🟢📈 <b>$AAA</b> UP +2.1%", True)
        self.assertEqual(self.chats(), [MAIN])

    def test_lead_ticker(self):
        self.assertEqual(bot.lead_ticker("🎯 <b>$BRK.B</b> takeover-type news\nx"), "BRK.B")
        self.assertIsNone(bot.lead_ticker("No ticker here\n$ZNTX"))


if __name__ == "__main__":
    unittest.main()
