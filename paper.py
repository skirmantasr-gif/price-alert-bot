"""
🧪 Practice portfolio: pretend €100 that "trades" the bot's own UP calls, to see which alert types make money.

Portfolios (each starts with €100, run side by side on the same alerts):
  strong   💪 "Expected to go UP" calls (high confidence) + 🚨 contract wins
  likely   👍 "Likely UP" or stronger (medium + high), news / SEC / contracts
  outlook  🧭 hourly outlook "May go UP" calls (medium + high)
  calm     🌡️ same as 👍 Likely+, but skips buys while the 🌡️ market mood (mood.py) is defensive — started as an
           exact copy of 👍 (2026-11-10), so the difference between the two shows whether the mood filter helps
  insider  👥 every insider cluster buy (insiders.py: 2+ officers/directors buying on the open market), added
           2026-11-15. Own SLOWER exits (EXITS below): studies find the insider edge builds over months, so the
           3% profit lock would cut it off. Since 2026-11-20 (4-year backtest): no stop, no target, sold after 90 days.
           Insider signals go ONLY here (the other four keep their original rules).
  ext      ⏰ same signals as 👍 Likely+, but it can also buy and sell in the US pre-market (04:00-09:30 New York)
           and after-hours (16:00-20:00), as Trading 212 allows (owner 2026-12-06). Started as an exact copy of 👍,
           so the difference shows whether acting before the open / after the close helps. Extended-hours fills
           pay EXT_SLIP_X x the normal spread (thin trading). Not the 23/5 overnight session (20:00-04:00): Yahoo
           has no overnight prices to fill at, and Trading 212 offers it only for the most liquid stocks.
           Caveat: Trading 212 has extended hours only for some US stocks; the test assumes every US stock.
  + benchmark: the same €100 in the S&P 500 (SPY) from the start date

Rules (same for all):
  max 10 positions incl. waiting orders, one per stock; skipped when cash runs out
  REAL PRICES ONLY: an order never fills at the alert's own price. It fills at the first regular-session
  5-minute bar that starts at/after the decision (its open) on the stock's own exchange — so an alert outside
  market hours (night, pre-market, after-hours, weekend, holiday) waits for the next opening price. Cash for a
  waiting order is reserved.
  LIVE exits, checked every 5 minutes on regular-session 5-minute prices, sold at the next price (any time,
  even 30 minutes after buying):
    • profit lock (trailing stop): once a stock is up +3% or more, it is sold when it falls 2% from its
      highest price since the buy (e.g. up +6% → sold if it drops back to about +4%)
    • take profit at +15%, stop loss at -8%
    • a DOWN call (medium+) for the stock (a waiting buy order is cancelled instead)
    • no time limit: a stock is kept until one of these happens
  buy €15 on "Expected UP" (high confidence) calls, €10 on the others; no chasing: if the fill price would be
  5%+ above the price at the alert, the order is cancelled (the move already happened)
  spread / slippage: a real buy pays the ask and a sell gets the bid, so every fill is moved against us by an
  estimated half-spread from the stock's price and trading volume (US: 0.05% very liquid … 1% penny / illiquid;
  other currencies 0.3%)
  fee 0.15% on every buy and sell (typical currency-exchange cost at Trading 212 / Revolut); currency moves
  between EUR and the stock's currency are ignored (returns are the stock's own % move)

Report numbers: value vs the S&P 500, and per portfolio (once trades are closed) win rate, average trade,
"vs S&P" = each trade's return minus the S&P 500's return over the same days (did the alert beat the market?),
profit factor (gains ÷ losses), worst drop from the top (max drawdown, also for the S&P), and a warning while there are fewer than 30 closed trades.

Signals come from learn.record() (every up/down call the bot sends, with the price at that moment).
Own channel (PAPER_CHAT_ID): a broker-style account statement right after the US open (~09:36 New York) and
every market hour (10:00…16:00 New York): per portfolio the total value, free cash, money reserved for waiting
orders, money in stocks, and each holding (value, profit/loss, buy price → now, high, sell levels). Every buy /
sell is also posted right away (with sound). Statements are silent. Plus the daily report. Without the
channel only the daily report goes to the main channel. Daily quiet 🧪 report after the New York close on weekdays.
State: `_paper` in the encrypted state.
Simulation only — not advice; real fills, spreads and pre/after-hours prices can differ.
"""

import copy
import hashlib
import html
import logging
import os
import time
from datetime import datetime, timedelta

log = logging.getLogger("bot")

try:
    import mood
except ImportError:  # pragma: no cover  (copy without mood.py)
    mood = None

try:
    import ibkr
except ImportError:  # pragma: no cover  (copy without ibkr.py)
    ibkr = None

ON = os.environ.get("PAPER", "true").lower() == "true"
START_EUR = 100.0
SIZE_EUR = 10.0
MAX_OPEN = 10
FEE = 0.0015
SIZE_STRONG_EUR = 15.0    # bigger bet on "Expected UP" (high confidence) calls
CHASE = 0.05              # no chasing: skip the buy if the price is already 5%+ above the alert price
STOP = -0.08
TAKE = 0.15
TRAIL_START = 0.03        # profit lock switches on at +3% ...
TRAIL = 0.02              # ... then sell when the price falls 2% from its high since the buy
CHECK_SECONDS = 300       # live exit checks (every 5 minutes, = one price bar)
REPORT_NY = "16:30"       # daily report time, New York (after the close)
BENCH = "SPY"

try:
    from zoneinfo import ZoneInfo
    NY = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    NY = None

# 👥 owner 2026-11-23 ("4. proceed"): clusters of exactly 2 insiders in a stock over $5 are no longer bought — in the
# backtest (2022-10..2026-09, studies/insider_ml_2026-11-22_report.txt) they were 58% of all trades and did about
# −0.8% vs small caps over 90 days (median −2.4%), negative or flat in EVERY year. 3+ insiders or under $5 still
# bought. Rule change = new measurement clock: judge 👥 on trades bought from INSIDER_RULE_SINCE on.
INSIDER_RULE_SINCE = "2026-11-23"


def insider_no_edge(s):
    """True for a 2-insider cluster in a stock at/over $5 (unknown count = still bought)."""
    return s.get("n") == 2 and (s.get("p0") or 0) >= 5


# Owner 2026-12-08 ("2. proceed"): 👍 and its two variants (🌡️, ⏰) no longer buy on news-headline calls: 7 news
# trades averaged −1.2% while contract wins / SEC filings were positive, and the 29 scored news calls were noise
# (median slightly negative). News calls are still recorded and scored by learn.py.
NO_BUY_SRC = {"outlook", "news"}

