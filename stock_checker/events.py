"""Upcoming market events for the bar at the top of the report.

state/events.json holds two lists:
  macro    - Fed meetings, data releases, deadlines. Written by RADAR (Claude
             looks up the next ~10 days); each entry:
             {"date": "2026-12-18", "time": "8:30 ET", "title": "...",
              "level": "high"|"med"|"low", "exp": "...", "last": "...",
              "note": "what it means for you", "hits": ["LEN", ...]}
  earnings - filled by `python -m stock_checker.events`: every name on the
             scanner that isn't benched (D/F), plus sector bellwethers, that
             reports in the next 7 days, with the options-implied move and how
             far it actually moved on its last 4 reports.
"""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import requests

from .constants import STATE_DIR

EVENTS_FILE = STATE_DIR / "events.json"
DAYS = 7

# Reports that move whole sectors - shown even when not on the scanner
BELLWETHERS = {
    "NVDA", "AVGO", "AMD", "MU", "TSM", "ASML", "MSFT", "AAPL", "AMZN", "GOOGL",
    "META", "TSLA", "NFLX", "ORCL", "CRM", "JPM", "BAC", "GS", "WFC", "MS",
    "UNH", "LLY", "COST", "WMT", "HD", "TGT", "NKE", "FDX", "CAT", "XOM", "BA",
}


def load() -> dict:
    try:
        return json.loads(EVENTS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"macro": [], "earnings": []}


def save(data: dict):
    EVENTS_FILE.write_text(json.dumps(data, indent=1), encoding="utf-8")


def _nasdaq_day(day: date) -> list:
    """Nasdaq's earnings calendar for one day: [(symbol, when, eps_est)]."""
    try:
        r = requests.get("https://api.nasdaq.com/api/calendar/earnings",
                         params={"date": day.isoformat()},
                         headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
                         timeout=15)
        rows = ((r.json().get("data") or {}).get("rows")) or []
    except Exception:
        return []
    when = {"time-pre-market": "pre", "time-after-hours": "after"}
    # past days also carry the actual "eps" and "surprise" (%)
    return [(row["symbol"].strip().upper(), when.get(row.get("time"), ""),
             (row.get("epsForecast") or "").strip(), (row.get("eps") or "").strip(),
             (row.get("surprise") or "").strip()) for row in rows if row.get("symbol")]


