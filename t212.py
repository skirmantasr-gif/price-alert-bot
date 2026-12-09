"""🔄 Trading 212 → private holdings file (owner 2026-12-09: "trading is correct. make sure that portfolio information
is used only in my positions telegram channel").

Every SYNC_SECONDS the bot reads the owner's Trading 212 portfolio with a READ-ONLY API key (T212_API_KEY +
T212_API_SECRET, HTTP Basic; stored only in the server's secrets file by alertbot-set-t212-key) and rewrites the
private holdings.json:
  "manual":    positions held elsewhere (Revolut), kept as they are (edited by hand / by Claude),
  "t212":      the Trading 212 positions, replaced on every sync,
  "positions": both merged per ticker (what holdings.py / whatif.py / morning.py read),
  "sold":      positions that disappeared from Trading 212 in the last SOLD_DAYS (for 💭 "Sold recently").
Changes (bought / sold / more / less) go ONLY to the 💼 My positions channel. Nothing about the portfolio is logged
(no tickers, no amounts) and nothing leaves the server except that Telegram message.
Safety: an empty portfolio answer while the file has Trading 212 positions is trusted only the 2nd time in a row.
"""
import base64
import html
import json
import logging
import os
import time
import urllib.error
import urllib.request
from datetime import date, timedelta

log = logging.getLogger("bot")
API = "https://live.trading212.com/api/v0"
SYNC_SECONDS = int(os.environ.get("T212_SYNC_SECONDS", "900"))
SOLD_DAYS = 30
WARN_EVERY = 86400


def enabled():
    return bool(os.environ.get("T212_API_KEY") and os.environ.get("T212_API_SECRET"))


def _auth():
    raw = f"{os.environ['T212_API_KEY']}:{os.environ['T212_API_SECRET']}".encode()
    return "Basic " + base64.b64encode(raw).decode()