PORTFOLIOS = {
    "strong": ("💪 Strong calls", lambda s: s["d"] == "up" and s["c"] == "high" and s["src"] != "outlook"),
    "likely": ("👍 Likely+ calls", lambda s: s["d"] == "up" and s["c"] in ("medium", "high") and s["src"] not in NO_BUY_SRC),
    "outlook": ("🧭 Hourly outlook", lambda s: s["d"] == "up" and s["c"] in ("medium", "high") and s["src"] == "outlook"),
    "calm": ("🌡️ Mood-filtered", lambda s: s["d"] == "up" and s["c"] in ("medium", "high") and s["src"] not in NO_BUY_SRC
             and s.get("mood") != "defensive"),
    "ext": ("⏰ Extended hours", lambda s: s["d"] == "up" and s["c"] in ("medium", "high") and s["src"] not in NO_BUY_SRC),
    "insider": ("👥 Insider clusters", lambda s: s["d"] == "up" and s["src"] == "insider" and not insider_no_edge(s)),
    # 🎰 owner 2026-12-18 (after JUNS): tiny strategic-review stocks that suddenly move; €10 each, held 20 days
    "lotto": ("🎰 Strategic-review watch", lambda s: s["d"] == "up" and s["src"] == "lotto"),
}
ONLY = {"insider": "insider", "lotto": "lotto"}  # source traded by ONE portfolio only (never reaches the other rules)
# Per-portfolio exits (default: the module constants). trail None = no profit lock; days = sell after N days.
# 👥 owner 2026-11-20 after the 4-year backtest (3,276 clusters, studies/insider_backtest_report_2026-11-20.txt):
# with -15% / +30% the trades did 0.7% WORSE than small caps; the same signals simply held 90 days did 2.0%
# better (the stop sold 858 trades, often just before they recovered) -> no stop, no target, sold after 90 days.
EXITS = {"insider": {"stop": None, "take": None, "trail": None, "days": 90},
         "lotto": {"stop": None, "take": None, "trail": None, "days": 20}}
# 👥 owner 2026-11-20: "€10 per cluster" — every new cluster is bought, no 10-position cap; when the cash is used up,
# €10 of fresh play money is added ("topped up") so the test keeps growing. Returns are measured on €100 + top-ups.
TOPUP = {"insider": 10.0, "lotto": 10.0}


def base(pf):
    """Money put in: the €100 start plus any top-ups."""
    return START_EUR + pf.get("topup", 0.0)


def curve(pf):
    """Equity history as if €100 were put in (top-ups removed): value ÷ money in at that time × €100.
    Owner 2026-11-22: 11 top-ups made 👥 look like €100 → €227 and the export said −24.6%. Points saved before
    "eqb" existed: money in ≈ the value then, kept between €100 and today's money in (no fake top or drop)."""
    eq = pf.get("eq") or []
    if not pf.get("topup"):
        return eq
    eqb = (pf.get("eqb") or [])[-len(eq):] if eq else []
    n_old = len(eq) - len(eqb)
    bases = [min(max(START_EUR, v), base(pf)) for v in eq[:n_old]] + eqb
    return [round(v / b * START_EUR, 3) for v, b in zip(eq, bases)]


def exits(key):
    e = {"stop": STOP, "take": TAKE, "trail": (TRAIL_START, TRAIL), "days": None}
    e.update(EXITS.get(key, {}))
    return e
# Portfolios that no longer open new trades (still scored; open trades close by their normal rules).
# 🧭 outlook: profit factor 0.31 and -1.5% vs S&P +2.5% after its first week (owner 2026-11-15).
PAUSED = {"outlook": "2026-11-15"}
CLONE = {"calm": "likely", "ext": "likely"}
EXT = {"ext"}       # portfolios that trade on pre-market / after-hours prices too (data_ext)
EXT_SLIP_X = 2.0    # spread multiplier for fills outside regular hours  # a portfolio added later starts as an exact copy of this one (fair comparison)
MOOD_GATED = {"calm": "likely"}  # buys skipped only because of the mood are logged ("⏭️ Skipped")
SRC = {"news": "news", "sec": "SEC", "gov": "US contract", "contract": "contract win", "outlook": "outlook",
       "insider": "insider cluster", "lotto": "🎰 strategic-review move"}
CONF = {"high": "Expected UP", "medium": "Likely UP", "low": "Possibly UP"}


# ---------------------------------------------------------------- engine (pure; used live and in backtests)
# Market data comes from data(tk) -> {"bars": [(ts, open, close, day), ...] regular-session 5-minute bars only,
#                                     "open_end": end of the session in progress (or None)}
# Orders never fill at an alert's own price: they fill at the first regular-session bar that starts at or after
# the decision (its open) — outside market hours that is the next session's opening price.
VERSION = 2  # 2 = real-price fills; older saved portfolios (filled at alert prices) are restarted once


# Trades bought on an alert that later turned out to be wrong: removed once, money back, not counted.
# (id, sha256(ticker)[:16] — the public repo shows no tickers —, from, to [UTC epoch of buy/order], reason)
VOIDS = [
    ("2026-11-09-a", "f5612b5e835a2784", 1794009600, 1794355200,  # Nov 7 00:00 – Nov 11 00:00 UTC
     "wrong alert: the company was BUYING land, not winning a contract"),
    ("2026-11-12-a", "f8b26f7a205c5c49", 1794355200, 1794528000,  # Nov 11 00:00 – Nov 13 00:00 UTC
     "wrong alert: the contract was won by a different company with the same ticker"),
]


def _tkh(tk):
    return hashlib.sha256(tk.encode()).hexdigest()[:16]


def apply_voids(state, now=None):
    """Remove voided trades once (open position or waiting order -> cost back to cash; closed -> dropped) and
    their guesses in the learning log. Returns the number of portfolios changed."""
    now = now or time.time()
    st = state.get("_paper")
    done = st.setdefault("voided", []) if st else []
    n = 0
    for vid, h, t0, t1, why in VOIDS:
        if vid in done:
            continue
        tks = set()
        if st:
            for pf in st["pf"].values():
                tks |= set(pf["open"]) | set(pf.get("pending", {})) | {c["tk"] for c in pf["closed"]}
        tks |= {x.get("tk", "") for x in state.get("_learn", {}).get("p", [])}
        tk = next((t for t in tks if _tkh(t) == h), None)
        if tk is None:
            if st:
                done.append(vid)
            continue
        if st:
            for pf in st["pf"].values():
                hit = False
                pos = pf["open"].get(tk)
                if pos and t0 <= pos["t"] <= t1:
                    pf["open"].pop(tk)
                    pf["cash"] += pos.get("cost", SIZE_EUR)
                    hit = True
                o = pf.get("pending", {}).get(tk)
                if o and t0 <= o.get("t", 0) <= t1:
                    pf["pending"].pop(tk)
                    pf["cash"] += o.get("eur", SIZE_EUR)
                    hit = True
                before = len(pf["closed"])
                pf["closed"] = [c for c in pf["closed"] if not (c["tk"] == tk and t0 <= c["t0"] <= t1)]
                hit |= len(pf["closed"]) != before
                if hit:
                    _log(pf, now, a="void", tk=tk, why=why)
                    n += 1
            done.append(vid)
        lp = state.get("_learn", {}).get("p")
        if lp:
            lp[:] = [x for x in lp if not (x.get("tk") == tk and t0 <= x.get("t", 0) <= t1)]
    return n