def _universe() -> tuple:
    """(scanner names that aren't benched, held tickers)."""
    def j(name):
        try:
            return json.loads((STATE_DIR / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
    ratings, q, h = j("user_ratings.json"), j("quality.json"), j("holdings.json")
    held = set(h.get("positions", {})) | set(h.get("manual", {}))
    ok = {t for t in ratings if not (q.get(t) or {}).get("benched")}
    return ok | held, held


def _implied_move(t, price: float, day: date, after: bool = False):
    """ATM straddle on the first expiry on/after the report, as % of price."""
    try:
        exps = [e for e in t.options if date.fromisoformat(e) > day or (not after and date.fromisoformat(e) == day)]
        if not exps or not price:
            return None
        ch = t.option_chain(exps[0])

        def mid(df):
            row = df.iloc[(df["strike"] - price).abs().argsort()[:1]].iloc[0]
            m = (row["bid"] + row["ask"]) / 2 if row["bid"] > 0 and row["ask"] > 0 else row["lastPrice"]
            return float(m)
        return round((mid(ch.calls) + mid(ch.puts)) / price * 100, 1)
    except Exception:
        return None


def _past_moves(t, n: int = 4) -> list:
    """Signed % reaction on the last n reports (before-open: that day's move;
    after-close: the next day's)."""
    try:
        ed = t.get_earnings_dates(limit=12)
        hist = t.history(period="2y")["Close"]
        hist.index = hist.index.tz_localize(None).normalize()
        out = []
        for ts in sorted(ed.index[ed.index < datetime.now(ed.index.tz)], reverse=True)[:n]:
            d = ts.tz_localize(None).normalize()
            after = ts.hour >= 12
            before_px = hist[hist.index <= d] if after else hist[hist.index < d]
            react = hist[hist.index > d] if after else hist[hist.index >= d]
            if len(before_px) and len(react):
                out.append(round(float(react.iloc[0] / before_px.iloc[-1] - 1) * 100, 1))
        return out
    except Exception:
        return []


def _detail(item: dict) -> dict:
    import yfinance as yf
    t = yf.Ticker(item["ticker"])
    try:
        price = float(t.fast_info["last_price"])
    except Exception:
        price = None
    item["exp_move"] = _implied_move(t, price, date.fromisoformat(item["date"]), item["when"] == "after")
    item["past"] = _past_moves(t)
    return item


def _num(v):
    try:
        return float(str(v).replace("$", "").replace(",", "").replace("(", "-").replace(")", ""))
    except (TypeError, ValueError):
        return None


def _result(e: dict) -> dict:
    """How a report went: EPS vs estimate and the stock's reaction. Before
    the open: that day's move. After the close: the next day's move, or the
    after-hours move if the next session hasn't happened yet."""
    import yfinance as yf
    t = yf.Ticker(e["ticker"])
    day = date.fromisoformat(e["date"])
    try:  # yfinance fills reported EPS the same evening; Nasdaq the next day
        ed = t.get_earnings_dates(limit=4)
        row = next((r for ts, r in ed.iterrows() if ts.date() == day), None)
        if row is not None and row.notna()["Reported EPS"]:
            e["eps"], e["est"] = float(row["Reported EPS"]), float(row["EPS Estimate"])
            e["surprise"] = round(float(row["Surprise(%)"]), 1)
            if not e.get("when"):
                e["when"] = "after" if ed.index[ed.index.date == day][0].hour >= 12 else "pre"
    except Exception:
        pass
    try:
        h = t.history(period="1mo")["Close"].dropna()
        h.index = h.index.tz_localize(None).normalize()
        d = datetime(day.year, day.month, day.day)
        after = e.get("when") == "after"
        base = h[h.index <= d] if after else h[h.index < d]
        react = h[h.index > d] if after else h[h.index >= d]
        if len(base) and len(react):
            e["move"], e["move_kind"] = round((react.iloc[0] / base.iloc[-1] - 1) * 100, 1), "day"
        elif len(base):  # reaction day is today (no daily bar yet) or tonight's after-hours
            from .data import get_live_price
            live = get_live_price(e["ticker"])
            if live:
                kind = "AH" if after and day == date.today() else "today"
                e["move"], e["move_kind"] = round((live / base.iloc[-1] - 1) * 100, 1), kind
    except Exception:
        pass
    return e


def refresh_earnings(days: int = DAYS, back: int = 4) -> list:
    """Upcoming reports for the next `days`, and results of the last `back`
    days (kept in "results", with the implied move saved before the report)."""
    universe, held = _universe()
    want = universe | BELLWETHERS
    today = date.today()
    old = load()
    before = {(e["ticker"], e["date"]): e for e in old.get("earnings", []) + old.get("results", [])}
    found, past = [], []
    for i in range(-back, days + 1):
        d = today + timedelta(days=i)
        if d.weekday() >= 5:
            continue
        for sym, when, est, eps, surprise in _nasdaq_day(d):
            if sym not in want:
                continue
            e = {"ticker": sym, "date": d.isoformat(), "when": when, "eps_est": est,
                 "held": sym in held, "bellwether": sym in BELLWETHERS and sym not in universe}
            if d >= today:
                found.append(e)
            if d <= today:
                prev = before.get((sym, e["date"]), {})
                r = dict(e, exp_move=prev.get("exp_move"), past=prev.get("past", []))
                if _num(eps) is not None:
                    r["eps"], r["est"], r["surprise"] = _num(eps), _num(est), _num(surprise)
                past.append(r)
        time.sleep(0.3)
    with ThreadPoolExecutor(6) as ex:
        found = list(ex.map(_detail, found))
    exp_today = {(e["ticker"], e["date"]): e.get("exp_move") for e in found}
    for r in past:  # today's reporters: the implied move just computed
        if r.get("exp_move") is None:
            r["exp_move"] = exp_today.get((r["ticker"], r["date"]))
    with ThreadPoolExecutor(6) as ex:
        past = list(ex.map(_result, past))
    data = load()
    data["earnings"], data["earnings_updated"] = found, datetime.now().isoformat(timespec="minutes")
    data["results"] = [r for r in past if r.get("eps") is not None or r.get("move") is not None]
    save(data)
    return found


if __name__ == "__main__":
    for r in sorted(load().get("results", []), key=lambda r: r["date"]) if "--results" in __import__("sys").argv else []:
        print(r)
    for e in refresh_earnings():
        print(e["date"], e["when"] or "?", e["ticker"], "held" if e["held"] else "",
              f'±{e["exp_move"]}%' if e["exp_move"] else "", e["past"])
