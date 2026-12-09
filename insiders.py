"""👥 Insider cluster buys: two or more officers / directors of the same company buying its shares on the open
market within CLUSTER_DAYS. All US companies, from the SEC's live list of new Form 4 filings.

Why only this: open-market purchases with own money (transaction code "P") are the informative kind; sales,
grants and option exercises mostly aren't. Several insiders buying at once is the better-studied version of the
signal. The edge is real but small, so the message says so.

Counted: code P, non-derivative, price >= $1, by an officer or director (a fund that only owns 10% is left out).
Posted when a company reaches 2 different buyers and >= CLUSTER_MIN_USD in total, then again when another insider
joins (max POST_MAX per company per cluster). Loud with 3+ buyers, a CEO/CFO among them, or >= $1M in total.
Watchlist stocks -> main channel, all other stocks -> the contracts channel. GitHub only (needs SEC_CONTACT)."""
import html
import math
import json
import logging
import os
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

log = logging.getLogger("bot")
ON = os.environ.get("INSIDER_CLUSTERS", "true").lower() == "true"
SEC_CONTACT = os.environ.get("SEC_CONTACT", "").strip()
SCAN_SECONDS = int(os.environ.get("INSIDER_SCAN_SECONDS", "600"))
CLUSTER_DAYS = 14
CLUSTER_MIN_USD = float(os.environ.get("INSIDER_CLUSTER_MIN_USD", "100000"))
MIN_BUYER_USD = float(os.environ.get("INSIDER_MIN_BUYER_USD", "10000"))
LOUD_USD = 1_000_000
POST_MAX = 3
# owner check 2026-11-25: CTSO / PRE / TROX were posted twice 10 min apart (one more filing in the next scan).
# A new or grown cluster now waits until a scan brings no more buys for it (>= HOLD_SECONDS since the last one).
HOLD_SECONDS = int(os.environ.get("INSIDER_HOLD_SECONDS", "1200"))
_NO_TICKER = {"", "NONE", "N/A", "NA", "NULL", "-", "--"}


def real_ticker(tk):
    """Funds without a listing file 'NONE' (2026-11-25: '$NONE' cluster for a Blackstone hedge fund)."""
    return tk not in _NO_TICKER and bool(re.match(r"^[A-Z][A-Z0-9.\-]{0,6}$", tk or ""))


MAX_POSTS = 8              # clusters posted per scan (a busy window after earnings season)
MAX_PAGES = 8              # 100 feed entries (~50 filings) per page
MAX_FILINGS = 400          # per scan, so a backlog can't hold the thread for long
HIST_MAX = 12              # earlier Form 4s read per company when it first shows a buy (catches clusters that
HIST_COMPANIES = 15        # started before the bot was watching); companies looked up per scan
FEED = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=4&owner=only&count=100&output=atom&start="
ATOM = "{http://www.w3.org/2005/Atom}"
TOP_ROLE = re.compile(r"\b(CEO|chief executive|CFO|chief financial|president)\b", re.I)


MAX_BYTES = 5_000_000      # filings are written by the companies: never read more than this
SEC_PAUSE = 0.25           # s between SEC requests; other modules use SEC too (limit: 10 per second in total)


def _get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": f"price-alert-bot {SEC_CONTACT}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("response too large")
    return data


# ---------------------------------------------------------------- SEC data
FEED_RETRY_WAIT = (5, 15)   # SEC's live feed times out now and then (32× on 2026-11-16): two more tries


def feed_page_retry(start):
    """feed_page with 2 retries. Still failing → raise (the whole scan runs again later, nothing skipped)."""
    for wait in FEED_RETRY_WAIT + (None,):
        try:
            return feed_page(start)
        except (TimeoutError, OSError, ET.ParseError):   # URLError / socket timeouts are OSErrors; SEC sometimes sends a cut-off page
            if wait is None:
                raise
            time.sleep(wait)


