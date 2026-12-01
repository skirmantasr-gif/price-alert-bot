"""Server watchdog, run by GitHub Actions every 30 minutes (.github/workflows/watchdog.yml).

The bot on the server writes "... OK at <time>" into the Telegram bot's description every 10 minutes
(extras.Heartbeat). If that time is too old, the server (or the bot on it) has stopped: warn in Telegram.
GitHub starts the job late: ~every 69 min instead of 30, up to ~3 h (measured 2026-12-01). So EVERY run warns while
the heartbeat is older than 40 min or unreadable; the old 30-min windows every 6 h were usually missed (first warning
typically after 6.8 h). Telegram hiccups are retried. Stdlib only, no secrets in the log.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import extras   # _parse_ts: same timestamp format the heartbeat writes

FIRST = 40 * 60          # first warning (cron runs can be late; the heartbeat is every 10 min)
TRIES = 3                # Telegram hiccups made runs red although the server was fine
RETRY_WAIT = 5


def should_alert(age):
    """None = heartbeat missing/unreadable: warn too, otherwise a broken heartbeat would look healthy forever."""
    return age is None or age >= FIRST


def message(age):
    if age is None:
        return ("🚨 <b>Can't read the server bot's heartbeat</b> — the bot may be down, or its status text in Telegram "
                "was changed. Ask Claude to look at the server.")
    h, m = int(age // 3600), int(age % 3600 // 60)
    since = f"{h} h {m} min" if h else f"{m} min"
    return (f"🚨 <b>Server bot hasn't checked in for {since}</b> — price, news and practice alerts are probably DOWN.\n"
            "Check: Hetzner console (is alerts-server running?) or ask Claude to look at the server. "
            "Fallback: re-enable the 'Price alerts' workflow in GitHub Actions.")


def api(token, method, params=None):
    data = urllib.parse.urlencode(params or {}).encode()
    for n in range(TRIES):
        try:
            with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/{method}", data=data, timeout=15) as r:
                return json.load(r).get("result")
        except urllib.error.HTTPError as e:
            if n == TRIES - 1 or (e.code < 500 and e.code != 429):
                raise
        except (OSError, ValueError):     # timeout, connection error, cut-off answer
            if n == TRIES - 1:
                raise
        time.sleep(RETRY_WAIT * (n + 1))



def main():
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat:
        sys.exit("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set")
    desc = (api(token, "getMyDescription") or {}).get("description", "")
    ts = extras._parse_ts(desc)
    age = None if ts is None else time.time() - ts
    print("heartbeat age:", "unknown" if age is None else f"{int(age // 60)} min")
    if should_alert(age):
        api(token, "sendMessage", {"chat_id": chat, "text": message(age), "parse_mode": "HTML"})
        print("warning sent")


if __name__ == "__main__":
    main()
