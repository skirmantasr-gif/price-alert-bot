import io
import json
import os
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from unittest import mock

import watchdog

M = 60


def answer(result):
    return io.BytesIO(json.dumps({"ok": True, "result": result}).encode())


def http(code):
    return urllib.error.HTTPError("https://x", code, "x", {}, None)


class Alert(unittest.TestCase):
    def test_quiet_while_fresh(self):
        for age in (0, 10 * M, 39 * M):
            self.assertFalse(watchdog.should_alert(age))

    def test_every_run_warns_while_quiet(self):
        # 71 min and 3 h fell between the old windows: no warning at all
        for age in (40 * M, 71 * M, 180 * M, 400 * M, 30 * 3600):
            self.assertTrue(watchdog.should_alert(age), age)

    def test_unreadable_heartbeat_warns(self):
        self.assertTrue(watchdog.should_alert(None))
        self.assertIn("heartbeat", watchdog.message(None))

    def test_message(self):
        self.assertIn("1 h 5 min", watchdog.message(65 * M))
        self.assertIn("45 min", watchdog.message(45 * M))


class Main(unittest.TestCase):
    def run_main(self, desc):
        calls = []

        def api(token, method, params=None):
            calls.append((method, params))
            return {"description": desc} if method == "getMyDescription" else {}
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "1"}), \
                mock.patch.object(watchdog, "api", api), mock.patch("builtins.print"):
            watchdog.main()
        return [p["text"] for m, p in calls if m == "sendMessage"]

    @staticmethod
    def beat(minutes):
        t = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        return t.strftime("Status (auto-updated): server bot OK at %Y-%m-%dT%H:%MZ")

    def test_fresh_sends_nothing(self):
        self.assertEqual(self.run_main(self.beat(5)), [])

    def test_quiet_server_sends_one_warning(self):
        for minutes in (50, 100, 1000):
            self.assertEqual(len(self.run_main(self.beat(minutes))), 1)

    def test_missing_heartbeat_sends_warning(self):
        for desc in ("", "something else"):
            self.assertIn("Can't read", self.run_main(desc)[0])


@mock.patch.object(watchdog.time, "sleep")
class Retry(unittest.TestCase):
    def api(self, *effects):
        with mock.patch.object(watchdog.urllib.request, "urlopen", side_effect=list(effects)) as u:
            try:
                return watchdog.api("t", "getMyDescription"), u.call_count
            except Exception as e:
                return e, u.call_count

    def test_hiccups_are_retried(self, _):
        for bad in (TimeoutError(), urllib.error.URLError("x"), http(502), http(429), io.BytesIO(b"<html>")):
            self.assertEqual(self.api(bad, answer({"description": "d"})), ({"description": "d"}, 2))

    def test_gives_up_after_three(self, _):
        e, n = self.api(*[TimeoutError()] * 3)
        self.assertIsInstance(e, TimeoutError)
        self.assertEqual(n, 3)

    def test_wrong_token_is_not_retried(self, _):
        e, n = self.api(http(401))
        self.assertEqual((e.code, n), (401, 1))


if __name__ == "__main__":
    unittest.main()


class Loop(unittest.TestCase):
    """2026-12-09: one run watches for hours (GitHub's timer fired only every 9–12 h)."""

    def run_loop(self, ages, seconds=6 * 600, every=600, fail_at=()):
        clock = {"t": 1_000_000.0}
        sent, n = [], {"i": 0}

        def api(token, method, params=None):
            if method == "sendMessage":
                sent.append(clock["t"])
                return {}
            i = n["i"]
            n["i"] += 1
            if i in fail_at:
                raise TimeoutError()
            age = ages[min(i, len(ages) - 1)]
            t = datetime.fromtimestamp(clock["t"] - age * M, timezone.utc)
            return {"description": t.strftime("server bot OK at %Y-%m-%dT%H:%MZ")}

        def sleep(s):
            clock["t"] += s
        with mock.patch.object(watchdog, "api", api), mock.patch("builtins.print"):
            watchdog.loop("t", "1", seconds=seconds, every=every, clock=lambda: clock["t"], sleep=sleep)
        return n["i"], sent

    def test_checks_until_time_is_up(self):
        checks, sent = self.run_loop([5], seconds=6 * 600)
        self.assertEqual(checks, 7)
        self.assertEqual(sent, [])

    def test_warns_once_then_every_two_hours(self):
        checks, sent = self.run_loop([5, 60], seconds=5 * 3600)
        self.assertEqual(len(sent), 3)              # at 10 min, +2 h, +4 h
        self.assertEqual(sent[1] - sent[0], 2 * 3600)

    def test_recovery_resets_the_repeat(self):
        _, sent = self.run_loop([60, 5, 60], seconds=1200)
        self.assertEqual(len(sent), 2)

    def test_one_failed_check_does_not_end_the_watch(self):
        checks, _ = self.run_loop([5], seconds=3 * 600, fail_at=(1,))
        self.assertEqual(checks, 4)

    def test_three_failures_in_a_row_make_the_run_red(self):
        with self.assertRaises(TimeoutError):
            self.run_loop([5], seconds=3 * 3600, fail_at=(0, 1, 2))



class Workflow(unittest.TestCase):
    def test_chain_restarts_itself(self):
        with open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "watchdog.yml")) as f:
            y = f.read()
        self.assertIn("watchdog.py --loop", y)
        self.assertIn("gh workflow run watchdog.yml", y)
        self.assertIn("actions: write", y)
        self.assertIn("group: server-watchdog", y)