def feed_page(start):
    """[(accession, issuer cik)] of Form 4 filings, newest first (one entry per filing: the Issuer line)."""
    root = ET.fromstring(_get(FEED + str(start)))
    out = []
    for e in root.findall(ATOM + "entry"):
        title = e.findtext(ATOM + "title") or ""
        cat = e.find(ATOM + "category")
        if not title.endswith("(Issuer)") or (cat is not None and cat.get("term") != "4"):
            continue
        acc = re.search(r"accession-number=([\d-]+)", e.findtext(ATOM + "id") or "")
        cik = re.search(r"\((\d{10})\) \(Issuer\)", title)
        if acc and cik:
            out.append((acc.group(1), int(cik.group(1))))
    return out


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def parse_form4(xml):
    """{ticker, company, owner, role, officer_or_director, plan, buys: [(date, shares, price)]} from Form 4 XML."""
    root = ET.fromstring(xml)
    tk = (root.findtext("issuer/issuerTradingSymbol") or "").strip().upper()
    tk = tk.split(":")[-1].strip()   # some filers write "NYSE:FLG" (2026-11-20 post showed $NYSE:FLG)
    roles, od = [], False
    for rel in root.findall("reportingOwner/reportingOwnerRelationship"):
        yes = lambda tag: (rel.findtext(tag) or "").strip().lower() in ("1", "true")
        if yes("isOfficer"):
            roles.append(" ".join((rel.findtext("officerTitle") or "Officer").split()))
            od = True
        if yes("isDirector"):
            roles.append("Director")
            od = True
        if yes("isTenPercentOwner"):
            roles.append("10% owner")
    notes = " ".join((f.text or "") for f in root.iter("footnote"))
    buys, sells = [], []
    for t in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
        code = (t.findtext("transactionCoding/transactionCode") or "").strip()
        if code not in ("P", "S"):
            continue
        sh = _num(t.findtext("transactionAmounts/transactionShares/value"))
        pr = _num(t.findtext("transactionAmounts/transactionPricePerShare/value"))
        if sh > 0 and pr > 0:
            (buys if code == "P" else sells).append(((t.findtext("transactionDate/value") or "")[:10], sh, pr))
    names = [" ".join((o.findtext("reportingOwnerId/rptOwnerName") or "").split()) for o in root.findall("reportingOwner")]
    return {"ticker": tk, "company": (root.findtext("issuer/issuerName") or "").strip(),
            "owner": " & ".join(n for n in names if n) or "insider",
            "role": ", ".join(dict.fromkeys(roles)) or "insider", "officer_or_director": od,
            "plan": (root.findtext("aff10b5One") or "").strip().lower() in ("1", "true") or "10b5-1" in notes,
            "buys": buys, "sells": sells}