def add_portfolios(st, now=None):
    """Portfolios added after the start: an exact copy of their CLONE source (same cash, holdings, history),
    so from today the only difference is the new rule. Others start fresh with €100."""
    for key in PORTFOLIOS:
        if key not in st["pf"]:
            src = st["pf"].get(CLONE.get(key))
            st["pf"][key] = copy.deepcopy(src) if src else _pf()
            st.setdefault("added", {})[key] = int(now or time.time())


def new_state(now):
    return {"v": VERSION, "since": int(now), "pf": {k: _pf() for k in PORTFOLIOS}}


def _pf():
    return {"cash": START_EUR, "open": {}, "pending": {}, "closed": [], "log": []}


def _ny(ts):
    return datetime.fromtimestamp(ts, NY)


def _lean(d):
    return {"lean": d["lean"]} if d.get("lean") else {}


def _log(pf, now, **e):
    pf["log"].append({"t": int(now), **e})
    pf["log"] = pf["log"][-80:]


def slip(d, price):
    """Estimated half-spread + slippage for one fill (fraction of the price)."""
    if (d or {}).get("cur", "USD") != "USD":
        return 0.003
    dv = (d or {}).get("dollar_vol") or 0
    if price < 1 or dv < 1e6:
        return 0.01
    if price < 5 or dv < 10e6:
        return 0.004
    if dv < 100e6:
        return 0.0015
    return 0.0005


def _price_at(data, tk, ts):
    d = data(tk) or {}
    bars = [b for b in d.get("bars", []) if b[0] <= ts]
    return bars[-1][2] if bars else None


