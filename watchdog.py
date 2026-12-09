"""Server watchdog, run by GitHub Actions (.github/workflows/watchdog.yml): one run watches ~5.5 h, then starts the next.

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



# 2026-12-09: GitHub's timer got worse — runs 9–12 h apart (Dec 4–9). So one run now STAYS for LOOP_SECONDS,
# checking every CHECK_EVERY, and the workflow then starts the next run itself (workflow_dispatch). The timer only
# restarts the chain if it breaks. While the heartbeat is stale it warns at once, then every REPEAT (not every check).
LOOP_SECONDS = int(5.5 * 3600)   # job timeout is 6 h
CHECK_EVERY = 10 * 60
REPEAT = 2 * 3600


def check(token, chat, last_warn=None, now=None):
    """One heartbeat check. Returns the time of the last warning (None once the heartbeat is fresh again)."""
    now = time.time() if now is None else now
    desc = (api(token, "getMyDescription") or {}).get("description", "")
    ts = extras._parse_ts(desc)
    age = None if ts is None else now - ts
    print("heartbeat age:", "unknown" if age is None else f"{int(age // 60)} min", flush=True)
    if not should_alert(age):
        return None
    if last_warn is not None and now - last_warn < REPEAT:
        return last_warn
    api(token, "sendMessage", {"chat_id": chat, "text": message(age), "parse_mode": "HTML"})
    print("warning sent", flush=True)
    return now


def loop(token, chat, seconds=LOOP_SECONDS, every=CHECK_EVERY, clock=time.time, sleep=time.sleep):
    """Check every `every` seconds for `seconds`; a failed check (Telegram down) is retried at the next one."""
    end, last_warn, fails = clock() + seconds, None, 0
    while True:
        try:
            last_warn = check(token, chat, last_warn, clock())
            fails = 0
        except Exception as e:        # one bad answer must not end the watch; 3 in a row = red run
            fails += 1
            print("check failed:", type(e).__name__, flush=True)
            if fails >= 3:
                raise
        if clock() + every > end:
            return
        sleep(every)


def main():
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat:
        sys.exit("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set")
    if "--loop" in sys.argv:
        loop(token, chat)
    else:
        check(token, chat)


if __name__ == "__main__":
    main()