def recent_form4(cik, days=CLUSTER_DAYS):
    """Accession numbers of the issuer's Form 4 filings in the last `days` (SEC submissions list)."""
    import json
    r = json.loads(_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")).get("filings", {}).get("recent", {})
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    return [a for a, f, d in zip(r.get("accessionNumber", []), r.get("form", []), r.get("filingDate", []))
            if f == "4" and d >= since]


def filing_xml(cik, acc):
    """The Form 4 XML from the filing's full text file (one request)."""
    txt = _get(f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{acc}.txt").decode("utf-8", "replace")
    m = re.search(r"<XML>\s*(.*?)\s*</XML>", txt, re.S)
    if not m:
        raise ValueError("no XML in filing")
    return m.group(1).encode()


def price_now(tk):
    import json
    j = json.loads(urllib.request.urlopen(urllib.request.Request(
        "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(tk) + "?range=1d&interval=1d",
        headers={"User-Agent": "Mozilla/5.0 (compatible; price-alert-bot/1.0)"}), timeout=20).read())
    return float(j["chart"]["result"][0]["meta"]["regularMarketPrice"])


def sec_shares(cik):
    """Latest shares outstanding from the company's own SEC cover page (dei), or None."""
    try:
        d = json.loads(_get(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{int(cik):010d}"
                            f"/dei/EntityCommonStockSharesOutstanding.json", timeout=20))
        rows = sorted((x["end"], x["val"]) for x in d["units"]["shares"])
        return float(rows[-1][1]) if rows else None
    except Exception:
        return None


SEC_CHECK_BELOW = 2e9   # Yahoo market values above this are trusted as they are


def market_cap(tk, price=None, cik=None):
    """Yahoo's market value, checked against SEC shares x price: Yahoo said NEXGEL was worth $2.1M while
    SEC showed 9.7M shares x $3.88 = $38M (2026-11-15). If they differ 3x+ (or Yahoo has none), SEC wins."""
    try:
        import movers
        cap = movers.market_cap(tk)
    except Exception:
        cap = None
    # Only small Yahoo values are doubted: for ADRs (TSM = 5 ordinary shares) SEC shares x ADR price is far too
    # high — TSM showed "value $9130.6B" on 2026-11-20 while Yahoo had the right ~$1.8T.
    if price and cik and SEC_CONTACT and (not cap or cap < SEC_CHECK_BELOW):
        sh = sec_shares(cik)
        if sh:
            sec = sh * price
            if not cap or not (1 / 3 <= cap / sec <= 3):
                return sec
    return cap


FUND_FORMS = ("N-CSR", "N-2", "N-CEN", "N-14", "N-30", "N-PX", "N-23C", "497")


def is_fund(sub):
    """Owner 2026-12-08 ("2. ok"): insider buying in an investment fund / BDC (GAM, BPRE, OTF) says little about a
    business. SEC submissions: funds have no industry code (sic '' or '0000') and file fund forms."""
    if (sub.get("sic") or "").strip() not in ("", "0000"):
        return False
    forms = (sub.get("filings", {}).get("recent", {}).get("form") or [])[:300]
    return any(f.startswith(FUND_FORMS) for f in forms)


def fund_cik(st, cik):
    """True / False from SEC (cached for good in st['fund']), None if unknown (lookup failed)."""
    if not cik:
        return None
    cache = st.setdefault("fund", {})
    k = str(int(cik))
    if k not in cache:
        try:
            import json
            cache[k] = is_fund(json.loads(_get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json")))
        except Exception:
            return None
    return cache[k]


# ---------------------------------------------------------------- cluster logic (pure)
def add_buys(book, f, acc, today):
    """Record a parsed filing's buys in book {ticker: [[date, owner, role, usd, plan, acc, shares]]}. True if added."""
    if not f["ticker"] or not f["officer_or_director"] or not f["buys"]:
        return False
    usd = sum(sh * pr for _, sh, pr in f["buys"] if pr >= 1.0)
    shares = sum(sh for _, sh, pr in f["buys"] if pr >= 1.0)
    if usd <= 0:
        return False
    rows = book.setdefault(f["ticker"], [])
    if any(r[5] == acc for r in rows):
        return False
    rows.append([max(d for d, _, _ in f["buys"]) or today, f["owner"][:60], f["role"][:60], round(usd),
                 bool(f["plan"]), acc, round(shares)])
    return True


# Owner 2026-12-08 ("do it"): AUGO was posted as "2 insiders bought $3.6M" while the bigger buyer had SOLD ~$18.6M
# in the same two weeks (open-market sales, code S). Sales by the same insider in the window are now netted: a net
# seller is not counted as a buyer; a buyer who also sold gets a ⚠️ line.
def add_sells(sbook, f, acc, today):
    """Record a parsed filing's open-market sales in sbook {ticker: [[date, owner, usd, acc]]}. True if added."""
    if not f["ticker"] or not f.get("sells"):
        return False
    usd = sum(sh * pr for _, sh, pr in f["sells"] if pr >= 1.0)
    rows = sbook.setdefault(f["ticker"], [])
    if usd <= 0 or any(r[3] == acc for r in rows):
        return False
    rows.append([max(d for d, _, _ in f["sells"]) or today, f["owner"][:60], round(usd), acc])
    return True


def sold_by(sells, today, days=CLUSTER_DAYS):
    """{owner: usd sold in the window}."""
    since = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=days)).strftime("%Y-%m-%d")
    out = {}
    for d, owner, usd, *_ in sells or []:
        if d >= since:
            out[owner] = out.get(owner, 0) + usd
    return out


def cluster(rows, today, days=CLUSTER_DAYS, sells=None):
    """Buys within the window -> (distinct owners, total usd, rows) or None if not a cluster.
    Insiders who sold at least as much as they bought in the window (sells = add_sells rows) don't count."""
    since = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=days)).strftime("%Y-%m-%d")
    sold = sold_by(sells, today, days)
    bought = {}
    for r in rows:
        if r[0] >= since:
            bought[r[1]] = bought.get(r[1], 0) + r[3]
    net_sellers = {o for o, b in bought.items() if sold.get(o, 0) >= b}
    # Owner 2026-12-08 ("1, ok"): a $2k buy made GAM a "2 insiders" cluster — buyers under MIN_BUYER_USD in the
    # window are not counted as insiders (their rows are dropped too).
    net_sellers |= {o for o, b in bought.items() if b < MIN_BUYER_USD}
    win, same = [], {}
    for r in sorted(r for r in rows if r[0] >= since and r[1] not in net_sellers):
        k = (r[0], r[3], r[6] if len(r) > 6 else None)   # a fund + its partner file the SAME purchase jointly
        if k in same:
            same[k][1] = (same[k][1] + " / " + r[1])[:90]
            continue
        same[k] = list(r)
        win.append(same[k])
    owners = {r[1] for r in win}
    total = sum(r[3] for r in win)
    if len(owners) < 2 or total < CLUSTER_MIN_USD:
        return None
    return len(owners), total, sorted(win)


# 🔮 What past clusters did when simply held 90 days (owner 2026-11-20: "still no info whether expected to go up or
# down"). From the 4-year backtest (studies/insider_backtest.py, 2,203 clusters Oct 2022 - Sep 2026, buy next open):
# (rose %, middle result %, average %, average vs small caps IWM %, number of past clusters)
HIST = {("2", "ge5"): (53, 1.1, 2.4, -0.8, 1289), ("3", "ge5"): (56, 2.6, 5.3, 1.8, 561),
        ("2", "lt5"): (51, 1.9, 16.7, 14.8, 234), ("3", "lt5"): (49, -1.3, 8.6, 7.2, 119)}
HOLD_DAYS = 90


# 🔭 Same backtest, by time held (owner 2026-11-23: "prediction for 5 days, 1 month and 6 months"), buy next open,
# 5 / 21 / 126 trading days: (rose %, middle result %, 25th %, 75th %). studies/insider_horizons_2026-11-23.
HORIZ = {("2", "ge5"): {"5d": (54, 0.4, -2.9, 4.0), "1m": (53, 0.6, -6.0, 7.6), "6m": (52, 1.3, -14.0, 18.7)},
         ("3", "ge5"): {"5d": (56, 0.6, -2.2, 4.7), "1m": (58, 1.7, -4.3, 9.2), "6m": (56, 3.7, -10.4, 20.6)},
         ("2", "lt5"): {"5d": (46, -0.6, -5.3, 6.0), "1m": (50, 0.4, -9.0, 14.4), "6m": (50, 0.7, -19.8, 47.0)},
         ("3", "lt5"): {"5d": (48, 0.0, -5.8, 7.2), "1m": (52, 0.6, -9.4, 13.5), "6m": (46, -2.3, -26.9, 26.9)}}