def _get(path, timeout=20):
    req = urllib.request.Request(API + path, headers={"Authorization": _auth(), "User-Agent": "price-alert-bot"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def fetch_portfolio():
    return _get("/equity/portfolio")


def fetch_names():
    """{'HYAC4_US_EQ': 'RMIX', ...} — Trading 212 keeps old SPAC codes (HYAC4 = Suncrete, RMIX); shortName is the
    real exchange symbol. Rate limit 1 call / 50 s: fetched only when a ticker is unknown, at most every 6 h."""
    return {x["ticker"]: x.get("shortName") for x in _get("/equity/metadata/instruments", 90)
            if str(x.get("ticker", "")).endswith("_US_EQ")}


def symbol(t212_ticker, names=None):
    """'DXYZ_US_EQ' → 'DXYZ' ('HYAC4_US_EQ' → 'RMIX' via names). Non-US listings → None (skipped)."""
    t = str(t212_ticker or "")
    if not (t.endswith("_US_EQ") and len(t) > 6):
        return None
    real = (names or {}).get(t)
    return (real or t[:-len("_US_EQ")]).upper()


def from_api(rows, names=None):
    """[{t, qty, cost_usd, since, where}] from the portfolio answer (US shares only)."""
    out = {}
    for x in rows or []:
        t, q, avg = symbol(x.get("ticker"), names), x.get("quantity"), x.get("averagePrice")
        if not t or not isinstance(q, (int, float)) or q <= 0:
            continue
        p = out.setdefault(t, {"t": t, "qty": 0.0, "cost_usd": 0.0, "where": ["Trading 212"]})
        p["qty"] = round(p["qty"] + q, 8)
        if isinstance(avg, (int, float)):
            p["cost_usd"] = round(p["cost_usd"] + avg * q, 2)
        since = str(x.get("initialFillDate") or "")[:10]
        if since and (not p.get("since") or since < p["since"]):
            p["since"] = since
    return sorted(out.values(), key=lambda p: -p["cost_usd"])


def merge(manual, t212):
    """One position per ticker (a stock held at both brokers is added up)."""
    out = {}
    for p in list(manual) + list(t212):
        m = out.get(p["t"])
        if not m:
            out[p["t"]] = dict(p, where=list(p.get("where") or []))
            continue
        m["qty"] = round(m["qty"] + p["qty"], 8)
        m["cost_usd"] = round((m.get("cost_usd") or 0) + (p.get("cost_usd") or 0), 2)
        m["where"] = sorted(set(m["where"]) | set(p.get("where") or []))
        if p.get("since") and (not m.get("since") or p["since"] < m["since"]):
            m["since"] = p["since"]
    return list(out.values())


def _q(x):
    return f"{x:,.4f}".rstrip("0").rstrip(".")


def changes(old, new):
    """Human lines for the 💼 message: ➕ new · 🔼 more · 🔽 less · ➖ sold."""
    o, n = {p["t"]: p for p in old}, {p["t"]: p for p in new}
    lines = []
    for t in sorted(n):
        if t not in o:
            avg = n[t]["cost_usd"] / n[t]["qty"] if n[t]["qty"] else 0
            lines.append(f"➕ <b>${html.escape(t)}</b> new: {_q(n[t]['qty'])} sh at ${avg:,.2f} avg")
        elif abs(n[t]["qty"] - o[t]["qty"]) > 1e-6:
            up = n[t]["qty"] > o[t]["qty"]
            lines.append(f"{'🔼' if up else '🔽'} <b>${html.escape(t)}</b> {_q(o[t]['qty'])} → {_q(n[t]['qty'])} sh")
    for t in sorted(o):
        if t not in n:
            lines.append(f"➖ <b>${html.escape(t)}</b> sold ({_q(o[t]['qty'])} sh)")
    return lines


class Sync:
    def __init__(self, send, file, fetch=fetch_portfolio, today=date.today, names=fetch_names):
        self.send, self.file, self.fetch, self.today = send, file, fetch, today
        self.fetch_names, self.names, self.names_t = names, {}, float("-inf")
        self.last = float("-inf")
        self.empty_once = False
        self.warned = 0.0

    def _write(self, d):
        tmp = self.file + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(d, f, indent=1)
        os.replace(tmp, self.file)

    def check(self, now=None):
        """Returns True when the holdings changed (the bot then refreshes its list of held stocks)."""
        now = now or time.monotonic()
        if now - self.last < SYNC_SECONDS:
            return False
        self.last = now
        try:
            rows = self.fetch()
        except urllib.error.HTTPError as e:
            log.warning("Trading 212 sync failed: HTTP %s", e.code)
            if e.code in (401, 403) and time.time() - self.warned > WARN_EVERY:
                self.warned = time.time()
                self.send("⚠️ <b>Trading 212</b> no longer accepts the bot's read-only key (HTTP "
                          f"{e.code}). Holdings are not updated until a new key is set "
                          "(<code>pbpaste | ssh alerts-server alertbot-set-t212-key id</code> / <code>secret</code>).",
                          False)
            return False
        except Exception as e:
            log.warning("Trading 212 sync failed: %s", type(e).__name__)
            return False
        try:
            with open(self.file) as f:
                d = json.load(f)
        except FileNotFoundError:
            d = {}
        unknown = {x.get("ticker") for x in rows or []} - set(self.names)
        if unknown and now - self.names_t >= 6 * 3600:
            self.names_t = now
            try:
                self.names = self.fetch_names() or self.names
            except Exception as e:
                log.warning("Trading 212 names failed: %s", type(e).__name__)
        new = from_api(rows, self.names)
        if not new and d.get("t212") and not self.empty_once:
            self.empty_once = True          # one empty answer could be a glitch: wait for the next sync
            return False
        self.empty_once = False
        if "manual" not in d:                # first sync: everything not at Trading 212 stays as typed in
            d["manual"] = [dict(p, where=[w for w in p.get("where", []) if w != "Trading 212"])
                           for p in d.get("positions", []) if p.get("where") and "Trading 212" not in p["where"]]
        old = d.get("positions", [])
        lines = changes(old, merge(d["manual"], new))
        today = self.today().isoformat()
        sold = [s for s in d.get("sold", []) if s.get("day", "") >= (self.today() - timedelta(days=SOLD_DAYS)).isoformat()]
        held_now = {p["t"] for p in merge(d["manual"], new)}
        for p in old:
            if p["t"] not in held_now and not any(s["t"] == p["t"] for s in sold):
                sold.append({"t": p["t"], "qty": p["qty"], "cost_usd": p.get("cost_usd"), "day": today})
        sold = [s for s in sold if s["t"] not in held_now]
        d.update(t212=new, positions=merge(d["manual"], new), sold=sold, t212_synced=today,
                 source=f"Trading 212 (synced {today}) + Revolut (by hand)")
        d.setdefault("as_of", today)
        if not lines and d.get("t212_synced_once"):
            self._write(d)
            return False
        d["t212_synced_once"] = True
        self._write(d)
        if lines:
            self.send("🔄 <b>Trading 212 → your positions</b>\n" + "\n".join(lines) +
                      "\n<i>From your Trading 212 account (read-only). 🛑, 💲, 🧾 and 💭 now use these.</i>", True)
            log.info("Trading 212 sync: holdings changed")
        return True
