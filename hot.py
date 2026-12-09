"""🔥 Hot list (owner 2026-12-09: "catch it asap" — SLS buzz, VNDA FDA date; "and other stocks that are waiting for
FDA soon or trial data should be published. All of them should be in hot list").

A watchlist stock is HOT when
  - an FDA decision date is FDA_DAYS away (from 1 day after back to 7 days before; not yet decided), or
  - trial results are due: a known readout window (readouts.py) that is open now or opens within TRIAL_AHEAD days,
    and the trial has not reported yet, or
  - it is in HOT_TICKERS (comma list in the server settings; SLS by the owner).
Hot stocks get: TradingView news every minute (else every ~5 min), a smaller price step (HOT_STEP), every SEC filing
(not Form 4 / 144) and every press release (wire / company site) with sound. A quiet "🔥 Hot list" message is posted
when the list changes.
"""
import html
import os
import time
from datetime import datetime, timedelta, timezone

FDA_DAYS = (-1, 7)
TRIAL_AHEAD = 7
HOT_STEP = float(os.environ.get("HOT_STEP_PCT", "2")) / 100.0
MANUAL = [t.strip().upper() for t in os.environ.get("HOT_TICKERS", "").split(",") if t.strip()]
CACHE_SECONDS = 60

_cache = {"t": 0.0, "key": None, "val": {}}


def _d(iso):
    try:
        return datetime.strptime(iso, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def reasons(state, tickers, today=None):
    """{ticker: reason} for the hot watchlist stocks."""
    today = today or datetime.now(timezone.utc).date()
    want = set(tickers)
    out = {}
    try:
        import catalysts
        decided = catalysts.decided_keys(state)
        for t in sorted(want):
            for iso in sorted(catalysts._fda_dates(state, t)):
                d = _d(iso)
                if d and f"{t}:{iso}" not in decided and FDA_DAYS[0] <= (d - today).days <= FDA_DAYS[1]:
                    out[t] = f"FDA decision {d.strftime('%b %d')}"
                    break
    except Exception:
        pass
    ev = ((state.get("_readouts") or {}).get("ev") or {})
    for e in sorted(ev.values(), key=lambda e: e.get("b") or ""):
        t = e.get("t")
        if t not in want or t in out or e.get("out"):
            continue
        a, b = _d(e.get("a")), _d(e.get("b"))
        if a and b and a <= today + timedelta(days=TRIAL_AHEAD) and b >= today:
            drug = (e.get("drug") or "trial").split("(")[0].strip()[:30]
            out[t] = f"{drug} results due by {b.strftime('%b %d')}"
    for t in MANUAL:
        if t in want and t not in out:
            out[t] = "added by hand"
    return out


def current(state, tickers, now=None):
    """Cached reasons() (computed at most once a minute)."""
    now = now or time.time()
    key = tuple(tickers)
    if _cache["key"] != key or now - _cache["t"] >= CACHE_SECONDS:
        _cache.update(t=now, key=key, val=reasons(state, tickers))
    return _cache["val"]


def is_hot(state, ticker, tickers):
    return ticker in current(state, tickers)


def announce(state, hot):
    """Quiet '🔥 Hot list' message when the set of hot stocks changed since the last one, else None."""
    st = state.setdefault("_hot", {})
    names = sorted(hot)
    prev = st.get("last")
    if prev == names:
        return None
    st["last"] = names
    if not names:
        if not prev:
            return None                    # first look and nothing hot: nothing to say
        return "🔥 Hot list is empty now — no FDA dates or trial results due on the watchlist."
    lines = ["🔥 <b>Hot list</b> — checked fastest (news every minute, 2% price steps, filings + press releases "
             "with sound):"]
    lines += [f"• <b>${html.escape(t)}</b> — {html.escape(hot[t])}" for t in names]
    return "\n".join(lines)


def _reset():   # tests
    _cache.update(t=0.0, key=None, val={})
