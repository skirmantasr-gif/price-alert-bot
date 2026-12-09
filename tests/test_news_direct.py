"""2026-12-09 (owner: "why do I still get old news?"): Benzinga RSS + TradingView per-stock news (direct, on time),
and a quiet hourly "📚 Late news" digest for headlines first seen 2h+ after publishing."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest import mock

import impact
import news
from tests.test_news import NOW, headline


def bz_feed(*items):
    body = ""
    for title, tags, mins in items:
        desc = " ".join(f'<a class="ticker-link" data-ticker="{t}">({t})</a>' for t in tags)
        body += (f"<item><title>{title}</title><link>https://bz.example/{abs(hash(title))}</link>"
                 f"<description><![CDATA[<p>{desc} text</p>]]></description>"
                 f"<pubDate>{format_datetime(NOW - timedelta(minutes=mins))}</pubDate></item>")
    return f"<rss><channel>{body}</channel></rss>".encode()


def tv_feed(*items):
    return json.dumps({"items": [
        {"title": t, "provider": prov, "published": (NOW - timedelta(minutes=mins)).timestamp(),
         "relatedSymbols": [{"symbol": s} for s in syms], "storyPath": "/news/x/"}
        for t, prov, syms, mins in items]}).encode()


class Benzinga(unittest.TestCase):
    def run_bz(self, feed, tickers=("ZNTX",)):
        with mock.patch.object(news, "_get", lambda url, *a, **k: feed):
            return news.benzinga_news(list(tickers))

    def test_matched_by_ticker_tag(self):
        out = self.run_bz(bz_feed(("Why Is This Drone Stock Soaring Wednesday?", ["ZNTX"], 3)))
        self.assertEqual([(x["ticker"], x["source"]) for x in out], [("ZNTX", "Benzinga")])

    def test_matched_by_headline_and_other_stocks_ignored(self):
        out = self.run_bz(bz_feed(("ZNTX jumps after Navy order", [], 3), ("Bitcoin bounces", ["BTC"], 3)))
        self.assertEqual([x["title"] for x in out], ["ZNTX jumps after Navy order"])

    def test_roundup_needs_the_stock_in_the_headline(self):
        out = self.run_bz(bz_feed(("10 stocks moving in Wednesday's session", ["ZNTX", "AAA", "BBB", "CCC"], 3)))
        self.assertEqual(out, [])

    def test_old_items_dropped(self):
        self.assertEqual(self.run_bz(bz_feed(("ZNTX old story", ["ZNTX"], 60 * 10))), [])


class TradingView(unittest.TestCase):
    def setUp(self):
        news._tv_sym.clear()

    def run_tv(self, answers, ticker="ZNTX"):
        urls = []

        def get(url, *a, **k):
            urls.append(url)
            sym = url.split("symbol=")[1]
            return answers.get(sym, b'{"items": []}')
        with mock.patch.object(news, "_get", get):
            return news.tradingview_news(ticker), urls

    def test_finds_exchange_once_then_remembers(self):
        feed = tv_feed(("Guggenheim downgrades Zentrox to Neutral", "tradingview_analyst_updates", ["NYSE:ZNTX"], 5))
        out, urls = self.run_tv({"NYSE%3AZNTX": feed})
        self.assertEqual(len(urls), 2)                         # NASDAQ (empty), then NYSE
        self.assertEqual(out[0]["source"], "TradingView analyst update")
        self.assertTrue(out[0]["link"].startswith("https://www.tradingview.com/news/"))
        _, urls = self.run_tv({"NYSE%3AZNTX": feed})
        self.assertEqual(len(urls), 1)

    def test_no_listing_is_not_asked_again_today(self):
        self.run_tv({})
        _, urls = self.run_tv({})
        self.assertEqual(urls, [])

    def test_other_stock_roundup_and_old_items_dropped(self):
        feed = tv_feed(("About another company", "benzinga", ["NASDAQ:OTHR"], 5),
                       ("12 biotech stocks moving", "benzinga", ["NASDAQ:ZNTX", "NASDAQ:A", "NASDAQ:B", "NASDAQ:C"], 5),
                       ("Zentrox old story", "zacks", ["NASDAQ:ZNTX"], 60 * 30),
                       ("Why Is Zentrox Stock Soaring?", "benzinga", ["NASDAQ:ZNTX"], 5))
        out, _ = self.run_tv({"NASDAQ%3AZNTX": feed})
        self.assertEqual([(x["title"], x["source"]) for x in out], [("Why Is Zentrox Stock Soaring?", "Benzinga")])


class LateDigest(unittest.TestCase):
    def run_check(self, w, st, items):
        patches = [mock.patch.object(news, n, lambda *a: []) for n in
                   ("google_news", "seekingalpha_news", "google_contracts", "google_calendar", "fda_news",
                    "prnewswire_news", "benzinga_news", "tradingview_news")]
        patches += [mock.patch.object(news, "yahoo_news", lambda t: list(items)),
                    mock.patch.object(news.time, "sleep"), mock.patch.object(impact, "ai_enabled", lambda: False)]
        for p in patches:
            p.start()
        try:
            w.check(st)
        finally:
            for p in patches:
                p.stop()

    def test_late_headlines_go_to_one_quiet_digest(self):
        from extras import is_quiet
        out, st = [], {"_news": {"init": ["Yahoo:ZNTX"]}}
        w = news.NewsWatcher(["ZNTX"], lambda m, *a: out.append(m) or True)
        self.run_check(w, st, [headline("Zentrox Stock Gains as Bitcoin Bounces", minutes_ago=5 * 60),
                               headline("Analyst downgrades Zentrox to Neutral", minutes_ago=3 * 60),
                               headline("Zentrox wins Navy drone order", minutes_ago=5)])
        self.assertEqual(len(out), 2)                    # digest + the fresh story
        digest = next(m for m in out if "Late news" in m)
        self.assertTrue(is_quiet(digest))
        self.assertIn("Bitcoin Bounces", digest)
        self.assertIn("5h old", digest)
        self.assertTrue(any("Navy drone order" in m and "Late news" not in m for m in out))
        self.assertEqual(st["_news"]["late"], [])

    def test_digest_at_most_hourly_and_no_repeat_later(self):
        out, st = [], {"_news": {"init": ["Yahoo:ZNTX"]}}
        w = news.NewsWatcher(["ZNTX"], lambda m, *a: out.append(m) or True)
        self.run_check(w, st, [headline("Zentrox Stock Gains as Bitcoin Bounces", minutes_ago=5 * 60)])
        self.run_check(w, st, [headline("Analyst downgrades Zentrox to Neutral", minutes_ago=3 * 60)])
        self.assertEqual(len(out), 1)                    # second one waits for the next hour
        self.assertEqual(len(st["_news"]["late"]), 1)
        self.run_check(w, st, [headline("Zentrox Stock Gains As Bitcoin Bounces Back", minutes_ago=10,
                                        link="https://other.example/z")])
        self.assertEqual(len(out), 1)                    # a fresh copy of a digested story is a repeat

    def test_one_hour_late_still_gets_its_own_post(self):
        out, st = [], {"_news": {"init": ["Yahoo:ZNTX"]}}
        w = news.NewsWatcher(["ZNTX"], lambda m, *a: out.append(m) or True)
        self.run_check(w, st, [headline("Zentrox names new CFO", minutes_ago=80)])
        self.assertEqual(len(out), 1)
        self.assertIn("⏰ Published 1h ago", out[0])

    def test_tradingview_rotates_through_stocks(self):
        tickers = [f"T{i:02d}" for i in range(14)]
        w = news.NewsWatcher(tickers, lambda *a: True)
        asked = []
        with mock.patch.object(news, "tradingview_news", lambda t: asked.append(t) or []):
            for _ in range(3):
                self.run_check_tv(w)
        self.assertEqual(len(asked), 3 * news.TV_PER_ROUND)
        self.assertEqual(len(set(asked)), 14)

    def run_check_tv(self, w):
        patches = [mock.patch.object(news, n, lambda *a: []) for n in
                   ("google_news", "seekingalpha_news", "yahoo_news", "google_calendar", "fda_news",
                    "prnewswire_news", "benzinga_news", "sec_filings")]
        patches += [mock.patch.object(news.time, "sleep"), mock.patch.object(impact, "ai_enabled", lambda: False)]
        for p in patches:
            p.start()
        try:
            w.check({"_news": {}})
        finally:
            for p in patches:
                p.stop()


if __name__ == "__main__":
    unittest.main()
