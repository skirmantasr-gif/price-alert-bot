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
