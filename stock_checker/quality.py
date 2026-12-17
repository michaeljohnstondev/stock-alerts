"""Quality bench: names with a D or F in value or management sit out the
price scan, without losing their ladders, and get audited on a schedule so a
better quarter or a new CEO can bring them back.

    Value (Val grade, from fundamentals):  re-checked every VAL_DAYS (a quarter -
        fundamentals only move when a company reports). Automatic: a benched
        name that is due is fetched again during the scan and re-scored.
    Management (notes "mgmt"):            re-graded every MGMT_DAYS (six months -
        leadership changes slowly). Needs research, so the report lists who is
        due and RADAR runs the audit.

Never benched, whatever the grades: positions you hold (sells still matter),
hand-set ladders, and any unfilled 5-star - you chose those yourself. They
still show their grades so a D is visible.

state/quality.json: {"TICKER": {"val": "D", "val_score": 33, "val_audited":
"YYYY-MM-DD", "mgmt": "C+", "benched": true, "why": "Val D(33)"}}
"""

import json
from datetime import date, timedelta

from .constants import STATE_DIR

QUALITY_FILE = STATE_DIR / "quality.json"
VAL_DAYS = 90
MGMT_DAYS = 180


def load() -> dict:
    try:
        return json.loads(QUALITY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save(q: dict):
    QUALITY_FILE.write_text(json.dumps(q, indent=2, sort_keys=True), encoding="utf-8")


def bad(grade) -> bool:
    """D or F, any +/-. N/A and blanks are not bad - no data is not a verdict."""
    return bool(grade) and grade[0].upper() in "DF"


def exempt(entry: dict, is_held: bool) -> bool:
    return is_held or entry.get("source") == "hand" or any(
        b.get("rating") == 5 and not b.get("filled") for b in entry.get("buys", []))


def _older(day: str | None, days: int) -> bool:
    try:
        return date.fromisoformat(day) < date.today() - timedelta(days=days)
    except Exception:
        return True


def to_scan(ratings: dict, held: set) -> tuple:
    """(tickers to fetch this run, benched tickers sitting out). A benched
    name whose value audit is due is fetched anyway - that fetch is the audit."""
    q = load()
    scan, out = [], []
    for t, e in ratings.items():
        v = q.get(t) or {}
        if v.get("benched") and not exempt(e, t in held) and not _older(v.get("val_audited"), VAL_DAYS):
            out.append(t)
        else:
            scan.append(t)
    return scan, out


def update(ticker_data: dict, ratings: dict, notes: dict, held: set) -> dict:
    """Record this scan's Val grades and re-decide the bench. Returns counts
    for the header: benched, newly benched, back in, mgmt audits due."""
    q = load()
    today = date.today().isoformat()
    was = {t for t, v in q.items() if v.get("benched")}
    for t, td in ticker_data.items():
        val = (td or {}).get("value") or {}
        if val.get("grade"):
            v = q.setdefault(t, {})
            v["val"], v["val_score"], v["val_audited"] = val["grade"], val.get("score"), today
    for t, e in ratings.items():
        v = q.setdefault(t, {})
        v["mgmt"] = (notes.get(t) or {}).get("mgmt") or None
        why = []
        if bad(v.get("val")):
            why.append(f'Val {v["val"]}({v.get("val_score")})')
        if bad(v.get("mgmt")):
            why.append(f'Mgmt {v["mgmt"]}')
        v["benched"] = bool(why) and not exempt(e, t in held)
        v["why"] = ", ".join(why) or None
    for t in [t for t in q if t not in ratings]:
        del q[t]  # dropped from the watchlist
    save(q)
    now = {t for t, v in q.items() if v.get("benched")}
    return {"benched": len(now), "new": sorted(now - was), "back": sorted(was - now),
            "mgmt_due": mgmt_due(ratings, notes)}


def mgmt_due(tickers, notes: dict) -> list:
    """Graded names whose management grade is older than MGMT_DAYS. Names
    never graded are filled by RADAR when they show up, not audited here."""
    out = []
    for t in tickers:
        n = notes.get(t) or {}
        if n.get("mgmt") and _older(n.get("mgmt_audited") or n.get("updated"), MGMT_DAYS):
            out.append(t)
    return sorted(out)
