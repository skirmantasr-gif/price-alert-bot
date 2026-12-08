"""🎲 Options context for watchlist stocks (CBOE delayed quotes, free, ~15 min late).

What is shown and why (owner, 2026-11-12: "price can depend on option due date"):
  - next MONTHLY expiry (3rd Friday) and days left: the big expiries where many contracts close
  - expected move: the at-the-money straddle price for the next expiry (the market's own estimate of the swing)
  - max pain: the price at which option holders would lose the most at that expiry. Popular, but a WEAK
    forecaster; shown as context only
  - call wall / put wall: strikes with the most open contracts above / below the price; on expiry day prices
    often close near big strikes ("pinning": Ni, Pearson & Poteshman 2005 - real but small)
  - put/call open-interest ratio
  - unusual activity: contracts trading far above existing open positions (new bets; can be buys OR sells)
Used in: ☀️ daily check (expiry week), price / volume alerts (≤ 5 days before a monthly expiry), 📊 earnings
patterns (expected move vs past moves), 🧭 hourly outlook (AI input), quiet 🎲 unusual-activity alerts,
🎲 lean: today's unusual call vs put money gives "expect a RISE / FALL until <expiry>", every lean is
scored at that date (owner 2026-11-20); 📼 HistoryWatch: one snapshot per trading day for watchlist stocks with an FDA date ahead (owner 2026-11-20: free
sources have no past option chains, so we keep our own to compare the next PDUFA against).
GitHub only; every failure is silent for the caller (returns None)."""
import calendar
import html
import json
import logging
import math
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

log = logging.getLogger("bot")
ON = os.environ.get("OPTIONS", "true").lower() == "true"
URL = "https://cdn-api.cboe.com/api/global/delayed_quotes/options/{}.json"
CACHE_SECONDS = 1800
NEAR_DAYS = 5                 # alerts get the options line this close to a monthly expiry
UNUSUAL_MIN_VOL = 500         # contracts
UNUSUAL_VOL_OI = 2.0          # today's volume vs existing open interest
UNUSUAL_MIN_USD = 100_000     # premium traded
UNUSUAL_SECONDS = 1800
POST_GAP = 3600               # one 🎲 message per stock per hour at most (owner 2026-11-20: ORCL posted 4× in an hour)
LEAN_SHARE = 0.65             # calls (or puts) >= 65% of today's unusual premium = a lean
LEAN_MAX_DAYS = 60            # longer-dated contracts are mostly hedges / long-term bets: left out of the lean
LEAN_MIN_DAYS = 3             # expiring this week = mostly closing / rolling old positions, not new bets
LEAN_MAX_AWAY = 0.20          # strikes more than 20% from the price (crash insurance, lottery calls): left out too
MAX_BYTES = 30_000_000
_SYM = re.compile(r"^([A-Z.]+?)(\d{6})([CP])(\d{8})$")
_cache = {}                   # symbol -> (time, summary or None)


def _get(url, timeout=20):
    # CBOE answers 403 without a Referer since 2026-11-20 (seen from the server and the Mac)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; price-alert-bot/1.0)",
                                               "Referer": "https://www.cboe.com/"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("response too large")
    return data


LAST_TS = {}                    # symbol -> CBOE's own data time of the last file loaded ('YYYY-MM-DD HH:MM' NY)


class Stale(Exception):
    """CBOE served an old file (owner 2026-11-27: PYPD's file said 2026-11-23 15:31 for four days, so 📼 saved the
    same $5.91 / ±38% snapshot on Nov 23–26 while the stock really went 5.77 → 5.55 → 4.57)."""