HORIZ_DAYS = {"5d": (5, "5 days"), "1m": (21, "1 month"), "6m": (126, "6 months")}


def daily_sigma(tk):
    """Standard deviation of the stock's daily log returns over the last year, or None."""
    try:
        import context
        closes = [c for _, c in (context.daily(tk) or {}).get("closes", []) if c]
    except Exception:
        return None
    rets = [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]
    if len(rets) < 60:
        return None
    m = sum(rets) / len(rets)
    return (sum((r - m) ** 2 for r in rets) / (len(rets) - 1)) ** 0.5


def horizon_lines(n, price, sigma=None):
    """🔭 lines for 5 days / 1 month / 6 months: lean, share of past clusters that rose, middle result and the usual
    range (middle half of outcomes) — sized to this stock's own daily swings when known, else the backtest's."""
    if not price:
        return []
    key = ("3" if n >= 3 else "2", "lt5" if price < 5 else "ge5")
    out = []
    for h, (days, label) in HORIZ_DAYS.items():
        up, med, p25, p75 = HORIZ[key][h]
        if sigma:
            half = 0.674 * sigma * math.sqrt(days)          # middle half of a normal spread of log returns
            lo, hi = (math.exp(math.log1p(med / 100) - half) - 1) * 100, (math.exp(math.log1p(med / 100) + half) - 1) * 100
        else:
            lo, hi = p25, p75
        lean = ("📈 leans up" if up >= 55 and med > 0 else "📉 leans down" if up <= 45 and med < 0
                else "↔️ about a coin flip")
        out.append(f"🔭 <b>Next {label}</b>: {lean} — {up}% of past clusters like this rose · middle {med:+.1f}% · "
                   f"usual range {lo:+.1f}% … {hi:+.1f}%")
    out.append("<i>🔭 From 2,200+ past clusters of the same kind (2 / 3+ insiders, under / over $5). Usual range = "
               "the middle half of outcomes" + (", sized to this stock's own price swings over the last year"
                                                 if sigma else "") + ". Not a promise.</i>")
    return out


def _lean_key(key):
    """Owner 2026-12-09 (TMS): "leans UP" next to "middle −1.3%, rose 49%" and 🔭 "coin flip" contradicted itself.
    The label follows the typical case: UP only when most past clusters rose and the middle result is positive."""
    up, med, avg, vs, cnt = HIST[key]
    skewed = avg >= 8 and avg >= 3 * max(med, 1)
    if vs >= 1.5 and up >= 55 and med > 0:
        return "up"
    if vs >= 1.5 and skewed:
        return "lottery"
    if vs >= 1.5:
        return "flip"
    return "none" if vs > -1.5 else "lag"


# Short form for the 🧪 practice trade lines (owner 2026-12-09: SRTS post said "coin flip", the buy said "Expected UP").
LEAN_SHORT = {"up": "🔮 leans UP, slightly", "lottery": "🔮 coin flip, lottery-like", "flip": "🔮 about a coin flip",
              "none": "🔮 no real edge", "lag": "🔮 tends to lag"}


def lean_short(n, price):
    """Same verdict as the post's 🔮 line, in a few words ('' without a price)."""
    if not price:
        return ""
    return LEAN_SHORT[_lean_key(("3" if n >= 3 else "2", "lt5" if price < 5 else "ge5"))]


def expectation(n, price, today=None):
    """'🔮 Expected …' line from past clusters of the same kind (insiders 2 / 3+, price under / over $5), or ''."""
    if not price:
        return ""
    key = ("3" if n >= 3 else "2", "lt5" if price < 5 else "ge5")
    up, med, avg, vs, cnt = HIST[key]
    until = ((today or datetime.now(timezone.utc)) + timedelta(days=HOLD_DAYS)).strftime("%b %d")
    skewed = avg >= 8 and avg >= 3 * max(med, 1)      # the average is made by a few huge winners
    verdict = {"up": "📈 <b>leans UP</b>, slightly" + (" (a few big winners lift the average)" if skewed else ""),
               "lottery": "↔️ <b>coin flip, lottery-like</b>: about half fall, a few big winners lift the average",
               "flip": "↔️ <b>about a coin flip</b>, slightly better than small caps on average",
               "none": "↔️ <b>no real edge</b> over small caps",
               "lag": "📉 <b>tends to lag</b> small caps"}[_lean_key(key)]
    kind = f"{'3+' if key[0] == '3' else '2'} insiders, stock {'under' if key[1] == 'lt5' else 'over'} $5"
    return (f"🔮 Expected until ~{until}: {verdict} — past clusters like this ({kind}, {cnt:,} cases) rose in {up}% · "
            f"middle result {med:+.1f}% · average {avg:+.1f}% · vs small caps {vs:+.1f}%")


