"""Endpoints for the terminal dashboard (web/app/terminal).

Unlike api/main.py, these read the scanner's own state files and Schwab
directly instead of Postgres:

- state/*.json is where ladders, holdings and notes actually live. Postgres
  gets a copy after each scan, but the files are the source of truth and
  are current the moment a scan or a sync touches them.
- Prices and candles come from Schwab through stock_checker.broker, the
  same logged-in client the scanner uses, so there is no second login.

Read-only for state, except the two "run" endpoints, which start the same
commands you would type yourself: the scanner, or Claude Code with "radar".
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state"
if str(ROOT) not in sys.path:          # so `stock_checker` and `schwab_sync` import
    sys.path.insert(0, str(ROOT))

router = APIRouter(prefix="/dash", tags=["dashboard"])

QUICK_WIN_PCT = 2.0                    # mirrors stock_checker.ratings_runner


# ---------------------------------------------------------------- state files

_file_cache: dict[str, tuple[float, object]] = {}


def _load(name: str):
    """Read a state file, re-reading only when its mtime changes.

    The scanner rewrites these files; caching on mtime means the dashboard
    always sees the latest scan without re-parsing 2 MB on every request.
    """
    path = STATE / name
    mtime = path.stat().st_mtime
    hit = _file_cache.get(name)
    if hit and hit[0] == mtime:
        return hit[1]
    data = json.loads(path.read_text(encoding="utf-8"))
    _file_cache[name] = (mtime, data)
    return data


def _positions() -> dict:
    return _load("holdings.json").get("positions", {})


def _ladder(entry: dict) -> tuple[list[dict], float | None]:
    """(buy rungs 1-4 sorted high to low, the 5-star price or None).

    In user_ratings.json the 5-star price is stored as one more "buy" with
    rating 5, so it is split out here.
    """
    buys = [b for b in entry.get("buys", []) if b.get("rating") != 5]
    five = next((b["price"] for b in entry.get("buys", []) if b.get("rating") == 5), None)
    return sorted(buys, key=lambda b: -b["price"]), five


# "Needs charting": a ladder that no longer fits the chart. Thresholds:
STALE_DAYS = 90          # a hand-set rung older than this (where it has a date)
STALE_MOVE = 0.20        # price moved 20%+ since you set the rung
FAR_ABOVE = 0.20         # price 20%+ above R1: the ladder is left far behind
SPENT_UNDER = 0.10       # price 10%+ under R4: the ladder is used up


CHARTED_DAYS = 28       # "you charted this" mark: something hand-set in the last 4 weeks


def _charted_days(entry: dict) -> int | None:
    """Days since you last set a line on this stock yourself (a rung, T0,
    T1 or your sell price), or None if not within CHARTED_DAYS."""
    dates = [b.get("set") for b in entry.get("buys") or [] if b.get("source") == "hand"]
    dates += [(entry.get(k) or {}).get("set") for k in ("t0", "t1")]
    dates.append(entry.get("sell_at_set"))
    ages = []
    for d in dates:
        try:
            ages.append((date.today() - date.fromisoformat(str(d)[:10])).days)
        except ValueError:
            pass
    newest = min(ages, default=None)
    return newest if newest is not None and newest <= CHARTED_DAYS else None


def _needs_chart(entry: dict, buys: list[dict], price: float | None) -> list[str]:
    """Why this stock's buy ladder should be redrawn; [] when it looks fine.

    Most old rungs carry no date, so the age check only covers rungs set
    from the terminal (which stamps them). Distance from today's price
    covers everything else.
    """
    if not price:
        return []
    if not buys:
        return ["no buy ladder"]
    why = []
    r1, r4 = buys[0]["price"], buys[-1]["price"]
    if price > r1 * (1 + FAR_ABOVE):
        why.append(f"price {(price / r1 - 1) * 100:.0f}% above R1")
    if price < r4 * (1 - SPENT_UNDER):
        why.append(f"{(1 - price / r4) * 100:.0f}% under R4 (ladder used up)")
    today = date.today()
    ages = [(today - date.fromisoformat(b["set"][:10])).days for b in buys if b.get("set")]
    if ages and max(ages) > STALE_DAYS:
        why.append(f"a rung was set {max(ages)} days ago")
    moved = [abs(price / b["set_price"] - 1) for b in buys if b.get("set_price")]
    if moved and max(moved) >= STALE_MOVE:
        why.append(f"moved {max(moved) * 100:.0f}% since you set it")
    if entry.get("source") == "auto":
        why.append("auto ladder, never reviewed")
    return why


def _sell_line(symbol: str, positions: dict, entry: dict | None = None) -> float | None:
    """Held names only: your saved sell price, else cost +2% (same rule as the scanner)."""
    from stock_checker.ratings_runner import sell_line
    basis = (positions.get(symbol) or (0, 0))[1]
    return sell_line(basis, entry or {}) if basis else None


def _sell_custom(symbol: str, positions: dict, entry: dict) -> bool:
    basis = (positions.get(symbol) or (0, 0))[1]
    return bool(basis and entry.get("sell_at")
                and abs((entry.get("sell_at_cost") or 0) - basis) < 0.005)


def _pct(price: float | None, target: float | None) -> float | None:
    if not price or not target:
        return None
    return round((price / target - 1) * 100, 2)


# --------------------------------------------------------------------- quotes

_quote_cache: dict = {"at": 0.0, "data": {}}
QUOTE_TTL = 15          # seconds; the whole book is ~5 Schwab requests


def _quotes(symbols: list[str]) -> dict:
    """{symbol: {price, change_pct}} for many symbols, cached briefly."""
    now = time.time()
    if now - _quote_cache["at"] < QUOTE_TTL and all(s in _quote_cache["data"] for s in symbols):
        return _quote_cache["data"]
    from stock_checker.broker import _get_client
    out: dict = {}
    c = _get_client()
    if c is None:
        return out
    for i in range(0, len(symbols), 100):
        names = {s.replace("-", "/"): s for s in symbols[i:i + 100]}
        try:
            r = c.get_quotes(list(names))
            if r.status_code != 200:
                continue
            for sym, q in r.json().items():
                quote = q.get("quote") or {}
                reg = q.get("regular") or {}
                price = reg.get("regularMarketLastPrice") or quote.get("lastPrice")
                if price and sym in names:
                    out[names[sym]] = {
                        "price": float(price),
                        "change_pct": reg.get("regularMarketPercentChange", quote.get("netPercentChange")),
                    }
        except Exception:
            continue
    _quote_cache.update(at=now, data=out)
    return out


# ------------------------------------------------------------------ endpoints

@router.get("/watchlist")
def watchlist() -> list[dict]:
    """Every laddered or held symbol with its live price and rung distances."""
    ratings = _load("user_ratings.json")
    notes = _load("notes.json")
    positions = _positions()
    quality = _load("quality.json")
    symbols = sorted(set(ratings) | set(positions))
    quotes = _quotes(symbols)

    rows = []
    for s in symbols:
        q = quotes.get(s, {})
        price = q.get("price")
        buys, five = _ladder(ratings.get(s, {}))
        # The next rung to watch is the highest one still below the price.
        next_rung = next((b for b in buys if price and price > b["price"]), None)
        under = [b for b in buys if price and price <= b["price"]]
        sell = _sell_line(s, positions, ratings.get(s))
        # The single closest line, either side of the price: a rung just
        # crossed counts as near too, not only the next one below.
        t1 = (ratings.get(s) or {}).get("t1") or {}
        lines = ([("5★", five), ("T1", t1.get("price"))]
                 + [(f"R{b['rating']}", b["price"]) for b in buys] + [("Sell", sell)])
        near = min(((label, _pct(price, p)) for label, p in lines if p and price),
                   key=lambda x: abs(x[1]), default=(None, None))
        rows.append({
            "symbol": s,
            "price": price,
            "change_pct": q.get("change_pct"),
            "held": s in positions,
            "shares": (positions.get(s) or [None])[0],
            "five_star": five,
            "five_star_pct": _pct(price, five),
            "deepest_hit": max((b["rating"] for b in under), default=0),
            "next_rung": next_rung and next_rung["rating"],
            "next_rung_price": next_rung and next_rung["price"],
            "next_rung_pct": next_rung and _pct(price, next_rung["price"]),
            "sell_line": sell,
            "sell_pct": _pct(price, sell),
            "ai": (notes.get(s) or {}).get("ai"),
            "mgmt": (notes.get(s) or {}).get("mgmt"),
            "product": (notes.get(s) or {}).get("product"),
            # The scanner's quality bench (stock_checker/quality.py): weak
            # business + product, or D/F management. Never your holdings.
            "benched": bool((quality.get(s) or {}).get("benched")) and s not in positions,
            "bench_why": (quality.get(s) or {}).get("why"),
            "near_label": near[0],
            "near_pct": near[1],
            # R1-R4 prices, for coloring the row by how close it is to a buy
            "rungs": {str(b["rating"]): b["price"] for b in buys if 1 <= b["rating"] <= 4},
            "needs_chart": _needs_chart(ratings.get(s) or {}, buys, price),
            "charted_days": _charted_days(ratings.get(s) or {}),
        })
    return rows


@router.get("/stock/{symbol}")
def stock(symbol: str) -> dict:
    symbol = symbol.upper()
    ratings = _load("user_ratings.json")
    positions = _positions()
    if symbol not in ratings and symbol not in positions:
        raise HTTPException(404, f"{symbol} has no ladder and is not held")
    entry = ratings.get(symbol, {})
    note = _load("notes.json").get(symbol, {})
    buys, five = _ladder(entry)
    q = _quotes([symbol]).get(symbol) or {}
    pos = positions.get(symbol)
    grades = [{"key": k, "label": label, "grade": note.get(k), "why": note.get(f"{k}_why"),
               "by": note.get(f"{k}_by"), "set": note.get(f"{k}_set"), "editable": True}
              for k, label in NOTE_GRADES]
    # Pricing and Fundamentals come from the scanner's fundamentals score,
    # recomputed every scan, so they are shown but not hand-editable.
    pricing, fundamentals = _value_grades(symbol)
    # Order: Product, Management, Fundamentals, Pricing, then the rest.
    grades[2:2] = [fundamentals, pricing]
    return {
        "symbol": symbol,
        "price": q.get("price"),
        "change_pct": q.get("change_pct"),
        "what": note.get("what"),
        "outlook": note.get("outlook"),
        "grades": grades,
        "graded": note.get("updated"),
        "buys": buys,
        "five_star": five,
        "t1": entry.get("t1"),
        "t0": entry.get("t0"),
        "ladder_updated": entry.get("updated"),
        "position": {"shares": pos[0], "cost": pos[1]} if pos else None,
        "sell_line": _sell_line(symbol, positions, entry),
        "sell_custom": _sell_custom(symbol, positions, entry),
        "can_undo": bool(_undo_stack().get(symbol)),
    }


# Display order: what the business is, who runs it, what it costs, then the rest.
NOTE_GRADES = [("product", "Product"), ("mgmt", "Management"), ("ai", "AI"),
               ("o1", "Outlook 1y"), ("o5", "Outlook 5y"), ("o20", "Outlook 20y")]
GRADE_CHOICES = ["A+", "A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D+", "D", "D-", "F"]


def _value_grades(symbol: str) -> tuple[dict, dict]:
    """(Pricing, Fundamentals) rows from the cached fundamentals score.

    Pricing is the valuation part alone (0-25, scaled to 0-100 and lettered
    on the scanner's own VALUE_GRADES scale); Fundamentals is the whole score.
    """
    blank = lambda k, label: {"key": k, "label": label, "grade": None, "why": None,
                              "by": "scanner", "set": None, "editable": False}
    try:
        from stock_checker.constants import VALUE_GRADES
        from stock_checker.data import get_fundamentals
        from stock_checker.scoring import score_value
        v = score_value(get_fundamentals(symbol), "bullish")
    except Exception:
        return blank("pricing", "Pricing"), blank("fundamentals", "Fundamentals")
    if v.get("score") is None:
        return blank("pricing", "Pricing"), blank("fundamentals", "Fundamentals")
    letter = lambda total: next((g for t, g in VALUE_GRADES if total >= t), "F")
    d = v.get("details", {})
    pricing = {**blank("pricing", "Pricing"), "grade": letter(v["valuation"] * 4),
               "why": f"{d.get('valuation', '')} ({v['valuation']}/25)"}
    fundamentals = {**blank("fundamentals", "Fundamentals"), "grade": v["grade"],
                    "why": f"Score {v['score']}/100. " + "; ".join(
                        f"{k}: {d[k]}" for k in ("valuation", "profitability", "health", "growth") if d.get(k))}
    return pricing, fundamentals


_candle_cache: dict[str, tuple[float, list]] = {}
CANDLE_TTL = 60         # short, so a refresh also moves today's candle


@router.get("/candles/{symbol}")
def candles(symbol: str, days: int = Query(365, ge=30, le=3650)) -> list[dict]:
    """Daily OHLCV bars, Schwab first, Yahoo as the fallback."""
    symbol = symbol.upper()
    key = f"{symbol}:{days}"
    hit = _candle_cache.get(key)
    if hit and time.time() - hit[0] < CANDLE_TTL:
        return hit[1]

    bars: list[dict] = []
    try:
        from stock_checker.broker import _get_client
        c = _get_client()
        if c is not None:
            r = c.get_price_history_every_day(
                symbol.replace("-", "/"), start_datetime=datetime.now() - timedelta(days=days))
            if r.status_code == 200:
                bars = [{"time": int(b["datetime"] / 1000), "open": b["open"], "high": b["high"],
                         "low": b["low"], "close": b["close"], "volume": b["volume"]}
                        for b in r.json().get("candles", [])]
    except Exception:
        bars = []
    if not bars:
        import yfinance as yf
        h = yf.Ticker(symbol).history(period=f"{days}d")
        bars = [{"time": int(ts.timestamp()), "open": float(r.Open), "high": float(r.High),
                 "low": float(r.Low), "close": float(r.Close), "volume": float(r.Volume)}
                for ts, r in h.iterrows()]
    bars = _one_bar_per_day(bars)
    _candle_cache[key] = (time.time(), bars)
    return bars


def _one_bar_per_day(bars: list[dict]) -> list[dict]:
    """Schwab sometimes sends a day twice (stamps an hour apart, e.g. around
    midnight), and the chart refuses data that isn't strictly in time order.
    Keep one bar per New York date: the first stamp (so saved trendline points
    still line up) with the newest numbers."""
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    by_day: dict = {}
    for b in sorted(bars, key=lambda x: x["time"]):
        day = datetime.fromtimestamp(b["time"], ny).date()
        if day in by_day:
            by_day[day] = {**b, "time": by_day[day]["time"]}
        else:
            by_day[day] = b
    return sorted(by_day.values(), key=lambda x: x["time"])


# ------------------------------------------------------------------ run jobs
#
# One job at a time, whichever kind. A second scan while one is running
# would fight over the same state files.

_job: dict = {"kind": None, "running": False, "started": None, "finished": None,
              "exit_code": None, "lines": deque(maxlen=400)}
_job_lock = threading.Lock()

# The headless Claude run gets the same memory as the chat only when it starts
# in the folder the chat's memory belongs to (c:\dev), not the project folder.
CLAUDE_CWD = ROOT.parent
CLAUDE_PROMPT = ("radar\n\nThis run was started from the dashboard's Run RADAR button. "
                 "Do the full RADAR job. Never place, preview or send trades, never commit, "
                 "push or publish anything. In the Overview, don't recap the user's own "
                 "trades or fills (what they bought or sold since the last run): they made "
                 "them and don't need a summary. Sell lines go in only as a heads-up, under the "
                 "heading 'Near your sell orders': each ticker and how far it is from its sell "
                 "line (e.g. '[[XLY]] 2.7% under its $X sell'), or 'at/over its $X sell' if "
                 "already there; no counts of shares, no recap. Write every ticker as [[TICKER]] "
                 "(the dashboard turns those into links to the chart). Leave out Schwab "
                 "login reminders too: the dashboard header shows when the login runs out.")
# File writes are allowed only under stock-alerts/state/ (notes, Overview),
# relative to CLAUDE_CWD. One Edit(path) rule covers Edit and Write. The run
# uses the default permission mode on purpose: "acceptEdits" would let it
# write anywhere under c:\dev, and anything not allowed here is refused.
CLAUDE_ALLOWED = ["Read", "Edit(stock-alerts/state/**)",
                  "Grep", "Glob", "WebSearch", "WebFetch",
                  "Bash(python:*)", "Bash(cd:*)", "Bash(sed:*)", "Bash(grep:*)", "Bash(cp:*)",
                  "Bash(cat:*)", "Bash(head:*)", "Bash(tail:*)", "Bash(ls:*)", "Bash(date:*)",
                  "Bash(wc:*)", "Bash(diff:*)", "Bash(PYTHONIOENCODING=utf-8 python:*)"]
CLAUDE_DENIED = ["Bash(git:*)", "Bash(*trade.py*)", "Bash(python trade.py:*)",
                 "mcp__claude-artifacts__publish_files", "mcp__claude-artifacts__publish_version"]


def _run(kind: str, commands: list[tuple[list[str], Path]]) -> None:
    """Run commands in order, streaming their output into the job log."""
    code = 0
    try:
        for cmd, cwd in commands:
            _job["lines"].append(f"$ {' '.join(cmd[:2])} ...")
            # stdin closed: otherwise Claude Code waits 3s for piped input first.
            proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, encoding="utf-8", errors="replace",
                                    env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            for line in proc.stdout:
                line = line.rstrip()
                if line and "httpx" not in line:
                    _job["lines"].append(line)
            code = proc.wait()
            if code != 0:
                break
    except Exception as e:
        _job["lines"].append(f"failed to start: {e}")
        code = -1
    _job.update(running=False, finished=datetime.now().isoformat(timespec="seconds"),
                exit_code=code)


def _start(kind: str, commands) -> dict:
    with _job_lock:
        if _job["running"]:
            raise HTTPException(409, f"A {_job['kind']} run is already going")
        _job.update(kind=kind, running=True, started=datetime.now().isoformat(timespec="seconds"),
                    finished=None, exit_code=None)
        _job["lines"].clear()
    threading.Thread(target=_run, args=(kind, commands), daemon=True).start()
    return status()


@router.post("/run/scan")
def run_scan() -> dict:
    """The plain scanner, then the report page re-render, exactly as RADAR runs them."""
    py = sys.executable
    return _start("scan", [([py, "-u", "-W", "ignore", "run_test.py"], ROOT),
                           ([py, "-W", "ignore", "-m", "stock_checker.html_report"], ROOT)])


@router.post("/run/claude")
def run_claude() -> dict:
    """Full RADAR through Claude Code, with its permissions fenced in."""
    exe = shutil.which("claude")
    if not exe:
        raise HTTPException(500, "Claude Code (claude) is not on PATH")
    cmd = [exe, "-p", CLAUDE_PROMPT,
           "--allowedTools", *CLAUDE_ALLOWED, "--disallowedTools", *CLAUDE_DENIED]
    return _start("claude", [(cmd, CLAUDE_CWD)])


@router.get("/run/status")
def status() -> dict:
    return {k: (list(v)[-60:] if k == "lines" else v) for k, v in _job.items()}


@router.get("/overview")
def overview() -> dict:
    path = STATE / "radar_overview.md"
    return {"markdown": path.read_text(encoding="utf-8") if path.exists() else "",
            "updated": datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="minutes")
            if path.exists() else None}


# --------------------------------------------------------------- ladder edits
#
# The one write path in the dashboard. Each save follows the same rules the
# scripts use: the old rungs go into the entry's "reviews" history, the entry
# is marked "hand" so roll_ladders never auto-replaces it, and the whole file
# is backed up first. Edits are refused while a scan is running, because the
# scanner rewrites this file from the copy it loaded at the start.

from datetime import date
from pydantic import BaseModel, Field


class TrendIn(BaseModel):
    """Two points on the chart (unix seconds, price) the line runs through."""
    t1: int
    p1: float = Field(gt=0)
    t2: int
    p2: float = Field(gt=0)
    broken: str | None = None


class RungIn(BaseModel):
    rating: int = Field(ge=1, le=4)
    price: float = Field(gt=0)


class LadderIn(BaseModel):
    buys: list[RungIn]
    five_star: float | None = Field(default=None, gt=0)


# Undo: before each dashboard change to a stock (rungs, 5-star, T0/T1, sell),
# its whole entry is pushed here; Undo puts the last one back. Edits save as
# you make them, so this is the only way back. Newest last, UNDO_KEEP per stock.
UNDO_FILE = STATE / "dashboard_undo.json"
UNDO_KEEP = 30
BACKUP_KEEP = 300


def _undo_stack() -> dict:
    try:
        return json.loads(UNDO_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _push_undo(symbol: str, before: dict | None) -> None:
    stack = _undo_stack()
    items = stack.setdefault(symbol, [])
    items.append(copy.deepcopy(before))      # None = the stock had no entry yet
    del items[:-UNDO_KEEP]
    UNDO_FILE.write_text(json.dumps(stack, indent=1), encoding="utf-8")


def _write_ratings(data: dict) -> None:
    path = STATE / "user_ratings.json"
    backup_dir = ROOT / "backups" / "dashboard"
    backup_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, backup_dir / f"user_ratings_{datetime.now():%Y%m%d_%H%M%S}.json")
    # Saving as you drag makes many of these; keep the newest BACKUP_KEEP.
    olds = sorted(backup_dir.glob("user_ratings_*.json"))
    for f in olds[:-BACKUP_KEEP]:
        f.unlink(missing_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)       # atomic: a reader never sees a half-written file


def _describe(old: list[dict], new: list[dict]) -> str:
    name = lambda b: "5★" if b["rating"] == 5 else f"R{b['rating']}"
    before = {b["rating"]: b["price"] for b in old}
    after = {b["rating"]: b["price"] for b in new}
    parts = []
    for r in sorted(set(before) | set(after)):
        a, b = before.get(r), after.get(r)
        if a != b:
            label = name({"rating": r})
            parts.append(f"{label} {'-' if a is None else a} -> {'cleared' if b is None else b}")
    return "dashboard: " + ", ".join(parts) if parts else "dashboard: no change"


@router.post("/ladder/{symbol}")
def save_ladder(symbol: str, body: LadderIn) -> dict:
    symbol = symbol.upper()
    if _job["running"]:
        raise HTTPException(409, "A scan is running; save again when it finishes")
    ratings = json.loads((STATE / "user_ratings.json").read_text(encoding="utf-8"))
    before = copy.deepcopy(ratings.get(symbol))
    entry = ratings.setdefault(symbol, {"buys": []})

    rungs = sorted(body.buys, key=lambda r: r.rating)
    if len({r.rating for r in rungs}) != len(rungs):
        raise HTTPException(422, "Each rung number can appear once")
    for hi, lo in zip(rungs, rungs[1:]):
        if lo.price >= hi.price:
            raise HTTPException(422, f"R{lo.rating} must be below R{hi.rating}")

    old = entry.get("buys", [])
    old_by = {b["rating"]: b for b in old}
    today = date.today().isoformat()
    price = (_quotes([symbol]).get(symbol) or {}).get("price")

    def stamped(rating: int, p: float) -> dict:
        prev = old_by.get(rating)
        if prev and abs(prev["price"] - p) < 1e-9:
            return prev                       # unchanged: keep its original stamp
        rung = {"price": round(p, 2), "rating": rating, "set": today, "source": "hand"}
        if price:
            rung["set_price"] = round(price, 2)   # where the stock was when you set it
        return rung

    new = [stamped(r.rating, r.price) for r in rungs]
    if body.five_star:
        new.append(stamped(5, body.five_star))

    if _describe(old, new) == "dashboard: no change":
        return stock(symbol)
    entry.setdefault("reviews", []).append({
        "date": today, "mark": _describe(old, new), "buys": old,
        # so Undo can put the entry back exactly as it was
        "prev_source": entry.get("source"), "prev_updated": entry.get("updated"),
    })
    entry["buys"] = new
    entry["source"] = "hand"
    entry["updated"] = today
    _push_undo(symbol, before)
    _write_ratings(ratings)
    _file_cache.pop("user_ratings.json", None)
    return stock(symbol)


@router.post("/ladder/{symbol}/undo")
def undo_ladder(symbol: str) -> dict:
    """Put this stock back the way it was before its latest dashboard change
    (rungs, 5-star, T0/T1 or sell). Press again to step further back."""
    symbol = symbol.upper()
    if _job["running"]:
        raise HTTPException(409, "A scan is running; try again when it finishes")
    stack = _undo_stack()
    items = stack.get(symbol) or []
    if not items:
        raise HTTPException(409, "Nothing to undo for this stock")
    before = items.pop()
    if not items:
        stack.pop(symbol, None)
    ratings = json.loads((STATE / "user_ratings.json").read_text(encoding="utf-8"))
    if before is None:
        ratings.pop(symbol, None)
    else:
        ratings[symbol] = before
    _write_ratings(ratings)
    UNDO_FILE.write_text(json.dumps(stack, indent=1), encoding="utf-8")
    _file_cache.pop("user_ratings.json", None)
    return stock(symbol)



# --------------------------------------------------------------- grade edits

class GradeIn(BaseModel):
    key: str
    grade: str | None = None
    why: str | None = None


def _write_notes(data: dict) -> None:
    path = STATE / "notes.json"
    backup_dir = ROOT / "backups" / "dashboard"
    backup_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, backup_dir / f"notes_{datetime.now():%Y%m%d_%H%M%S}.json")
    tmp = path.with_suffix(".json.tmp")
    # Same format the RADAR note edits use: 2-space indent, real characters.
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


@router.post("/grades/{symbol}")
def save_grade(symbol: str, body: GradeIn) -> dict:
    """Set one grade by hand. Stamped so you (and Claude) can tell it was yours."""
    symbol = symbol.upper()
    if body.key not in dict(NOTE_GRADES):
        raise HTTPException(422, f"{body.key} is not a hand-set grade")
    if body.grade is not None and body.grade not in GRADE_CHOICES:
        raise HTTPException(422, f"Grade must be one of {', '.join(GRADE_CHOICES)}")
    if _job["running"]:
        raise HTTPException(409, "A run is going; save again when it finishes")
    notes = json.loads((STATE / "notes.json").read_text(encoding="utf-8"))
    note = notes.setdefault(symbol, {})
    if note.get(body.key) == body.grade and (body.why is None or note.get(f"{body.key}_why") == body.why):
        return stock(symbol)
    note[f"{body.key}_prev"] = note.get(body.key)      # one step of history
    if body.grade is None:
        note.pop(body.key, None)
    else:
        note[body.key] = body.grade
    if body.why is not None:
        note[f"{body.key}_why"] = body.why
    note[f"{body.key}_by"] = "hand"
    note[f"{body.key}_set"] = date.today().isoformat()
    _write_notes(notes)
    _file_cache.pop("notes.json", None)
    return stock(symbol)


GRADE_PROMPT = """Reassess the grades for {sym} in stock-alerts/state/notes.json.

Research the company fresh (web search for recent results, guidance and news),
then review each of: product, mgmt, ai, o1, o5, o20, using the same meaning and
style as the existing notes and your memory's stock research template. For each
one, keep the grade if it still holds, or change it, and rewrite its *_why in
one plain sentence. A grade with "{{key}}_by": "hand" was set by the user: only
change it if the evidence clearly says so, and say why. Set "updated" to today.
Edit only the {sym} entry. Finish with a short list: each grade, old -> new
(or "kept"), with the reason. Never trade, commit, push or publish anything."""


@router.post("/run/grade/{symbol}")
def run_grade(symbol: str) -> dict:
    """Claude re-researches one stock and updates its grades in notes.json."""
    symbol = symbol.upper()
    exe = shutil.which("claude")
    if not exe:
        raise HTTPException(500, "Claude Code (claude) is not on PATH")
    # Back up before Claude touches the file, the same as a hand edit.
    backup_dir = ROOT / "backups" / "dashboard"
    backup_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(STATE / "notes.json", backup_dir / f"notes_{datetime.now():%Y%m%d_%H%M%S}_pre_{symbol}.json")
    cmd = [exe, "-p", GRADE_PROMPT.format(sym=symbol),
           "--allowedTools", *CLAUDE_ALLOWED, "--disallowedTools", *CLAUDE_DENIED]
    return _start(f"grade {symbol}", [(cmd, CLAUDE_CWD)])


# ------------------------------------------------------------ fill the rest
#
# Keep the rungs you pinned, fill the others from chart structure. Uses the
# same candidate zones and volatility-scaled spacing as fill_levels.py, but
# fitted between your pins instead of building a ladder from scratch.

class FillIn(BaseModel):
    pinned: dict[int, float]          # rung number (1-4) -> price you want kept


def _zone_reason(z: dict) -> str:
    notes = [m.get("note", m.get("kind", "")) for m in z.get("members", [])]
    return ", ".join(dict.fromkeys(n for n in notes if n))[:120] or "chart level"


FLOOR_MAX_DEPTH = 0.30       # Fill's estimated R4: at most 30% under the lowest set line
FLOOR_FALLBACK_DEPTH = 0.18  # ...or this deep when no chart level fits


@router.post("/fill/{symbol}")
def fill_rest(symbol: str, body: FillIn) -> dict:
    symbol = symbol.upper()
    pinned = {int(k): float(v) for k, v in body.pinned.items() if 1 <= int(k) <= 4 and v > 0}
    ks = sorted(pinned)
    for hi, lo in zip(ks, ks[1:]):
        if pinned[lo] >= pinned[hi]:
            raise HTTPException(422, f"Pinned R{lo} must be below pinned R{hi}")

    from fill_levels import MIN_STEP_CAP, MIN_STEP_FLOOR
    from stock_checker.data import fetch_stock_data
    from stock_checker.ladder_roll import atr_pct
    from suggest_levels import (STRUCTURE_DAYS, _nice, build_candidates, find_pivot_lows,
                                find_shelves, find_unfilled_gaps, project_mas)

    df = fetch_stock_data(symbol, period="3y")
    if df is None or df.empty or len(df) < 20:
        raise HTTPException(422, f"Not enough price history for {symbol}")
    cur = (_quotes([symbol]).get(symbol) or {}).get("price") or float(df["Close"].iloc[-1])
    recent = df.tail(STRUCTURE_DAYS)
    zones = build_candidates(cur, find_shelves(recent, cur), find_pivot_lows(recent),
                             find_unfilled_gaps(recent), project_mas(df))
    for z in zones:
        z["raw"] = sum(m["weight"] for m in z["members"])
    step = min(MIN_STEP_CAP, max(MIN_STEP_FLOOR, atr_pct(df) * 1.5))

    out: dict[int, dict] = {k: {"price": p, "pinned": True, "why": "pinned"} for k, p in pinned.items()}

    # No R4 pinned: estimate the floor first, so the free rungs spread over
    # the whole dip instead of bunching one step under R1. The floor is the
    # strongest chart level deep enough to leave a step per free rung above
    # it, and no more than FLOOR_MAX_DEPTH under the lowest set line.
    if 4 not in pinned:
        base = min(pinned.values()) if pinned else cur
        free_above = 4 - (max(pinned) if pinned else 0) - 1   # free rungs between base and R4
        shallowest = base * (1 - step) ** (free_above + 1)
        deep = [z for z in zones if base * (1 - FLOOR_MAX_DEPTH) <= z["level"] <= shallowest]
        if deep:
            z = max(deep, key=lambda z: z["raw"])
            floor_price = _nice(z["level"], cur)
            why = f"estimated floor: {_zone_reason(z)}"
        else:
            floor_price = _nice(base * (1 - FLOOR_FALLBACK_DEPTH), cur)
            why = f"estimated floor, no chart level in range ({FLOOR_FALLBACK_DEPTH:.0%} under)"
        out[4] = {"price": floor_price, "pinned": False, "why": why}
        pinned = {**pinned, 4: floor_price}   # the rungs above treat it as a floor

    def bounds(k: int) -> tuple[float, float]:
        """(ceiling, floor) for rung k from the nearest set rungs either side."""
        above = [out[j]["price"] for j in range(1, k) if j in out]
        below = [pinned[j] for j in range(k + 1, 5) if j in pinned]
        ceiling = above[-1] * (1 - step) if above else cur
        floor = below[0] * (1 + step) if below else 0.0
        return ceiling, floor

    # Top down: each free rung takes the strongest chart level in its window,
    # leaving room (one step each) for the free rungs still to come below it.
    for k in range(1, 5):
        if k in out:
            continue
        ceiling, floor = bounds(k)
        free_below = sum(1 for j in range(k + 1, 5) if j not in pinned
                         and not any(i in pinned for i in range(k + 1, j)))
        room_floor = floor * (1 + step) ** free_below if floor else 0.0
        window = [z for z in zones if room_floor < z["level"] <= ceiling]
        if window:
            # Prefer the strongest zone near the top of the window, the way
            # fill_levels takes the first level that clears the rung above.
            top = max(z["level"] for z in window)
            near_top = [z for z in window if (top - z["level"]) / cur <= step]
            z = max(near_top, key=lambda z: z["raw"])
            out[k] = {"price": _nice(z["level"], cur), "pinned": False, "why": _zone_reason(z)}
        else:
            # No chart level fits: space it evenly between its neighbours.
            if floor and ceiling <= room_floor:
                # No room under today's price (a rung below was pinned up
                # high): stack one step apart above it instead, so the
                # ladder stays in order (R1 > R2 > R3 > R4).
                price = room_floor
            elif floor:
                gaps = free_below + 2
                price = ceiling - (ceiling - floor / (1 + step) * (1 + step)) / gaps
                price = max(price, floor)
            else:
                price = ceiling * (1 - step)
            why = f"even spacing, no chart level in range (step {step:.1%})"
            if price > cur:
                why = (f"stacked one step apart above your pinned rung (step {step:.1%}); "
                       "it sits above today's price")
            out[k] = {"price": _nice(price, cur), "pinned": False, "why": why}

    return {"symbol": symbol, "price": cur, "step": round(step, 4),
            "rungs": {str(k): out[k] for k in sorted(out)}}



# ------------------------------------------------------------------ sell line

class SellIn(BaseModel):
    price: float | None = Field(default=None, gt=0)   # None = back to cost +2%


@router.post("/sell/{symbol}")
def save_sell(symbol: str, body: SellIn) -> dict:
    """Your own sell price for a held stock. Tied to today's cost basis: buy
    more and it falls back to +2% of the new cost."""
    symbol = symbol.upper()
    if _job["running"]:
        raise HTTPException(409, "A scan is running; save again when it finishes")
    basis = (_positions().get(symbol) or (0, 0))[1]
    if not basis:
        raise HTTPException(422, f"You don't hold {symbol}, so there's no sell line")
    ratings = json.loads((STATE / "user_ratings.json").read_text(encoding="utf-8"))
    before = copy.deepcopy(ratings.get(symbol))
    entry = ratings.setdefault(symbol, {"buys": []})
    if body.price is None:
        if "sell_at" not in entry:
            return stock(symbol)
        entry.pop("sell_at", None)
        entry.pop("sell_at_cost", None)
        entry.pop("sell_at_set", None)
    else:
        entry["sell_at"] = round(body.price, 2)
        entry["sell_at_cost"] = basis
        entry["sell_at_set"] = date.today().isoformat()
    _push_undo(symbol, before)
    _write_ratings(ratings)
    _file_cache.pop("user_ratings.json", None)
    return stock(symbol)


# ---------------------------------------------------------------- favorites
#
# Your starred tickers, in state/favorites.json (a plain list), so they are
# the same in every browser and later on the phone.

FAV_FILE = STATE / "favorites.json"


def _favs() -> list[str]:
    try:
        return json.loads(FAV_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


@router.get("/favorites")
def favorites() -> list[str]:
    return _favs()


class FavIn(BaseModel):
    on: bool


@router.post("/favorites/{symbol}")
def set_favorite(symbol: str, body: FavIn) -> list[str]:
    symbol = symbol.upper()
    favs = [f for f in _favs() if f != symbol]
    if body.on:
        favs.append(symbol)
    tmp = FAV_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(favs, indent=2), encoding="utf-8")
    tmp.replace(FAV_FILE)
    return favs



# ----------------------------------------------------------------------- T1

class T1In(BaseModel):
    trend: TrendIn | None = None       # None clears it


@router.post("/t1/{symbol}")
def save_t1(symbol: str, body: T1In) -> dict:
    """Your one trendline for this stock, separate from the rungs. Stored at
    today's value; each scan moves it along the line (stock_checker/trendlines.py)."""
    return _save_trend(symbol, body, "t1")


@router.post("/t0/{symbol}")
def save_t0(symbol: str, body: T1In) -> dict:
    """T0: your sell trendline, drawn through highs. Dashboard only for now:
    the scanner doesn't read it, and its price is worked out from the line
    when shown."""
    return _save_trend(symbol, body, "t0")


def _save_trend(symbol: str, body: T1In, key: str) -> dict:
    symbol = symbol.upper()
    if _job["running"]:
        raise HTTPException(409, "A scan is running; save again when it finishes")
    ratings = json.loads((STATE / "user_ratings.json").read_text(encoding="utf-8"))
    before = copy.deepcopy(ratings.get(symbol))
    entry = ratings.setdefault(symbol, {"buys": []})
    if body.trend is None:
        if key not in entry:
            return stock(symbol)
        entry[f"{key}_prev"] = entry.pop(key)
    else:
        tr = body.trend
        if tr.t1 == tr.t2:
            raise HTTPException(422, "A trendline needs two different days")
        from stock_checker.trendlines import value_at
        line = {"t1": tr.t1, "p1": tr.p1, "t2": tr.t2, "p2": tr.p2}
        line["price"] = round(value_at(line, time.time()), 2)
        line["set"] = date.today().isoformat()
        if key in entry:
            entry[f"{key}_prev"] = entry[key]
        entry[key] = line
    _push_undo(symbol, before)
    _write_ratings(ratings)
    _file_cache.pop("user_ratings.json", None)
    return stock(symbol)


# ---------------------------------------------------------------- Schwab login
#
# Schwab's refresh token lasts 7 days, then you log in again. Same flow as
# `python schwab_sync.py login`, split in two so it fits a web page:
#   1. /schwab/start gives the Schwab login link (you log in on Schwab's own
#      site; nothing here sees your password).
#   2. Schwab sends you to the callback address, which fails to load. Paste
#      that address into /schwab/finish and the new token is saved.
# The token file and app keys never leave this PC.

SCHWAB_DAYS = 7
_schwab_ctx: dict = {"ctx": None}


@router.get("/schwab")
def schwab_status() -> dict:
    """When the Schwab login runs out."""
    from schwab_sync import TOKEN_FILE
    if not TOKEN_FILE.exists():
        return {"logged_in": False, "expires": None, "hours_left": 0}
    created = json.loads(TOKEN_FILE.read_text(encoding="utf-8")).get("creation_timestamp") or 0
    expires = created + SCHWAB_DAYS * 86400
    left = (expires - time.time()) / 3600
    return {"logged_in": left > 0, "expires": datetime.fromtimestamp(expires).isoformat(timespec="minutes"),
            "hours_left": round(left, 1)}


@router.post("/schwab/start")
def schwab_start() -> dict:
    from schwab import auth
    from schwab_sync import _env
    ctx = auth.get_auth_context(_env("SCHWAB_APP_KEY"), _env("SCHWAB_CALLBACK_URL", "https://127.0.0.1"))
    _schwab_ctx["ctx"] = ctx
    return {"url": ctx.authorization_url}


class SchwabFinishIn(BaseModel):
    url: str = Field(min_length=10, max_length=4000)


@router.post("/schwab/finish")
def schwab_finish(body: SchwabFinishIn) -> dict:
    from schwab import auth
    from schwab_sync import TOKEN_FILE, _env
    from stock_checker import broker
    ctx = _schwab_ctx["ctx"]
    if ctx is None:
        raise HTTPException(409, "Click the Schwab login link first")
    url = body.url.strip()
    if not url.startswith(ctx.callback_url) or "code=" not in url:
        raise HTTPException(422, "That isn't the address Schwab sent you to. Copy the whole "
                                 "address bar from the page that failed to load.")
    write = getattr(auth, "__make_update_token_func")(str(TOKEN_FILE))
    try:
        auth.client_from_received_url(_env("SCHWAB_APP_KEY"), _env("SCHWAB_APP_SECRET"),
                                      ctx, url, write)
    except Exception as e:
        raise HTTPException(422, f"Schwab didn't accept it ({type(e).__name__}). Start over: the "
                                 "link only works once and expires in a few minutes.")
    _schwab_ctx["ctx"] = None
    with broker._lock:
        broker._client = None            # next quote uses the new token
    _quote_cache.update(at=0, data={})
    return schwab_status()

