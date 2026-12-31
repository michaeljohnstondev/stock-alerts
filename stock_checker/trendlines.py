"""T1: one trendline per stock, separate from the R1-R4 ladder.

Stored as user_ratings[TICKER]["t1"] = {"t1", "p1", "t2", "p2", "price",
"set"}: the line through two lows (unix seconds, prices) you click on the
dashboard chart, plus "price", the line's value today. refresh() moves
that price before each scan; the report lists names at or near it.

A broken line stops climbing: two daily closes in a row more than
BREAK_PCT under the line freeze it at the line's value on the break day
and mark it "broken", for you to redraw or clear.
"""

import json
import shutil
import time
from datetime import date, datetime

from .constants import USER_RATINGS_FILE

BREAK_PCT = 0.02
BREAK_CLOSES = 2


def value_at(trend: dict, ts: float) -> float:
    """The line's price at unix time ts (extended past either point)."""
    t1, p1, t2, p2 = trend["t1"], trend["p1"], trend["t2"], trend["p2"]
    if t2 == t1:
        return p2
    return p1 + (p2 - p1) * (ts - t1) / (t2 - t1)


def _broken_on(symbol: str, trend: dict) -> tuple | None:
    """(date, line value) of a break in the recent closes, else None."""
    try:
        from .data import fetch_stock_data
        df = fetch_stock_data(symbol, period="1mo")
    except Exception:
        return None
    if df is None or len(df) < BREAK_CLOSES:
        return None
    run = 0
    for ts, close in df["Close"].items():
        t = ts.timestamp()
        if t <= trend["t2"]:
            continue                      # only after the line was drawn
        line = value_at(trend, t)
        run = run + 1 if close < line * (1 - BREAK_PCT) else 0
        if run >= BREAK_CLOSES:
            return ts.date().isoformat(), round(line, 2)
    return None


def refresh(path=USER_RATINGS_FILE, now: float | None = None) -> list[str]:
    """Move every trendline rung to today's value; freeze broken ones.
    Returns one line per change, for the scan log."""
    if not path.exists():
        return []
    ratings = json.loads(path.read_text(encoding="utf-8"))
    now = now or time.time()
    notes, changed = [], False
    for symbol, entry in ratings.items():
        line = entry.get("t1")
        if not line or line.get("broken"):
            continue
        brk = _broken_on(symbol, line)
        if brk:
            line["broken"], line["price"] = brk[0], brk[1]
            notes.append(f"{symbol} T1 trendline broke {brk[0]}: frozen at ${brk[1]:.2f}")
            changed = True
            continue
        new = round(value_at(line, now), 2)
        if new != line.get("price"):
            line["price"] = new
            changed = True
    if changed:
        backup = path.parent.parent / "backups" / "dashboard"
        backup.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup / f"user_ratings_{datetime.now():%Y%m%d_%H%M%S}_trend.json")
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(ratings, indent=2), encoding="utf-8")
        tmp.replace(path)
    return notes


T1_NEAR_PCT = 2.5


def t1_rows(ratings: dict, prices: dict) -> list[dict]:
    """Names at or within T1_NEAR_PCT of their T1 line, nearest first."""
    rows = []
    for t, e in ratings.items():
        line, price = e.get("t1"), prices.get(t)
        if not line or not price or not line.get("price"):
            continue
        pct = (price / line["price"] - 1) * 100
        if pct <= T1_NEAR_PCT:
            rows.append({"ticker": t, "price": price, "line": line["price"],
                         "pct": round(pct, 2), "broken": line.get("broken")})
    return sorted(rows, key=lambda r: r["pct"])