def _late(order_t, fill_t):
    """'' (filled within 15 min), 'open' (ordered while the market was shut → next opening price) or minutes waited
    for the first trade of a thin stock (owner 2026-12-08: URSB filled 28 min later in open market was shown as
    'next opening price')."""
    if fill_t - order_t <= 900:
        return ""
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    o, f = datetime.fromtimestamp(order_t, ny), datetime.fromtimestamp(fill_t, ny)
    shut = o.weekday() >= 5 or not ((9, 30) <= (o.hour, o.minute) < (16, 0)) or o.date() != f.date()
    return "open" if shut else int((fill_t - order_t) // 60)


def _first_bar(bars, t):
    for b in bars:
        if b[0] >= t:
            return b
    return None


def _sell(pf, tk, price, at, now, why, data=None):
    pos = pf["open"].pop(tk)
    if data:
        d = data(tk)
        price *= 1 - slip(d, price) * (EXT_SLIP_X if int(at) in (d or {}).get("ext_ts", ()) else 1)
    ret = price / pos["p0"] - 1
    vs = None
    if data and tk != BENCH:
        b0, b1 = _price_at(data, BENCH, pos["t"]), _price_at(data, BENCH, at)
        if b0 and b1:
            vs = round(ret - (b1 / b0 - 1), 4)
    eur = pos["eur"] * (1 + ret) * (1 - FEE)
    pf["cash"] += eur
    pf["closed"].append({"tk": tk, "ret": round(ret, 4), "eur": round(eur - pos.get("cost", SIZE_EUR), 3), "t0": pos["t"],
                         "t": int(at), "why": why, "src": pos["src"], "vs": vs})
    pf["closed"] = pf["closed"][-300:]
    _log(pf, now, a="sell", tk=tk, ret=round(ret, 4), why=why, p=price, at=int(at))


def _refund(pf, o, now, tk):
    """A waiting order is cancelled: its money goes back to cash, and play money added just for it (top-up) is
    taken back out, so cancelled orders never leave idle top-up cash that dilutes the return (2026-11-23: €100
    idle after 10 'not chasing' cancels)."""
    pf["cash"] += o.get("eur", SIZE_EUR)
    back = min(o.get("topup", 0.0), pf.get("topup", 0.0), max(pf["cash"], 0.0))
    if back > 1e-9:
        pf["cash"] -= back
        pf["topup"] = pf.get("topup", 0.0) - back
        _log(pf, now, a="untopup", tk=tk, eur=round(back, 2))


def on_signal(st, sig, now=None):
    """sig: {"tk","src","d","c","p0"} (learn.record format). Places orders in every portfolio; they fill in step()."""
    now = now or time.time()
    sig = dict(sig, mood=sig.get("mood", st.get("mood")))
    add_portfolios(st, now)  # a new portfolio must start as a copy, never as an empty one
    for key, (_, rule) in PORTFOLIOS.items():
        pf = st["pf"].setdefault(key, _pf())
        pf.setdefault("pending", {})
        tk = sig["tk"]
        only = [k for k, v in ONLY.items() if v == sig.get("src")]
        if (only and key not in only) or (not only and key in ONLY):
            continue
        if sig["d"] == "down" and sig["c"] in ("medium", "high"):
            if tk in pf["open"] and "exit" not in pf["open"][tk]:
                pf["open"][tk]["exit"] = {"t": int(now), "why": "DOWN call"}
            elif tk in pf["pending"]:
                o = pf["pending"].pop(tk)
                _refund(pf, o, now, tk)
                _log(pf, now, a="cancel", tk=tk, why="DOWN call before the order filled")
        else:
            size = TOPUP.get(key) or (SIZE_STRONG_EUR if sig["c"] == "high" else SIZE_EUR)
            # owner 2026-12-08 ("3. proceed"): no buys on markets Trading 212 doesn't offer (they don't count anyway)
            wants = (rule(sig) and t212_ok(tk) and key not in PAUSED and tk not in pf["open"]
                     and tk not in pf["pending"])
            add = 0.0
            if wants and key in TOPUP and pf["cash"] < size - 1e-9:
                add = size - max(pf["cash"], 0.0)
                pf["cash"] += add
                pf["topup"] = pf.get("topup", 0.0) + add
                _log(pf, now, a="topup", tk=tk, eur=round(add, 2))
            if (wants and (key in TOPUP or len(pf["open"]) + len(pf["pending"]) < MAX_OPEN)
                    and pf["cash"] >= size - 1e-9):
                pf["cash"] -= size  # reserved until the order fills
                pf["pending"][tk] = {"t": int(now), "src": sig["src"], "c": sig["c"], "alert_p": sig.get("p0"), "eur": size}
                if sig.get("lean"):
                    pf["pending"][tk]["lean"] = sig["lean"]   # insider: the post's own 🔮 words, not CONF
                if add:
                    pf["pending"][tk]["topup"] = round(add, 2)   # taken back if the order is cancelled
                _log(pf, now, a="order", tk=tk, src=sig["src"], c=sig["c"], eur=size, **_lean(sig))
            elif (key in MOOD_GATED and not rule(sig) and PORTFOLIOS[MOOD_GATED[key]][1](sig)
                  and tk not in pf["open"] and tk not in pf["pending"]):
                _log(pf, now, a="skip", tk=tk, why="market mood defensive")


def step(st, now, data, data_ext=None):
    """Fill waiting orders and apply exits, using only regular-session prices up to `now`
    (⏰ EXT portfolios: data_ext, which also has pre-market / after-hours bars)."""
    data_all = data
    for key, pf in st["pf"].items():
        data = data_ext if (key in EXT and data_ext) else data_all
        ex = exits(key)
        pf.setdefault("pending", {})
        for tk, o in list(pf["pending"].items()):
            d = data(tk)
            bars = [b for b in (d or {}).get("bars", []) if b[0] <= now]
            b = _first_bar(bars, o["t"])
            size = o.get("eur", SIZE_EUR)
            if b:
                pf["pending"].pop(tk)
                fill = b[1] * (1 + slip(d, b[1]) * (EXT_SLIP_X if b[0] in (d or {}).get("ext_ts", ()) else 1))
                ap = o.get("alert_p")
                if ap and fill > ap * (1 + CHASE):
                    _refund(pf, o, now, tk)
                    _log(pf, now, a="cancel", tk=tk, at=int(b[0]),
                         why=f"price already {(fill / ap - 1) * 100:+.0f}% above the alert price — not chasing it")
                    continue
                pf["open"][tk] = {"p0": fill, "eur": size * (1 - FEE), "cost": size, "t": int(b[0]), "day": b[3],
                                  "src": o["src"], "c": o["c"]}
                _log(pf, now, a="buy", tk=tk, p=fill, at=int(b[0]), src=o["src"], c=o["c"], eur=size,
                     late=_late(o["t"], b[0]), **_lean(o))
            elif now - o["t"] > 7 * 86400:
                pf["pending"].pop(tk)
                _refund(pf, o, now, tk)
                _log(pf, now, a="cancel", tk=tk, why="no trading for 7 days")
        for tk, pos in list(pf["open"].items()):
            d = data(tk)
            if not d:
                continue
            bars = [b for b in d.get("bars", []) if pos["t"] < b[0] <= now]
            if "exit" in pos:  # decided earlier (DOWN call / stop / target): next available price
                b = _first_bar(bars, pos["exit"]["t"])
                if b:
                    _sell(pf, tk, b[1], b[0], now, pos["exit"]["why"], data)
                continue
            # live exits: only bars not looked at before (the high since the buy is kept in the position)
            peak = pos.get("hi", pos["p0"])
            stop, take, tr, days = ex["stop"], ex["take"], ex["trail"], ex["days"]
            for i, b in enumerate(bars):
                if b[0] <= pos.get("seen", 0):
                    continue
                ret = b[2] / pos["p0"] - 1
                peak = max(peak, b[2])
                trail = bool(tr) and peak / pos["p0"] - 1 >= tr[0] and b[2] <= peak * (1 - tr[1])
                old = bool(days) and b[0] - pos["t"] >= days * 86400
                hit_stop = stop is not None and ret <= stop
                hit_take = take is not None and ret >= take
                if hit_stop or hit_take or trail or old:
                    why = (f"stop {stop * 100:.0f}%".replace("-", "−") if hit_stop else
                           f"take profit +{take * 100:.0f}%" if hit_take else
                           f"held {days} days (time limit)" if old else
                           f"profit lock: was up {(peak / pos['p0'] - 1) * 100:+.1f}%, fell {tr[1] * 100:.0f}% from the high")
                    nxt = bars[i + 1] if i + 1 < len(bars) else None
                    if nxt:
                        _sell(pf, tk, nxt[1], nxt[0], now, why, data)
                    else:
                        pos.update(hi=peak, seen=b[0], exit={"t": int(b[0]) + 1, "why": why})
                    break
                pos["hi"], pos["seen"] = peak, b[0]


def _peak(data, tk, pos, now):
    d = data(tk) or {}
    return max([pos["p0"], pos.get("hi", 0)] + [b[2] for b in d.get("bars", []) if pos["t"] <= b[0] <= now])


def _age(sec):
    h = sec / 3600
    return f"{h * 60:.0f} min" if h < 1 else f"{h:.0f}h" if h < 48 else f"{h / 24:.0f} days"


def _put_in(pf):
    """' on €100 + €20 added' for a topped-up portfolio, else ''."""
    return f" on €{START_EUR:.0f} + €{pf['topup']:.0f} added" if pf.get("topup") else ""


def _now_val(pf, key, now, data):
    v = value(pf, now, data)
    extra = f" ({(v / base(pf) - 1) * 100:+.1f}% on €{base(pf):.0f} put in)" if pf.get("topup") else ""
    return f"{PORTFOLIOS[key][0].split()[0]} €{v:.2f}{extra}"


def _pct(x):
    return f"{x * 100:+.1f}%" if abs(x) >= 0.0005 else "±0.0%"


def _local(ts, fmt="%a %H:%M"):
    """Owner's time zone (watchlist timezone, e.g. Europe/Vilnius → LT)."""
    try:
        import extras
        return extras.fmt_local(datetime.fromtimestamp(ts, NY), fmt)
    except Exception:
        return datetime.fromtimestamp(ts, NY).strftime(fmt) + " NY"


def _last(data, tk, now):
    d = data(tk) or {}
    bars = [b for b in d.get("bars", []) if b[0] <= now]
    return bars[-1][2] if bars else None


def value(pf, now, data):
    v = pf["cash"] + sum(o.get("eur", SIZE_EUR) for o in pf.get("pending", {}).values())
    for tk, pos in pf["open"].items():
        p = _last(data, tk, now) or pos["p0"]
        v += pos["eur"] * p / pos["p0"]
    return v


def _bench(st, now, data):
    """€ value of the S&P 500 benchmark: bought at the first regular-session price after the start."""
    if not st.get("bench_p0"):
        d = data(BENCH) or {}
        b = _first_bar([x for x in d.get("bars", []) if x[0] <= now], st["since"])
        if not b:
            return None
        st["bench_p0"] = b[1]
    p = _last(data, BENCH, now)
    return START_EUR * (1 - FEE) * p / st["bench_p0"] if p else None


def _when(e):
    at = e.get("at")
    return f" ({_local(at)})" if at else ""


def _late_text(late):
    if late is True or late == "open":          # True = older log entries
        return " — next opening price"
    if late:
        return f" — first trade {late} min after the order (thinly traded)"
    return ""


def _conf(e):
    """Confidence words; insider trades show the post's own 🔮 verdict (older entries: CONF)."""
    return html.escape(e.get("lean") or CONF.get(e["c"], e["c"]))


def _line(e, names):
    tk = html.escape(e["tk"])
    if e["a"] == "order":
        return (f"⏳ BUY order <b>${tk}</b> €{e.get('eur', SIZE_EUR):.0f} — {SRC.get(e['src'], e['src'])}, {_conf(e)}; "
                f"fills at the next real market price (if the market is closed: the next opening price) {names}")
    if e["a"] == "buy":
        return (f"🟢 Bought <b>${tk}</b> €{e.get('eur', SIZE_EUR):.0f} at {e['p']:,.4g}{_when(e)}"
                f"{_late_text(e.get('late'))} ({SRC.get(e['src'], e['src'])}, "
                f"{_conf(e)}) {names}")
    if e["a"] == "skip":
        return f"⏭️ Skipped <b>${tk}</b> ({html.escape(e['why'])}) {names}"
    if e["a"] == "void":
        return f"↩️ Trade removed <b>${tk}</b> ({html.escape(e['why'])}) — money back, not counted {names}"
    if e["a"] == "cancel":
        return f"✖️ Order cancelled <b>${tk}</b> ({html.escape(e['why'])}) {names}"
    if e["a"] == "topup":
        return f"➕ Added €{e.get('eur', 0):.0f} play money (cash ran out before buying <b>${tk}</b>) {names}"
    if e["a"] == "untopup":
        if e.get("note"):     # one-off correction of several orders (2026-11-23)
            return f"➖ Took back €{e.get('eur', 0):.0f} play money ({html.escape(e['note'])}) {names}"
        return f"➖ Took back €{e.get('eur', 0):.0f} play money (order for <b>${tk}</b> cancelled) {names}"
    if e["a"] != "sell" or "ret" not in e:
        return f"· {html.escape(str(e['a']))} <b>${tk}</b> {names}"
    return (f"{'✅' if e['ret'] > 0 else '❌'} Sold <b>${tk}</b> {_pct(e['ret'])} at {e['p']:,.4g}{_when(e)} "
            f"({html.escape(e['why'])}) {names}")


def trade_lines(st, since, short=True):
    """Trades recorded after `since`, merged across portfolios: [(t, text)]."""
    trades = {}
    for key, (name, _) in PORTFOLIOS.items():
        for e in st["pf"][key]["log"]:
            if e["t"] > since:
                k = (e["t"] // 60, e["a"], e["tk"], round(e.get("ret", 0), 3))
                trades.setdefault(k, [e, []])[1].append(name.split()[0] if short else name)
    filled = {e["tk"] for e, _ in trades.values() if e["a"] in ("buy", "cancel")}
    return [(e["t"], _line(e, "".join(n) if short else "· " + " · ".join(n))) for k, (e, n) in sorted(trades.items())
            if not (e["a"] == "order" and e["tk"] in filled)]  # order already filled/cancelled: show only that


# Owner 2026-12-08 ("3. do it"): real money is moving to Trading 212, so the record that counts is the trades T212
# could have made. Exchanges T212 doesn't offer (contracts.WHERE ❌ for T212 + NOT_ON_PLATFORMS): ASX, Hong Kong,
# Tokyo, Toronto/TSX-V, Shanghai/Shenzhen, India, Taiwan, Korea. Those trades still move the pretend money, but the
# stats line and the real-money rule leave them out. Unknown suffix = counted (US class shares like BRK.B).
NOT_T212 = {"AX", "HK", "T", "TO", "V", "SS", "SZ", "NS", "BO", "TW", "TWO", "KS", "KQ"}


def t212_ok(tk):
    return "." not in tk or tk.rsplit(".", 1)[1].upper() not in NOT_T212


def counted(pf):
    """Closed trades that count for the record (on markets Trading 212 offers)."""
    return [x for x in pf["closed"] if t212_ok(x.get("tk") or "")]


def stats(pf):
    left_out = len(pf["closed"]) - len(counted(pf))
    c = counted(pf)
    if not c:
        return (f"   🚫 {left_out} closed trade(s) on markets Trading 212 doesn't offer — not counted" if left_out else "")
    wins = [x["ret"] for x in c if x["ret"] > 0]
    loss = [x["ret"] for x in c if x["ret"] <= 0]
    pfac = sum(wins) / -sum(loss) if loss and sum(loss) < 0 else None
    vs = [x["vs"] for x in c if x.get("vs") is not None]
    out = (f"   {len(wins)}/{len(c)} won · avg trade {sum(x['ret'] for x in c) / len(c) * 100:+.1f}%"
           + (f" · vs S&P {sum(vs) / len(vs) * 100:+.1f}%/trade" if vs else "")
           + (f" · profit factor {pfac:.2f}" if pfac is not None else ""))
    if left_out:
        out += f" · 🚫 {left_out} trade(s) on markets Trading 212 doesn't offer not counted"
    if len(c) < 30:
        out += f" · <i>only {len(c)} closed trades — too early to judge (30+ needed)</i>"
    return out


def drawdown(eq, start=START_EUR):
    """Worst drop from a previous top (≤ 0, fraction) over an equity history; None with < 2 points."""
    if len(eq or []) < 2:
        return None
    mdd, peak = 0.0, start
    for v in eq:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    return mdd


def _dd(eq, start=START_EUR):
    d = drawdown(eq, start)
    return f" · 📉 worst drop {round(d * 100, 1) + 0.0:.1f}%" if d is not None else ""  # + 0.0: no "-0.0"


def snapshot(st, now, data):
    """Equity history for the worst drop (one point per hourly check / report), also for the S&P benchmark."""
    for pf in st["pf"].values():
        eq = pf.setdefault("eq", [])
        eq.append(round(value(pf, now, data), 3))
        del eq[:-1000]
        if pf.get("topup") or "eqb" in pf:
            eqb = pf.setdefault("eqb", [])
            eqb.append(round(base(pf), 2))
            del eqb[:-1000]
    bv = _bench(st, now, data)
    if bv:
        be = st.setdefault("bench_eq", [])
        be.append(round(bv, 3))
        del be[:-1000]


# The owner's rule (agreed 2026-11-12): no real money on bot calls until a practice portfolio has 30+ closed trades
# AND is ahead of the S&P (value and average trade); stop again if it falls 15% from its own top.
RULE_TRADES, RULE_STOP = 30, -0.15


def money_rule(st, now, data):
    """One line: does any practice portfolio pass the real-money rule yet?"""
    bv = _bench(st, now, data) or START_EUR
    best, ok, paused = None, [], []
    for key, (name, _) in PORTFOLIOS.items():
        pf = st["pf"].get(key)
        if not pf:
            continue
        v = value(pf, now, data)
        cl = counted(pf)                         # only trades Trading 212 could have made (2026-12-08)
        vs = [x["vs"] for x in cl if x.get("vs") is not None]
        v100 = v / base(pf) * START_EUR          # as if €100 were put in (top-ups removed)
        eq = curve(pf) + [v100]
        off_top = v100 / max([START_EUR] + eq) - 1
        if len(cl) >= RULE_TRADES and v > bv and vs and sum(vs) / len(vs) > 0:
            (paused if off_top <= RULE_STOP else ok).append((name.split()[0], len(cl), v, off_top))
        if best is None or (len(cl), v) > (best[1], best[2]):
            best = (name.split()[0], len(cl), v)
    head = ("💶 <b>Real-money rule</b> (30+ closed trades on Trading 212 markets and ahead of the S&P; "
            "stop at −15% from the top): ")
    if ok:
        return head + "✅ " + ", ".join(f"{n} passes ({c} trades, €{v:.2f} vs S&P €{bv:.2f})" for n, c, v, _ in ok) + \
            " — start small; the rule is checked again every day"
    if paused:
        return head + "⏸️ " + ", ".join(f"{n} paused ({d * 100:.0f}% from its top)" for n, _, _, d in paused)
    if best:
        return head + (f"❌ not yet — most trades: {best[0]} {best[1]}/{RULE_TRADES} closed, €{best[2]:.2f} vs S&P "
                       f"€{bv:.2f}. Real money only on your own judgment.")
    return head + "❌ not yet"


def report(st, now, data, title):
    d0 = _ny(st["since"]).strftime("%b %d")
    lines = [f"🧪 <b>{html.escape(title)}</b>", f"<i>Pretend €100 each, started {d0}. Simulation, not advice.</i>"]
    for key, (name, _) in PORTFOLIOS.items():
        pf = st["pf"][key]
        v = value(pf, now, data)
        won = sum(1 for c in pf["closed"] if c["ret"] > 0)
        wait = len(pf.get("pending", {}))
        lines.append(f"{name}: <b>€{v:.2f}</b> ({(v / base(pf) - 1) * 100:+.1f}%{_put_in(pf)}) · {len(pf['open'])} open"
                     + (f" · {wait} waiting for the open" if wait else "") + f" · {len(pf['closed'])} closed"
                     + (f" ({won} won)" if pf["closed"] else "") + _dd(curve(pf)))
        if stats(pf):
            lines.append(stats(pf))
    bv = _bench(st, now, data)
    if bv:
        lines.append(f"📊 S&P 500 (SPY): €{bv:.2f} ({(bv / START_EUR - 1) * 100:+.1f}%){_dd(st.get('bench_eq'), START_EUR * (1 - FEE))}"
                     " — the number to beat")
    if st.get("mood_line"):
        lines.append(st["mood_line"])
    if st.get("ib", {}).get("line"):
        lines.append(st["ib"]["line"])
    try:
        st["money_line"] = money_rule(st, now, data)    # also shown short in the 🔭 morning list (💼 channel)
        lines.append(st["money_line"])
    except Exception as e:
        log.warning("Practice money rule failed: %s", type(e).__name__)
    tl = trade_lines(st, now - 86400)
    if tl:
        lines.append("<b>Last 24h:</b>")
        lines += [x for _, x in tl[:30]] + ([f"… and {len(tl) - 30} more"] if len(tl) > 30 else [])
    lines.append(f"<i>Rules: €{SIZE_STRONG_EUR:.0f} per Expected-UP call, €{SIZE_EUR:.0f} per Likely-UP call, max {MAX_OPEN} open, "
                 f"no buy if the price is already {CHASE * 100:.0f}%+ above the alert; real market prices only (outside market hours: "
                 f"the next opening price) minus an estimated spread; sold live (checked every 5 min) by the profit lock "
                 f"(from +{TRAIL_START * 100:.0f}%, a {TRAIL * 100:.0f}% drop from the high), "
                 f"at −8% / +15%, or on a DOWN call; no time limit; 0.15% fee each way; currency moves ignored. "
                 f"🌡️ Mood-filtered = 👍 but no new buys while the market mood is defensive. "
                 f"👥 Insider clusters = every insider cluster buy, held 90 days: no stop, no target, no profit "
                 f"lock (a 4-year backtest: stops cut the edge; holding beat small caps by ~2% per trade).</i>")
    return "\n".join(lines)


# Owner 2026-12-08: the hourly statement listed all 55 👥 holdings (2 lines each) — "causes a long read". Above
# COMPACT_OVER holdings it shows a summary + 3 best / 3 worst; the full list only in Monday's first statement.
COMPACT_OVER = 8


def _compact(items):
    """items: [(tk, return, line)] → summary lines."""
    up = sum(1 for _, r, _ in items if r > 0)
    srt = sorted(items, key=lambda x: x[1])
    f = lambda xs: ", ".join(f"${html.escape(t)} {_pct(r)}" for t, r, _ in xs)
    out = [f"   📋 {len(items)} holdings: {up} up · {len(items) - up} down or flat (full list: Mondays)",
           f"   🟢 best: {f(srt[::-1][:3])}", f"   🔴 worst: {f(srt[:3])}"]
    return out + [ln for _, _, ln in items if "selling at the next price" in ln]


def account(st, key, now, data, full=False):
    """Broker-style view of one portfolio: total value, cash, money in stocks, each holding (compact when many)."""
    name = PORTFOLIOS[key][0] + (f" (paused since {PAUSED[key]}: no new trades)" if key in PAUSED else "")
    pf = st["pf"][key]
    cash = pf["cash"]
    reserved = sum(o.get("eur", SIZE_EUR) for o in pf.get("pending", {}).values())
    rows, stock_val, items = [], 0.0, []
    for tk, pos in sorted(pf["open"].items(), key=lambda x: x[1]["t"]):
        p = _last(data, tk, now) or pos["p0"]
        mv = pos["eur"] * p / pos["p0"]
        stock_val += mv
        pl = mv - pos.get("cost", SIZE_EUR)
        hi = _peak(data, tk, pos, now)
        ex = exits(key)
        if "exit" in pos:
            plan = "selling at the next price"
        else:
            sell = ([f"stop ≤{pos['p0'] * (1 + ex['stop']):,.4g}"] if ex["stop"] is not None else []) + \
                   ([f"target ≥{pos['p0'] * (1 + ex['take']):,.4g}"] if ex["take"] is not None else [])
            tr = ex["trail"]
            if tr and hi / pos["p0"] - 1 >= tr[0]:
                sell.insert(0, f"🔒 profit lock ≤{hi * (1 - tr[1]):,.4g}")
            elif tr:
                sell.append(f"profit lock from ≥{pos['p0'] * (1 + tr[0]):,.4g}")
            if ex["days"]:
                sell.append(f"time limit {_local(pos['t'] + ex['days'] * 86400, '%b %d')}")
            plan = "sells at: " + " · ".join(sell) + f" · held {_age(now - pos['t'])}"
        rows.append(f"   • <b>${html.escape(tk)}</b> €{mv:.2f} ({pl:+.2f}, {_pct(p / pos['p0'] - 1)}) · "
                    f"bought {pos['p0']:,.4g} ({_local(pos['t'])}) → now {p:,.4g} · high {hi:,.4g}\n"
                    f"     {plan}")
        items.append((tk, p / pos["p0"] - 1, rows[-1]))
    if not full and len(items) > COMPACT_OVER:
        rows = _compact(items)
    for tk in sorted(pf.get("pending", {})):
        rows.append(f"   • ⏳ <b>${html.escape(tk)}</b> €{pf['pending'][tk].get('eur', SIZE_EUR):.0f} buy order waiting for the market price")
    total = cash + reserved + stock_val
    realized = sum(c["eur"] for c in pf["closed"])
    invested = sum(p.get("cost", SIZE_EUR) for p in pf["open"].values())
    head = (f"{name}: <b>€{total:.2f}</b> ({_pct(total / base(pf) - 1)}{_put_in(pf)}){_dd(curve(pf))}\n"
            f"   💵 Free cash €{cash:.2f}" + (f" · ⏳ reserved €{reserved:.0f}" if reserved else "")
            + (f" · 📈 in stocks €{stock_val:.2f}" if pf["open"] else "") + (f" (invested €{invested:.0f}, {stock_val - invested:+.2f})" if invested else "")
            + (f"\n   ✔️ Closed trades: {len(pf['closed'])}, profit {realized:+.2f} €" if pf["closed"] else "")
            + (f"\n   💶 Money put in <b>€{base(pf):.2f}</b> (€{START_EUR:.0f} start + €{pf['topup']:.2f} added)"
               f" · balance now <b>€{total:.2f}</b> · result <b>{total - base(pf):+.2f} €</b>"
               if pf.get("topup") else ""))
    if not rows:
        return head + "\n   <i>no positions — all in cash</i>"
    return head + "\n" + "\n".join(rows)


# ---------------------------------------------------------------- live tracker
_state_ref = None


# Scored in the 🎓 review but never traded: adding them would change the portfolios' rules mid-measurement.
NOT_TRADED = {"salesignal", "premarket"}  # insider: traded only by 👥 (ONLY), since 2026-11-15


def record(sig):
    """Called by learn.record for every saved up/down call."""
    if not ON or _state_ref is None or sig.get("src") in NOT_TRADED:
        return
    try:
        on_signal(_state_ref, sig)
    except Exception as e:
        log.warning("Practice portfolio signal failed: %s", type(e).__name__)


def _ext_kind(t):
    """'reg' 09:30-16:00, 'ext' 04:00-09:30 / 16:00-20:00 (weekdays, New York), else None (overnight / weekend)."""
    n = _ny(t)
    if n.weekday() >= 5 or not 4 <= n.hour < 20:
        return None
    return "reg" if (9, 30) <= (n.hour, n.minute) < (16, 0) else "ext"


def parse_chart(r, ext=False):
    """Yahoo chart result -> data dict for the engine. Regular session only, or with ext=True (a chart fetched with
    includePrePost) also pre-market / after-hours bars of US stocks, listed in "ext_ts"."""
    from zoneinfo import ZoneInfo
    meta = r.get("meta") or {}
    tz = ZoneInfo(meta.get("exchangeTimezoneName") or "America/New_York")
    q = (r.get("indicators") or {}).get("quote", [{}])[0]
    bars = [(t, o, c, datetime.fromtimestamp(t, tz).strftime("%Y-%m-%d"))
            for t, o, c in zip(r.get("timestamp") or [], q.get("open") or [], q.get("close") or []) if o and c]
    ext_ts = set()
    if ext:
        us = (meta.get("currency") or "USD") == "USD"
        kinds = {b[0]: (_ext_kind(b[0]) if us else "reg") for b in bars}
        bars = [b for b in bars if kinds[b[0]]]
        ext_ts = {t for t, k in kinds.items() if k == "ext"}
    vol = {}
    for t, c, v in zip(r.get("timestamp") or [], q.get("close") or [], q.get("volume") or []):
        if c and v and t not in ext_ts:
            day = datetime.fromtimestamp(t, tz).strftime("%Y-%m-%d")
            vol[day] = vol.get(day, 0) + c * v
    days = sorted(vol)[:-1] or sorted(vol)  # full days only (today is partial)
    reg = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    now = time.time()
    open_end = reg.get("end") if reg.get("start", 0) <= now < reg.get("end", 0) else None
    return {"bars": bars, "open_end": open_end, "live": True, "cur": meta.get("currency") or "USD",
            "dollar_vol": sum(vol[d] for d in days) / len(days) if days else 0, "ext_ts": ext_ts}


class Tracker:
    def __init__(self, get_json, send, live_trades=False):
        self.get_json = get_json
        self.send = send
        self.live_trades = live_trades  # own channel: hourly trade updates while the market is open
        self.last = 0.0
        self.cache = {}
        self.cache_ext = {}
        self.mirror = ibkr.Mirror(send) if ibkr and ibkr.enabled() else None  # 🏦 IBKR paper (server only)

    @staticmethod
    def enabled():
        return ON and NY is not None

    def attach(self, state):
        global _state_ref
        if state.get("_paper", {}).get("v") != VERSION:
            state["_paper"] = new_state(time.time())
        _state_ref = state["_paper"]
        add_portfolios(_state_ref)
        try:
            apply_voids(state)
        except Exception as e:
            log.warning("Practice portfolio: removing a voided trade failed (%s)", type(e).__name__)

    def data(self, tk):
        hit = self.cache.get(tk)
        if hit and time.time() - hit[0] < 240:
            return hit[1]
        try:
            r = self.get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{tk}?range=5d&interval=5m")
            d = parse_chart(r["chart"]["result"][0])
        except Exception:
            d = None
        self.cache[tk] = (time.time(), d)
        return d

    def data_ext(self, tk):
        """Like data(), with pre-market / after-hours bars (for the ⏰ EXT portfolios)."""
        hit = self.cache_ext.get(tk)
        if hit and time.time() - hit[0] < 240:
            return hit[1]
        try:
            r = self.get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{tk}?range=5d&interval=5m"
                              f"&includePrePost=true")
            d = parse_chart(r["chart"]["result"][0], ext=True)
        except Exception:
            d = None
        self.cache_ext[tk] = (time.time(), d)
        return d

    def _trades_now(self, st, now):
        """Every buy / sell / cancel is posted right away (with sound), not only in the hourly statement."""
        new = trade_lines(st, st.get("live_posted", st["since"]), short=False)
        new = [(t, x) for t, x in new if not x.startswith("⏳")]  # orders: shown once they fill or are cancelled
        # ➕ top-ups: only in the hourly statement (owner 2026-11-22: 11 separate "Added €10" posts in one night)
        new = [(t, x) for t, x in new if not x.startswith("➕")]
        if not new:
            return False
        vals = " · ".join(_now_val(st["pf"][k], k, now, self.data) for k in PORTFOLIOS)
        text = "🧪 <b>Practice trade</b>\n" + "\n".join(x for _, x in new[:10]) + f"\n<i>Now: {vals}</i>"
        if self.send(text, False):
            st["live_posted"] = new[-1][0]
        return True

    @staticmethod
    def _groups(st):
        """Portfolios with exactly the same cash and holdings are shown once ("💪 = 👍")."""
        groups = []
        for key in PORTFOLIOS:
            pf = st["pf"][key]
            sig = (round(pf["cash"], 4), tuple(sorted(pf["open"])), tuple(sorted(pf.get("pending", {}))),
                   len(pf["closed"]))
            for g in groups:
                if g[0] == sig:
                    g[1].append(key)
                    break
            else:
                groups.append((sig, [key]))
        return [keys for _, keys in groups]

    def _post(self, st, now, label):
        """Hourly account statement (every market hour), silent; trades were already posted when they happened."""
        new = trade_lines(st, st.get("posted", st["since"]), short=False)
        parts = [f"🧪 <b>Practice account · {label}</b>"]
        wk = _ny(now).strftime("%G-%V")
        full = _ny(now).weekday() == 0 and st.get("full_wk") != wk      # Monday's first statement: every holding
        if full:
            st["full_wk"] = wk
        for keys in self._groups(st):
            txt = account(st, keys[0], now, self.data, full=full)
            if len(keys) > 1:
                same = " = ".join(PORTFOLIOS[k][0] for k in keys)
                txt = txt.replace(PORTFOLIOS[keys[0]][0] + ":", same + " <i>(same trades so far)</i>:", 1)
            parts.append(txt)
        bv = _bench(st, now, self.data)
        if bv:
            parts.append(f"📊 Same €100 in the S&P 500: <b>€{bv:.2f}</b> ({(bv / START_EUR - 1) * 100:+.1f}%)"
                         f"{_dd(st.get('bench_eq'), START_EUR * (1 - FEE))} — the number to beat")
        if st.get("mood_line"):
            parts.append(st["mood_line"])
        if st.get("ib", {}).get("line"):
            parts.append(st["ib"]["line"])
        if new:
            tl = [x for _, x in new[:10]] + ([f"… and {len(new) - 10} more"] if len(new) > 10 else [])
            parts.append("<b>Trades since the last statement:</b>\n" + "\n".join(tl))
        else:
            parts.append("<i>No trades since the last statement.</i>")
        text = "\n\n".join(parts)
        # no cutting: bot.send_telegram splits long texts into parts at line ends (2026-11-23: with 17 👥 holdings
        # the statement passed 4,000 chars and the end — S&P line, IBKR line, trades — was cut to "…")
        if self.send(text, True) and new:
            st["posted"] = new[-1][0]

    def check(self, state):
        self.attach(state)
        st = state["_paper"]
        now = time.time()
        changed = False
        if mood:
            try:
                m = mood.get(state, self.get_json, now)
                st["mood"], st["mood_line"] = (m or {}).get("status"), mood.line(m) if m else None
            except Exception as e:
                log.warning("Market mood failed: %s", type(e).__name__)
        busy = any(pf["open"] or pf.get("pending") for pf in st["pf"].values())
        if busy and now - self.last >= CHECK_SECONDS:
            self.last = now
            step(st, now, self.data, self.data_ext)
            changed = True
        if self.live_trades:
            changed |= self._trades_now(st, now)
        if self.mirror:
            try:
                changed |= self.mirror.sync(st)
            except Exception as e:
                log.warning("IBKR mirror sync failed: %s", type(e).__name__)
        et = _ny(now)
        hm = et.strftime("%H:%M")
        if self.live_trades and et.weekday() < 5:
            slot = None
            if "09:36" <= hm < "10:00":
                slot = et.strftime("%Y-%m-%d open")
                label = f"market open (09:30 New York = {_local(et.replace(minute=30, second=0).timestamp(), '%H:%M')})"
            elif 10 <= et.hour <= 16:
                slot, label = et.strftime("%Y-%m-%d %H"), f"{et.strftime('%H:00')} New York = {_local(et.replace(minute=0).timestamp(), '%H:%M')}"
            if slot and st.get("hour_slot") != slot:
                st["hour_slot"] = slot
                changed = True
                step(st, now, self.data, self.data_ext)
                snapshot(st, now, self.data)
                self._post(st, now, label)
        day = et.strftime("%Y-%m-%d")
        if et.weekday() < 5 and et.strftime("%H:%M") >= REPORT_NY and st.get("rep") != day:
            st["rep"] = day
            step(st, now, self.data, self.data_ext)
            snapshot(st, now, self.data)
            self.send(report(st, now, self.data, f"Practice portfolio · {et.strftime('%a %b %d')}"), True)
            changed = True
        return changed