def data_time(chain):
    """CBOE's own 'timestamp' (New York time) as a datetime, or None if missing / unreadable."""
    try:
        return datetime.strptime(str(chain.get("timestamp"))[:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def prev_trading_day(d):
    d -= timedelta(days=1)
    while not trading_day(d):
        d -= timedelta(days=1)
    return d


def load(sym, min_day=None):
    """Fetch + parse; raises Stale when the file's timestamp is from before `min_day` (no timestamp = accepted).
    CBOE old or failing -> Nasdaq's free option chain (owner 2026-12-08 "4 - do": CBOE's small-cap files have been
    frozen at Nov 23 for 15 days); only if that is missing or old too does the old error go up."""
    try:
        chain = json.loads(_get(URL.format(urllib.parse.quote(sym))))
        ts = data_time(chain)
        if min_day and ts and ts.date() < min_day:
            raise Stale(ts.isoformat())
    except Exception as e:
        got = _nasdaq_or_none(sym, min_day)
        if got:
            if min_day:
                _fresh("ok", sym)
            return got
        if isinstance(e, Stale):
            _fresh("bad", sym, datetime.fromisoformat(str(e)).strftime("%b %d %H:%M"))
        raise
    if min_day and ts:
        _fresh("ok", sym)
    LAST_TS[sym] = ts.strftime("%Y-%m-%d %H:%M") if ts else None
    return parse(chain)


NASDAQ_ON = os.environ.get("NASDAQ_OPTIONS", "true").lower() != "false"
NASDAQ_URL = ("https://api.nasdaq.com/api/quote/{}/option-chain?assetclass=stocks&limit=5000&fromdate=all"
              "&todate=undefined&excode=oprac&callput=callput&money=all&type=all")
NASDAQ_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
_NQ_SYM = re.compile(r"--(\d{6})([cp])(\d{8})$", re.I)
_NQ_ASOF = re.compile(r"AS OF ([A-Z]{3}) (\d{1,2}), (\d{4})", re.I)


def _nq_num(x):
    try:
        return float(str(x).replace("$", "").replace(",", "").strip())
    except (TypeError, ValueError):
        return 0.0          # Nasdaq writes "--" for none


def parse_nasdaq(js):
    """Nasdaq option-chain json -> (price, None, rows like parse(), data date or None). Checked 2026-12-08 vs CBOE
    AAPL: same contracts (3618), open interest and bids equal, volumes within ~3% (Nasdaq a minute newer)."""
    d = js.get("data") or {}
    last = str(d.get("lastTrade") or "")
    m = re.search(r"\$([\d,.]+)", last)
    price = _nq_num(m.group(1)) if m else 0.0
    a = _NQ_ASOF.search(last)
    day = None
    if a:
        try:
            day = datetime.strptime(f"{a.group(1).title()} {a.group(2)} {a.group(3)}", "%b %d %Y").date()
        except ValueError:
            day = None
    rows = []
    for r in (d.get("table") or {}).get("rows") or []:
        mm = _NQ_SYM.search(str(r.get("drillDownURL") or ""))
        if not mm or not r.get("strike"):
            continue
        exp = datetime.strptime(mm.group(1), "%y%m%d").date()
        k = int(mm.group(3)) / 1000
        for cp, pre in (("C", "c_"), ("P", "p_")):
            rows.append((exp, cp, k, _nq_num(r.get(pre + "Openinterest")), _nq_num(r.get(pre + "Volume")),
                         _nq_num(r.get(pre + "Bid")), _nq_num(r.get(pre + "Ask"))))
    return price, None, rows, day


def _nasdaq_or_none(sym, min_day=None):
    """(price, None, rows) from Nasdaq when it has a current chain, else None (never raises)."""
    if not NASDAQ_ON:
        return None
    try:
        req = urllib.request.Request(NASDAQ_URL.format(urllib.parse.quote(sym)),
                                     headers={"User-Agent": NASDAQ_UA, "Accept": "application/json, text/plain, */*"})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return None
        price, iv30, rows, day = parse_nasdaq(json.loads(data))
    except Exception as e:
        log.info("Nasdaq options unavailable (%s)", type(e).__name__)
        return None
    if not rows or price <= 0 or (min_day and (day is None or day < min_day)):
        return None
    # Nasdaq's chain is live (delayed minutes): its time = now, in UTC like CBOE's 'timestamp' really is
    # (2026-12-08: CBOE ORCL said 15:28 at 10:30 New York)
    LAST_TS[sym] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    return price, iv30, rows


def _fresh(kind, sym, detail=""):
    try:
        import fresh
        fresh.bad("CBOE options", sym, detail) if kind == "bad" else fresh.ok("CBOE options", sym)
    except Exception:
        pass


def monthly_expiry(d):
    """Third Friday of d's month, or of the next month if that has passed."""
    for y, m in ((d.year, d.month), (d.year + (d.month == 12), d.month % 12 + 1)):
        fridays = [day for day in range(1, calendar.monthrange(y, m)[1] + 1) if date(y, m, day).weekday() == 4]
        third = date(y, m, fridays[2])
        if third >= d:
            return third
    return None


def parse(chain):
    """CBOE json -> (price, iv30, [(expiry date, 'C'/'P', strike, oi, volume, bid, ask)])."""
    d = chain["data"]
    rows = []
    for o in d.get("options") or []:
        m = _SYM.match(o.get("option") or "")
        if not m:
            continue
        exp = datetime.strptime(m.group(2), "%y%m%d").date()
        rows.append((exp, m.group(3), int(m.group(4)) / 1000, float(o.get("open_interest") or 0),
                     float(o.get("volume") or 0), float(o.get("bid") or 0), float(o.get("ask") or 0)))
    return float(d.get("current_price") or d.get("close") or 0), d.get("iv30"), rows


def max_pain(rows):
    strikes = sorted({k for _, _, k, *_ in rows})
    if not strikes:
        return None

    def pay(p):
        return sum(oi * (max(0.0, p - k) if cp == "C" else max(0.0, k - p)) for _, cp, k, oi, *_ in rows)
    return min(strikes, key=pay)


def summarize(price, iv30, rows, today=None):
    """Numbers for the nearest monthly expiry (+ the nearest expiry for the expected move)."""
    today = today or date.today()
    if not price or not rows:
        return None
    exps = sorted({r[0] for r in rows if r[0] >= today})
    if not exps:
        return None
    mexp = monthly_expiry(today)
    mexp = mexp if mexp in exps else next((e for e in exps if e >= (mexp or today)), exps[0])
    m = [r for r in rows if r[0] == mexp]
    oi_c = sum(r[3] for r in m if r[1] == "C")
    oi_p = sum(r[3] for r in m if r[1] == "P")
    calls = [r for r in m if r[1] == "C" and r[2] > price and r[3] > 0]
    puts = [r for r in m if r[1] == "P" and r[2] < price and r[3] > 0]
    days = max((mexp - today).days, 1)
    move = None
    atm = min({r[2] for r in m}, key=lambda k: abs(k - price)) if m else None
    legs = [r for r in m if r[2] == atm]
    good = len(legs) == 2 and all(r[5] > 0 and (r[6] - r[5]) <= 0.5 * (r[5] + r[6]) / 2 for r in legs)
    if good and price >= 1:      # at-the-money straddle with sane quotes = the market's expected move to expiry
        move = sum((r[5] + r[6]) / 2 for r in legs) / price * 100
    elif iv30 and price >= 2:    # wide / missing quotes: 30-day implied volatility scaled to the days left
        move = float(iv30) * math.sqrt(days / 365)
    return {
        "price": price, "iv30": iv30, "exp": mexp.isoformat(), "days": (mexp - today).days,
        "max_pain": max_pain(m) if oi_c + oi_p > 0 else None,
        "call_wall": max(calls, key=lambda r: r[3])[2] if calls else None,
        "put_wall": max(puts, key=lambda r: r[3])[2] if puts else None,
        "pc_ratio": oi_p / oi_c if oi_c else None, "oi": oi_c + oi_p,
        "move_pct": move,
    }


def unusual(rows, today=None):
    """Contracts trading far above existing open interest today: [(expiry, C/P, strike, volume, oi, usd)]."""
    out = []
    for exp, cp, k, oi, vol, bid, ask in rows:
        if exp < (today or date.today()) or vol < UNUSUAL_MIN_VOL or vol < UNUSUAL_VOL_OI * max(oi, 1):
            continue
        usd = vol * (bid + ask) / 2 * 100
        if usd >= UNUSUAL_MIN_USD:
            out.append((exp.isoformat(), cp, k, int(vol), int(oi), usd))
    return sorted(out, key=lambda x: -x[5])


def get(sym):
    """Cached summary (+ the unusual list) for a US symbol, or None."""
    if not ON:
        return None
    hit = _cache.get(sym)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    try:
        n = _ny_now()
        price, iv30, rows = load(sym, prev_trading_day(n.date()) if n else None)   # older than last session = stale
        s = summarize(price, iv30, rows)
        if s is not None:
            s["unusual"] = unusual(rows)
    except Exception as e:
        log.info("Options data unavailable (%s)", type(e).__name__)
        s = None
    _cache[sym] = (time.time() if s is not None else time.time() - CACHE_SECONDS + 300, s)   # retry failures in 5 min
    return s


def _p(x):
    return f"${x:,.2f}" if x < 100 else f"${x:,.0f}"


def _d(iso):
    d = datetime.strptime(iso, "%Y-%m-%d")
    # owner check 2026-11-25: a 2028 expiry read "Fri Dec 15", like next month - add the year when it's 300+ days out
    return d.strftime("%a %b %d %Y" if (d.date() - date.today()).days > 300 else "%a %b %d")


def _x(vol, oi):
    """'6× the open positions', or 'brand-new contract' when there were (almost) none (was '1360×')."""
    return "brand-new (almost no open positions before)" if oi < 10 else f"{vol / oi:.0f}× the open positions"


def line(sym, s=None, short=False):
    """One line for alerts / the daily check, or '' without data."""
    s = s if s is not None else get(sym)
    if not s or not s.get("oi"):
        return ""
    bits = []
    if s.get("move_pct"):
        bits.append(f"options expect ±{s['move_pct']:.0f}% by then")
    if s.get("max_pain"):
        bits.append(f"max pain {_p(s['max_pain'])}")
    if s.get("call_wall"):
        bits.append(f"call wall {_p(s['call_wall'])}")
    if s.get("put_wall"):
        bits.append(f"put wall {_p(s['put_wall'])}")
    if s.get("pc_ratio") is not None and not short:
        bits.append(f"put/call {s['pc_ratio']:.1f}")
    head = (f"🎲 Options ({'expiry ' if s['days'] <= NEAR_DAYS else 'monthly expiry '}{_d(s['exp'])}, "
            f"{s['days']} day{'s' * (s['days'] != 1)}): ")
    return head + " · ".join(bits)


def near_expiry(sym):
    """Line for price / volume alerts, only in the days before a monthly expiry."""
    s = get(sym)
    return line(sym, s, short=True) if s and s["days"] <= NEAR_DAYS else ""


def outlook_input(sym):
    """Compact facts for the AI outlook, or None."""
    s = get(sym)
    if not s:
        return None
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in s.items()
            if k in ("exp", "days", "max_pain", "call_wall", "put_wall", "pc_ratio", "move_pct", "iv30")}


def lean(rows, today=None, price=None):
    """Direction of today's unusual premium (owner 2026-11-20: "expect to rise until / expect to fall until").
    rows = unusual() output. {'dir': up/down/mixed, 'until': iso, 'calls', 'puts', 'strike'} or None."""
    today = today or date.today()
    near = [u for u in rows if LEAN_MIN_DAYS <= (datetime.strptime(u[0], "%Y-%m-%d").date() - today).days <= LEAN_MAX_DAYS
            and (not price or abs(u[2] / price - 1) <= LEAN_MAX_AWAY)]
    calls = sum(u[5] for u in near if u[1] == "C")
    puts = sum(u[5] for u in near if u[1] == "P")
    if calls + puts < UNUSUAL_MIN_USD:
        return None
    share = calls / (calls + puts)
    d = "up" if share >= LEAN_SHARE else "down" if share <= 1 - LEAN_SHARE else "mixed"
    side = [u for u in near if u[1] == ("C" if d == "up" else "P" if d == "down" else u[1])]
    by_exp = {}
    for u in side:
        by_exp[u[0]] = by_exp.get(u[0], 0) + u[5]
    until = max(by_exp, key=by_exp.get)
    top = [u for u in side if u[0] == until]
    strike = sum(u[2] * u[5] for u in top) / sum(u[5] for u in top)
    return {"dir": d, "until": until, "calls": calls, "puts": puts, "strike": strike, "price": price}


def deep_itm(u, price):
    """Strike far on the 'already paid' side (calls 20%+ below / puts 20%+ above the price): the premium is mostly
    intrinsic value, so big volume there is closing/rolling old positions or arbitrage - not a new bet
    (owner 2026-11-25: ORCL $240 puts at $104 looked like a huge bet)."""
    if not price:
        return False
    return (u[1] == "C" and u[2] < price * (1 - LEAN_MAX_AWAY)) or (u[1] == "P" and u[2] > price * (1 + LEAN_MAX_AWAY))


def _m(x):
    return f"${x / 1e6:.1f}M" if x >= 1e6 else f"${x / 1e3:.0f}k" if x >= 1e3 else "$0"


def lean_line(ln):
    if not ln:
        return ""
    money = f"calls {_m(ln['calls'])} vs puts {_m(ln['puts'])} today"
    # owner 2026-11-25: "above ~$101" read as a price target - say plainly where the bets sit vs today's price
    now = f"; price now {_p(ln['price'])}" if ln.get("price") else ""
    where = f"(bets centred near {_p(ln['strike'])}{now})"
    if ln["dir"] == "up":
        return f"📈 <b>Options bets expect a RISE until {_d(ln['until'])}</b> — {money} {where}"
    if ln["dir"] == "down":
        return f"📉 <b>Options bets expect a FALL until {_d(ln['until'])}</b> — {money} {where}"
    return f"↔️ Options bets are mixed — {money}, no clear direction"


def score_line(leans):
    done = [x for x in leans if x.get("right") is not None]
    if not done:
        return "📒 Past leans: none scored yet (each is checked at its 'until' date)"
    right = sum(1 for x in done if x["right"])
    return f"📒 Past leans: {right} of {len(done)} right (checked at the 'until' date)"


class UnusualWatch:
    """Quiet 🎲 message when a watchlist stock's options trade far above their open positions (once per contract
    per day). New bets - buyers or sellers - often ahead of news; never a direction by itself."""

    def __init__(self, send, tickers, close_on=None, now=None):
        self.send, self.tickers, self.last = send, list(tickers), float("-inf")
        self.close_on, self.now = close_on, now or time.time

    @staticmethod
    def enabled():
        return ON

    def check(self, state, market_open=True):
        if not market_open or time.monotonic() - self.last < UNUSUAL_SECONDS:
            return False
        self.last = time.monotonic()
        st = state.setdefault("_opt", {})
        today = date.today().isoformat()
        seen = st.get("seen", {}) if st.get("day") == today else {}
        last_post = st.setdefault("last_post", {})
        leans = st.setdefault("leans", [])
        changed = self._score(leans, today)
        now = self.now()
        for t in self.tickers:
            if t in last_post and now - last_post[t] < POST_GAP:
                continue          # new contracts wait for the next hourly message (they stay unseen until then)
            s = get(t)
            fresh = [u for u in (s or {}).get("unusual", []) if f"{t}:{u[0]}:{u[1]}:{u[2]}" not in seen]
            deep = [u for u in fresh if deep_itm(u, s.get("price"))]
            new = [u for u in fresh if not deep_itm(u, s.get("price"))][:5]
            for u in deep + new:      # extra non-deep contracts stay unseen for the next hourly message
                seen[f"{t}:{u[0]}:{u[1]}:{u[2]}"] = 1
            if not new:
                continue          # only deep in-the-money churn: nothing worth a message
            ln = lean(s.get("unusual", []), price=s.get("price"))
            if not ln or ln["dir"] not in ("up", "down"):
                # owner 2026-12-08: "no information whether price is supposed to go up or down" (KLAR 2028 puts,
                # left out of the lean as a long-dated hedge) - post only when the bets point one way
                continue
            lines = [f"🎲 <b>${html.escape(t)}</b> unusual options activity"]
            for exp, cp, k, vol, oi, usd in new:
                lines.append(f"• {vol:,} {'calls' if cp == 'C' else 'puts'} {_p(k)} {_d(exp)} · {_x(vol, oi)} · "
                             f"about {_m(usd)} traded")
            if deep:
                lines.append(f"• +{len(deep)} deep in-the-money trade{'s' if len(deep) > 1 else ''} "
                             f"({_m(sum(u[5] for u in deep))}) left out — mostly closing/rolling old positions, not new bets")
            if ln:
                lines.append(lean_line(ln))
                if s.get("price") and not any(
                        x["t"] == t and x["made"] == today and x["dir"] == ln["dir"] for x in leans):
                    leans.append({"t": t, "dir": ln["dir"], "until": ln["until"], "p0": s["price"], "made": today})
                    del leans[:-300]
                lines.append(score_line(leans))
            lines.append("<i>Options data can't show who bought and who sold, so a lean is a hint, not a forecast. "
                         "Not advice.</i>")
            self.send("\n".join(lines), True)
            last_post[t] = now
            changed = True
        st.update({"day": today, "seen": seen})
        return changed

    def _score(self, leans, today):
        """Lean right = the close on its 'until' day (or the next trading day) moved the expected way."""
        changed = False
        for x in leans:
            if x.get("right") is not None or x["until"] >= today:
                continue
            try:
                got = (self.close_on or _close_on)(x["t"], x["until"])
            except Exception:
                continue
            if got:
                x["close"] = round(got[1], 4)
                x["right"] = got[1] > x["p0"] if x["dir"] == "up" else got[1] < x["p0"]
                changed = True
        return changed


def _close_on(t, day):
    import predict
    return predict.close_on(t, day)


DAILY_DAYS = 7


def daily_lines(tickers):
    """☀️ daily check: one compact line per stock in the week before a monthly expiry."""
    out, exp = [], None
    for t in tickers:
        s = get(t)
        if not s or not s.get("oi") or s["days"] > DAILY_DAYS:
            continue
        exp = exp or s["exp"]
        bits = [f"±{s['move_pct']:.0f}%"] if s.get("move_pct") else []
        if s.get("max_pain"):
            bits.append(f"pain {_p(s['max_pain'])}")
        if s.get("put_wall") or s.get("call_wall"):
            bits.append("walls " + "/".join(_p(x) for x in (s.get("put_wall"), s.get("call_wall")) if x))
        out.append(f"${html.escape(t)} {_p(s['price'])}: " + " · ".join(bits))
    if not out:
        return []
    d = (datetime.strptime(exp, "%Y-%m-%d").date() - date.today()).days
    return [f"🎲 <b>Options expiry {_d(exp)}</b> ({d} days; expected move · max pain · put/call walls):"] + \
        [f"• {x}" for x in out]


def trading_day(d):
    """NYSE trading day (weekday and not a market holiday). On holidays Cboe still serves the last session's
    volumes, so without this the bot re-posted yesterday's contracts as new (Thanksgiving 2026-11-26)."""
    try:
        import catalysts
        return catalysts.trading_day(d)
    except Exception:
        return d.weekday() < 5


def market_open_ny():
    """Rough regular-session check: trading day (holidays skipped), 09:30-16:00 New York."""
    try:
        from zoneinfo import ZoneInfo
        n = datetime.now(ZoneInfo("America/New_York"))
    except Exception:
        return False
    return trading_day(n.date()) and "09:30" <= n.strftime("%H:%M") < "16:00"


# ---------------------------------------------------------------- 📼 option history before FDA dates
HIST_KINDS = {"fda": 30, "earnings": 7}   # _cal event kind -> start recording this many days before
HIST_BEFORE = 30             # longest window (FDA)
HIST_AFTER = 5               # and keep recording this many days after it (the reaction)
HIST_MAX_EVENTS = 80         # oldest records dropped beyond this (state size); 💊 calendar adds every US FDA date
HIST_EXPIRIES = 3


def snapshot(price, iv30, rows, today=None):
    """Compact record of one chain: per nearest expiry [exp, atm strike, straddle % or None, call vol, put vol,
    call OI, put OI]; the 5 biggest open positions; up to 3 unusual trades."""
    today = today or date.today()
    exps = sorted({r[0] for r in rows if r[0] >= today})[:HIST_EXPIRIES]
    out = []
    for e in exps:
        m = [r for r in rows if r[0] == e]
        atm = min({r[2] for r in m}, key=lambda k: abs(k - price))
        legs = [r for r in m if r[2] == atm]
        good = len(legs) == 2 and all(r[5] > 0 and r[6] >= r[5] for r in legs) and price > 0
        st = round(sum((r[5] + r[6]) / 2 for r in legs) / price * 100, 1) if good else None
        out.append([e.isoformat(), atm, st,
                    int(sum(r[4] for r in m if r[1] == "C")), int(sum(r[4] for r in m if r[1] == "P")),
                    int(sum(r[3] for r in m if r[1] == "C")), int(sum(r[3] for r in m if r[1] == "P"))])
    live = [r for r in rows if r[0] >= today]
    top = sorted(live, key=lambda r: -r[3])[:5]
    return {"px": round(price, 4), "iv30": round(float(iv30), 1) if iv30 else None, "exps": out,
            "top": [[r[0].isoformat(), r[1], r[2], int(r[3]), int(r[4])] for r in top],
            "unu": [[u[0], u[1], u[2], u[3], u[4], round(u[5])] for u in unusual(rows, today)[:3]]}


def _snap_start(d):
    """30 min before the close: 15:30, or 12:30 on a 13:00 half-day."""
    try:
        import catalysts
        h, m = map(int, catalysts.close_hhmm(d).split(":"))
    except Exception:
        h, m = 16, 0
    t = h * 60 + m - 30
    return f"{t // 60:02d}:{t % 60:02d}"


def _ny_now():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/New_York"))
    except Exception:
        return None


class HistoryWatch:
    """📼 Saves one options snapshot per trading day (near the close: 15:30-20:00 New York) for each watchlist
    stock with an FDA date in the next HIST_BEFORE days, until HIST_AFTER days after it. Silent; state _opth
    {"TICKER:YYYY-MM-DD": {"t", "event", "label", "snaps": {day: snapshot}}} (the event date is kept here because
    _cal drops passed events)."""

    def __init__(self, tickers, fetch=None, now=None, backup=None):
        self.tickers = set(tickers)
        self.backup = backup            # ibopts.Fallback: IBKR delayed quotes when CBOE's file is old
        self.fetch = fetch or (lambda sym: load(sym, self.now().date()))     # a snapshot must be today's data
        self.now = now or _ny_now
        self.last_day = None
        self.retry_at = float("-inf")

    @staticmethod
    def enabled():
        return ON

    def check(self, state):
        n = self.now()
        if n is None or not trading_day(n.date()) or not (_snap_start(n.date()) <= n.strftime("%H:%M") < "20:00"):
            return False
        today = n.date()
        day = today.isoformat()
        if self.last_day == day or time.monotonic() < self.retry_at:
            return False
        self.last_day = day
        h = state.setdefault("_opth", {})
        events = [(t, iso, kind, label) for t, iso, kind, label in (state.get("_cal") or []) if t in self.tickers]
        events += [(e["t"], e["date"], "fda", "FDA decision date (PDUFA)")       # 💊 all US stocks (catalysts.py)
                   for e in ((state.get("_fdacal") or {}).get("ev") or {}).values()]
        for t, iso, kind, label in events:
            if kind in HIST_KINDS:
                left = (datetime.strptime(iso, "%Y-%m-%d").date() - today).days
                if 0 <= left <= HIST_KINDS[kind]:
                    h.setdefault(f"{t}:{iso}", {"t": t, "event": iso, "label": label, "kind": kind, "snaps": {}})
        changed = False
        for key, rec in h.items():
            ev = datetime.strptime(rec["event"], "%Y-%m-%d").date()
            if not (-HIST_BEFORE <= (today - ev).days <= HIST_AFTER) or day in rec["snaps"]:
                continue
            try:
                got = self.backup.result(rec["t"], today) if self.backup else None
                src = "ibkr" if got else None
                price, iv30, rows = got or self.fetch(rec["t"])
                if not price or not rows:
                    continue
                rec["snaps"][day] = snapshot(price, iv30, rows, today)
                # the data's own time, so old numbers can be told apart later (owner 2026-11-27 "2.")
                rec["snaps"][day]["at"] = (n.strftime("%Y-%m-%d %H:%M") if src or got
                                           else LAST_TS.get(rec["t"]) or None)
                if src:
                    rec["snaps"][day]["src"] = src
                changed = True
                log.info("Options history: saved %s (%s days to %s)%s", rec["t"], (ev - today).days, rec["label"],
                         " from IBKR delayed quotes" if src else "")
            except Stale:
                if self.backup:
                    self.backup.request(rec["t"])
                    log.info("Options history: %s CBOE data is old, asking IBKR (retry in 10 min)", rec["t"])
                else:
                    log.info("Options history: %s data is old, retry in 30 min", rec["t"])
                self.last_day, self.retry_at = None, time.monotonic() + (600 if self.backup else 1800)
            except Exception as e:
                log.info("Options history: %s unavailable (%s)", rec["t"], type(e).__name__)
        if len(h) > HIST_MAX_EVENTS:
            for key in sorted(h, key=lambda k: h[k]["event"])[:len(h) - HIST_MAX_EVENTS]:
                del h[key]
            changed = True
        return changed


def history_lines(rec):
    """Readable table of one record (for Claude / a later report)."""
    out = [f"{rec['t']} · {rec['label']} on {rec['event']}"]
    for day in sorted(rec["snaps"]):
        s = rec["snaps"][day]
        e = s["exps"][0] if s["exps"] else None
        bit = (f"next exp {e[0]} straddle {'±%.0f%%' % e[2] if e[2] is not None else '?'} · vol C/P {e[3]}/{e[4]}"
               f" · OI C/P {e[5]}/{e[6]}") if e else "no expiries"
        out.append(f"{day} ${s['px']:.2f} iv30 {s['iv30']} · {bit}")
    return out