def _usd(v):
    return f"${v / 1e6:.1f}M" if v >= 1e6 else f"${v / 1e3:.0f}k"


# ⚖️ Size against the company and its normal trading (owner 2026-12-01: "can this information be included?").
# From 2,264 past clusters: bought / average daily dollar volume of the 20 days before, buy next open ->
# (below this ratio, label, cases 5d, average vs IWM 5d %, 3m %). All 3-month ranges include zero.
REL = ((0.1, "under 10%", 1351, 0.5, 0.3), (0.5, "10–50%", 491, 1.4, 3.3),
       (2.0, "50–200%", 256, 2.2, 3.5), (float("inf"), "over 200%", 166, 1.4, -2.2))


def parse_dollar_volume(j, today):
    """Average close x volume of the last 20 finished days, or None (under 15 days of history, not in dollars)."""
    try:
        r = j["chart"]["result"][0]
        if r["meta"].get("currency") != "USD":
            return None
        q, off = r["indicators"]["quote"][0], r["meta"].get("gmtoffset") or -18000
        days = [c * v for ts, c, v in zip(r["timestamp"], q["close"], q["volume"])
                if c and v and datetime.fromtimestamp(ts + off, timezone.utc).strftime("%Y-%m-%d") < today][-20:]
        return sum(days) / len(days) if len(days) >= 15 else None
    except (KeyError, IndexError, TypeError):
        return None


def dollar_volume(tk):
    """Average dollars traded per day, or None. Never stops a post."""
    try:
        j = json.loads(urllib.request.urlopen(urllib.request.Request(
            "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(tk) + "?range=3mo&interval=1d",
            headers={"User-Agent": "Mozilla/5.0 (compatible; price-alert-bot/1.0)"}), timeout=20).read())
        return parse_dollar_volume(j, datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    except Exception:
        return None


def _share(x):
    p = x * 100
    return "under 0.01%" if p < 0.01 else f"{p:.2f}%" if p < 1 else f"{p:.1f}%" if p < 10 else f"{p:,.0f}%"


def size_lines(total, cap, dv, stats=True):
    """⚖️ how big the buying is; with stats, what past clusters of that relative size did."""
    parts = []
    if cap:
        parts.append(f"{_share(total / cap)} of the company")
    if dv:
        parts.append(f"{_share(total / dv)} of one normal day's trading "
                     f"({_usd(dv) if dv < 1e9 else f'${dv / 1e9:.1f}B'} a day)")
    if not parts:
        return []
    out = ["⚖️ Size: " + " · ".join(parts)]
    if stats and dv:
        _, label, n, d5, m3 = next(x for x in REL if total / dv < x[0])
        out.append(f"<i>⚖️ {n:,} past clusters at {label} of a day: {d5:+.1f}% vs small caps in 5 days, {m3:+.1f}% in "
                   f"3 months (3 months not proven)</i>")
    return out


AVG_SANE = (0.4, 2.5)   # price now / insiders' average outside this = not the same kind of share


def message(tk, company, n, total, rows, cap=None, now_px=None, avg_px=None, dv=None, sold=None):
    loud = n >= 3 or total >= LOUD_USD or any(TOP_ROLE.search(r[2]) for r in rows)
    first, last = rows[0][0], rows[-1][0]
    span = (datetime.strptime(last, "%Y-%m-%d") - datetime.strptime(first, "%Y-%m-%d")).days + 1
    lines = [f"👥{'🚨' if loud else ''} <b>${tk}</b> INSIDER CLUSTER BUY — {n} insiders bought {_usd(total)} "
             f"in {span} day{'s' * (span != 1)}", html.escape(company)]
    for d, owner, role, usd, plan, *_ in rows[-8:]:
        lines.append(f"• {datetime.strptime(d, '%Y-%m-%d').strftime('%b %d')} · {html.escape(owner.title())} "
                     f"({html.escape(role)}) · {_usd(usd)}" + (" · pre-planned (10b5-1)" if plan else ""))
    buyers = {r[1] for r in rows}
    also = [(o, v) for o, v in (sold or {}).items() if o in buyers and v > 0]
    if also:
        lines.append("⚠️ Also SOLD in the same 2 weeks: " + " · ".join(
            f"{html.escape(o.title())} {_usd(v)}" for o, v in sorted(also, key=lambda x: -x[1])))
    others = sorted(((o, v) for o, v in (sold or {}).items() if o not in buyers and v >= 100_000), key=lambda x: -x[1])
    if others:
        lines.append(f"🔍 Other insiders SOLD {_usd(sum(v for _, v in others))} in the same 2 weeks: " + " · ".join(
            f"{html.escape(o.title())} {_usd(v)}" for o, v in others[:3]) + (f" +{len(others) - 3} more" if len(others) > 3 else ""))
    facts = []
    if cap:
        facts.append(f"value {_usd(cap) if cap < 1e9 else f'${cap / 1e9:.1f}B'}")
    if now_px and avg_px and AVG_SANE[0] <= now_px / avg_px <= AVG_SANE[1]:
        facts.append(f"price now ${now_px:,.2f} ({(now_px / avg_px - 1) * 100:+.0f}% vs their average ${avg_px:,.2f})")
    elif now_px:   # far apart = other share class / ADR ratio / currency (TSM +192% on 2026-11-20), not a real move
        facts.append(f"price now ${now_px:,.2f}")
    if facts:
        lines.append(" · ".join(facts))
    if not (now_px and avg_px) or AVG_SANE[0] <= now_px / avg_px <= AVG_SANE[1]:    # else other share class: no ratio
        lines += size_lines(total, cap, dv)
    exp = expectation(n, now_px)
    if exp:
        lines.append(exp)
    lines.append(f'<a href="https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&amp;type=4&amp;'
                 f'owner=include&amp;CIK={urllib.parse.quote(tk)}">SEC filings</a>')
    lines.append("<i>Past results, not a promise: the backtest misses delisted stocks (most of all under $5), and "
                 "many clusters go nowhere. Not advice.</i>")
    return "\n".join(lines), loud


def _score(state, tk, conf, text, price, n=None):
    """Save the post as an UP call for the 🎓 review (scored only; paper.NOT_TRADED keeps it out of the practice
    portfolios)."""
    if state is None or not price:
        return
    try:
        import learn
        extra = {"n": n, "lean": lean_short(n, price)} if n else None
        learn.record(state, "insider", tk, "up", conf, "rules", text, price, extra=extra)
    except Exception as e:
        log.warning("Insider learning record failed: %s", type(e).__name__)


# 💰 Follow-up (owner 2026-12-01, COHR): a director bought $15M, was posted, then bought $37M more — no second post,
# because only a NEW buyer re-posts, and after 14 days the older buyer leaves the window. Each posted cluster is
# followed on its own for FOLLOW_DAYS. Information only: not scored and not traded (studied 2026-12-01: single $10M+
# buyers beat small caps over 3 months in only 22 of 63 cases).
FOLLOW_DAYS = 30
FOLLOW_MIN_USD = 5_000_000
FOLLOW_MAX = 3


def _buy_key(r):
    return [r[0], r[3], r[6] if len(r) > 6 else None]     # a joint filing of one purchase has the same key


def follow_start(st, tk, book_rows, total, px, today):
    """Remember a cluster that was just posted (everything in the book now counts as already known)."""
    old = st.setdefault("follow", {}).get(tk)
    st["follow"][tk] = {"d": today, "usd": total, "px": px, "n": old["n"] if old else 0,
                        "accs": [r[5] for r in book_rows], "keys": [_buy_key(r) for r in book_rows]}


def follow_up(st, tk, book_rows):
    """(new rows, new usd, total usd) when buys since the last post at least double it and add FOLLOW_MIN_USD."""
    f = st.get("follow", {}).get(tk)
    if not f or f["n"] >= FOLLOW_MAX:
        return None
    new, keys = [], [list(k) for k in f["keys"]]
    for r in sorted(book_rows):
        if r[5] in f["accs"] or _buy_key(r) in keys:
            continue
        keys.append(_buy_key(r))
        new.append(r)
    # rows leave the book after ~16 days: keep what was counted, so slow buying still adds up
    got = {r[5]: r for r in f.get("new", [])}
    got.update({r[5]: r for r in new})
    f["new"] = sorted(got.values())
    add = sum(r[3] for r in f["new"])
    if add < FOLLOW_MIN_USD or add < f["usd"]:
        return None
    return f["new"], add, f["usd"] + add


def follow_message(tk, company, new, add, total, now_px=None, px0=None, cap=None, dv=None):
    lines = [f"💰 <b>${tk}</b> INSIDERS KEEP BUYING — {_usd(add)} more since the last post, {_usd(total)} in total",
             html.escape(company)]
    for d, owner, role, usd, plan, *_ in new[-8:]:
        lines.append(f"• {datetime.strptime(d, '%Y-%m-%d').strftime('%b %d')} · {html.escape(owner.title())} "
                     f"({html.escape(role)}) · {_usd(usd)}" + (" · pre-planned (10b5-1)" if plan else ""))
    if now_px and px0 and AVG_SANE[0] <= now_px / px0 <= AVG_SANE[1]:
        lines.append(f"price now ${now_px:,.2f} ({(now_px / px0 - 1) * 100:+.0f}% since the last post ${px0:,.2f})")
    elif now_px:
        lines.append(f"price now ${now_px:,.2f}")
    lines += size_lines(total, cap, dv, stats=False)     # the study measured clusters when posted, not running totals
    lines.append(f'<a href="https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&amp;type=4&amp;'
                 f'owner=include&amp;CIK={urllib.parse.quote(tk)}">SEC filings</a>')
    lines.append("<i>Information, not a buy signal: in the year to Sep 2026 only 22 of 63 single $10M+ insider buys "
                 "beat small caps over 3 months. Not advice.</i>")
    return "\n".join(lines)


# ---------------------------------------------------------------- watcher
class InsiderWatch:
    def __init__(self, send_main, send_other, watchlist):
        self.send_main, self.send_other = send_main, send_other    # send(text, silent)
        self.watch = set(watchlist)
        self.thread, self.result = None, None
        self.last = float("-inf")

    @staticmethod
    def enabled():
        return ON and bool(SEC_CONTACT)

    @staticmethod
    def label():
        return (f"ON (all US stocks, every {SCAN_SECONDS // 60} min: 2+ officers/directors buying within "
                f"{CLUSTER_DAYS} days, ≥ {_usd(CLUSTER_MIN_USD)})")

    def _scan(self, seen, hist_done=frozenset()):
        """Background thread: new filings -> [(acc, parsed or None, issuer cik)], plus for each company with a new
        officer/director buy that wasn't looked up lately, its other Form 4s of the last 14 days."""
        new, stop = [], False
        for page in range(MAX_PAGES):
            for acc, cik in feed_page_retry(page * 100):
                if acc in seen:
                    stop = True
                    break
                if all(a != acc for a, _ in new):
                    new.append((acc, cik))
            if stop or len(new) >= MAX_FILINGS:
                break
            time.sleep(0.3)
        out = []
        for acc, cik in new[:MAX_FILINGS]:
            try:
                out.append((acc, parse_form4(filing_xml(cik, acc)), cik))
            except Exception:
                out.append((acc, None, cik))
            time.sleep(SEC_PAUSE)
        # filings seen in earlier scans are read again here: their SALES matter for the net check (AUGO 2026-12-08:
        # the director's sales were filed days before his buy, so the feed had already passed them)
        have = {a for a, _, _ in out}
        looked = []
        for cik in dict.fromkeys(c for _, f, c in out if f and f["buys"] and f["officer_or_director"]):
            if cik in hist_done or len(looked) >= HIST_COMPANIES:
                continue
            looked.append(cik)
            try:
                accs = [a for a in recent_form4(cik) if a not in have][:HIST_MAX]
            except Exception:
                continue
            time.sleep(SEC_PAUSE)
            for acc in accs:
                try:
                    out.append((acc, parse_form4(filing_xml(cik, acc)), cik))
                    have.add(acc)
                except Exception:
                    pass
                time.sleep(SEC_PAUSE)
        return {"filings": out, "looked": looked}

    def check(self, state):
        st = state.setdefault("_insb", {})
        changed = False
        if self.thread and not self.thread.is_alive():
            res, self.thread, self.result = self.result, None, None
            if res is not None:
                changed |= self._finish(st, res, state)
        if not self.thread and time.monotonic() - self.last >= SCAN_SECONDS:
            self.last = time.monotonic()
            seen = set(st.get("seen", []))
            hist = {int(k) for k in st.get("hist", {})}

            def run():
                try:
                    self.result = self._scan(seen, hist)
                except Exception as e:
                    log.warning("Insider scan failed: %s", type(e).__name__)
                    self.result = None
            self.thread = threading.Thread(target=run, daemon=True)
            self.thread.start()
        return changed

    def _finish(self, st, res, state=None, now=None):
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        first = not st.get("init")
        st["init"] = True
        seen = st.setdefault("seen", [])
        book = st.setdefault("book", {})
        posted = st.setdefault("posted", {})          # ticker -> [first day of cluster, owners when last posted, posts]
        names = st.setdefault("names", {})
        if isinstance(res, list):   # older shape: [(acc, parsed)]
            res = {"filings": res, "looked": []}
        hist = st.setdefault("hist", {})
        for cik in res.get("looked", []):
            hist[str(cik)] = today
        for k in [k for k, d in hist.items() if d < (datetime.strptime(today, "%Y-%m-%d")
                                                       - timedelta(days=CLUSTER_DAYS)).strftime("%Y-%m-%d")]:
            del hist[k]
        res = res["filings"]
        touched, buys = set(), 0
        sbook = st.setdefault("sells", {})
        seen_set = set(seen)
        for acc, f, *_ in res:
            if acc not in seen_set:
                seen.append(acc)
                seen_set.add(acc)
            if f and real_ticker(f["ticker"]):
                add_sells(sbook, f, acc, today)
            if f and real_ticker(f["ticker"]) and add_buys(book, f, acc, today):
                buys += 1
                touched.add(f["ticker"])
                names[f["ticker"]] = f["company"][:60]
                if _:
                    st.setdefault("ciks", {})[f["ticker"]] = _[0]
        del seen[:-3000]
        cut = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=CLUSTER_DAYS)).strftime("%Y-%m-%d")
        for tk in list(sbook):          # keep sales only for stocks with insider buys, inside the window
            sbook[tk] = [r for r in sbook[tk] if r[0] >= cut]
            if tk not in book or not sbook[tk]:
                del sbook[tk]
        sent = 0
        now = time.time() if now is None else now
        pend = st.setdefault("pend", {})              # ticker -> time of its latest new buy (cluster waiting)
        for tk in touched:
            pend[tk] = now
        for tk in sorted(pend):
            if tk not in book:
                del pend[tk]
                continue
            if now - pend[tk] < HOLD_SECONDS and not first:
                continue          # more filings for this cluster may come in the next scan
            del pend[tk]
            c = cluster(book[tk], today, sells=sbook.get(tk))
            p = posted.get(tk)
            # no cluster any more, or already posted with as many buyers (or often enough): 💰 follow-up at most
            if not c or (p and p[0] >= c[2][0][0] and (c[0] <= p[1] or p[2] >= POST_MAX)):
                if first or sent >= MAX_POSTS:
                    if sent >= MAX_POSTS and tk in st.get("follow", {}):
                        pend[tk] = now     # not lost: next scan
                    continue
                fu = follow_up(st, tk, book[tk])
                if fu:
                    try:
                        px = price_now(tk)
                    except Exception:
                        px = None
                    f = st["follow"][tk]
                    (self.send_main if tk in self.watch else self.send_other)(
                        follow_message(tk, names.get(tk, tk), *fu, px, f["px"],
                                       market_cap(tk, px, st.get("ciks", {}).get(tk)), dollar_volume(tk)), False)
                    sent += 1
                    f.pop("new", None)
                    f.update(usd=fu[2], px=px or f["px"], d=today, n=f["n"] + 1,
                             accs=f["accs"] + [r[5] for r in book[tk]], keys=f["keys"] + [_buy_key(r) for r in book[tk]])
                continue
            n, total, rows = c
            if not first and fund_cik(st, st.get("ciks", {}).get(tk)):
                log.info("Insider scan: %s is a fund / BDC — cluster not posted", tk)
                continue
            was = p[1] if p and p[0] >= rows[0][0] else None
            posted[tk] = [rows[0][0], n, (p[2] + 1) if p and p[0] >= rows[0][0] else 1]
            if first:
                continue          # first scan: only learn
            sh = sum(r[6] for r in rows if len(r) > 6)
            avg = sum(r[3] for r in rows if len(r) > 6) / sh if sh else None
            try:
                px = price_now(tk)
            except Exception:
                px = None
            text, loud = message(tk, names.get(tk, tk), n, total, rows, market_cap(tk, px, st.get("ciks", {}).get(tk)), px, avg,
                                 dollar_volume(tk), sold_by(sbook.get(tk), today))
            if was:
                text = text.replace("INSIDER CLUSTER BUY", f"INSIDER CLUSTER BUY (update: {n - was} more since the "
                                                           f"last post)", 1)
            try:
                import context
                ctx = context.lines(tk, market=False)
                if ctx:
                    text += "\n" + "\n".join(ctx)
            except Exception:
                pass
            try:      # 🔍 A + 📏 C (owner 2026-12-08 "PROCEED with a b c")
                import factcheck
                cik = st.get("ciks", {}).get(tk)
                fc = factcheck.planned_sales_line(factcheck.planned_sales(cik))
                # owner 2026-12-09 (TMS "all good?"): $967k shown, $2.15M since Nov 18; Dec 3 warrant-swap 8-K unseen
                run = factcheck.run_line(factcheck.buying_run(cik), total, rows[0][0])
                k8 = factcheck.eightk_line(factcheck.recent_8k(cik))
                import learn
                tr = learn.source_line("insider")
                text += "".join("\n" + x for x in (run, k8, fc, tr) if x)
            except Exception as e:
                log.warning("Insider fact-check failed: %s", type(e).__name__)
            hz = horizon_lines(n, px, daily_sigma(tk))   # 🔭 at the very end (owner 2026-11-23)
            if hz:
                text += "\n" + "\n".join(hz)
            if sent >= MAX_POSTS:
                log.info("Insider scan: more clusters than %d in one scan; rest skipped", MAX_POSTS)
                break
            (self.send_main if tk in self.watch else self.send_other)(text, not loud)
            sent += 1
            follow_start(st, tk, book[tk], total, px, today)
            _score(state, tk, "high" if loud else "low", f"{n} insiders bought {_usd(total)}", px, n=n)
        cut = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=CLUSTER_DAYS + 2)).strftime("%Y-%m-%d")
        for tk in list(book):
            book[tk] = [r for r in book[tk] if r[0] >= cut]
            if not book[tk]:
                del book[tk]
        for tk in [t for t, p in posted.items() if p[0] < cut]:
            del posted[tk]
        fcut = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=FOLLOW_DAYS)).strftime("%Y-%m-%d")
        follow = st.setdefault("follow", {})
        for tk in [t for t, f in follow.items() if f["d"] < fcut]:
            del follow[tk]
        for tk in [t for t in names if t not in book and t not in posted and t not in follow]:
            del names[tk]
        log.info("Insider scan: %d new filings, %d with open-market buys, %d clusters sent%s", len(res), buys, sent,
                 " (first scan: none sent)" if first else "")
        return True
