"""Per-stock fundamentals, split into plain ingredients (no blended grade):

  Return on capital  after-tax operating profit / money invested in the
                     business (banks and insurers: return on equity). The
                     "do I value the business" door.
  P/E                market value / reported profit (the book's shorthand).
  Earning power ($)  what the business earns if it only paid for upkeep:
                     cash from operations - upkeep spending (capex up to
                     depreciation) - stock paid to staff + the investment part
                     of R&D (40%, after tax). Expansion spending and R&D are
                     growth choices, not costs of running what it has.
  Cash P/E           market value / earning power - reads like P/E. Much lower
                     than P/E = profits spent on growth (the Amazon pattern);
                     higher = profits flattered (usually stock pay).
  Growth             revenue: 3-yr trend, plus whether the latest quarter
                     (vs a year earlier) is faster or slower than that trend.

Yearly figures (about 4 years) and the last 5 quarters, for the card's trend
table. Cached in state/fundamentals.json; a stock is re-pulled only after it
reports earnings (events.json results), when older than STALE_DAYS, or when
missing - so a scan normally fetches almost nothing.

Usage: python -m stock_checker.fundamentals [TICKER ...]   (no args = refresh due)
"""
import json
import sys
import warnings
import zlib
from datetime import date, datetime, timedelta

from .constants import STATE_DIR

warnings.filterwarnings("ignore")

FUND_FILE = STATE_DIR / "fundamentals.json"
STALE_DAYS = 100           # a quarter plus slack; earnings normally refresh sooner
EQUITY_PREMIUM = 0.05      # hurdle = 10-yr Treasury + beta x this
RD_INVEST = 0.4            # share of R&D treated as investment (amortizing ~5 yrs)
RD_HIDDEN = {"AMZN": 0.14}  # R&D booked under another name, share of revenue
FIN_SECTORS = {"Financial Services"}


def load() -> dict:
    try:
        return json.loads(FUND_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save(d: dict):
    FUND_FILE.write_text(json.dumps(d, indent=1, sort_keys=True), encoding="utf-8")


def _row(df, *names):
    for n in names:
        if df is not None and not df.empty and n in df.index:
            return df.loc[n]
    return None


def _v(series, col):
    try:
        x = series[col]
        return None if x != x else float(x)
    except Exception:
        return None


def _ttm(series, cols):
    if series is None:
        return None
    vals = [_v(series, c) for c in cols[:4]]
    return sum(vals) if len(vals) == 4 and None not in vals else None


def _f(x, nd=4):
    return None if x is None else round(x, nd)


def treasury_10y() -> float:
    import yfinance as yf
    try:
        return float(yf.Ticker("^TNX").history(period="5d")["Close"].iloc[-1]) / 100
    except Exception:
        return 0.045


def _earning_power(ocf, capex, da, sbc, rd, tax):
    if ocf is None:
        return None
    capex = abs(capex or 0.0)
    upkeep = min(capex, da) if da else capex
    return ocf - upkeep - (sbc or 0.0) + RD_INVEST * (rd or 0.0) * (1 - tax)


def compute(ticker: str, rf: float) -> dict:
    import yfinance as yf
    t = yf.Ticker(ticker)
    info = t.info or {}
    if info.get("quoteType") == "ETF":
        return {"skip": "ETF"}
    fin = info.get("sector") in FIN_SECTORS
    beta = info.get("beta")
    beta = 1.0 if not isinstance(beta, (int, float)) else max(0.5, min(2.0, beta))
    hurdle = rf + beta * EQUITY_PREMIUM
    try:
        mcap = float(t.fast_info["market_cap"])
    except Exception:
        mcap = info.get("marketCap")

    a_is, a_cf, a_bs = t.income_stmt, t.cashflow, t.balance_sheet
    q_is, q_cf, q_bs = t.quarterly_income_stmt, t.quarterly_cashflow, t.quarterly_balance_sheet
    prices = t.history(period="6y")["Close"]
    # Foreign filers (BABA, TSM, ASML...) report statements in their home
    # currency while the price is in USD: convert statement money to USD.
    fx, foreign = 1.0, False
    fcur, pcur = info.get("financialCurrency"), info.get("currency") or "USD"
    if fcur and fcur != pcur:
        foreign = True
        try:
            fx = float(yf.Ticker(f"{fcur}{pcur}=X").fast_info["last_price"])
        except Exception:
            return {"skip": f"no FX rate {fcur}->{pcur}"}
    px_now = float(prices.iloc[-1]) if len(prices) else None

    def tax_of(df, col):
        x = _v(_row(df, "Tax Rate For Calcs"), col)
        return x if x is not None and 0 <= x <= 0.4 else 0.21

    def price_at(col):
        try:
            s = prices[prices.index.tz_localize(None) <= col]
            return float(s.iloc[-1]) if len(s) else None
        except Exception:
            return None

    def period(is_, cf, bs, col, ttm_cols=None):
        """One period's ingredients. ttm_cols: sum these quarterly columns."""
        raw = (lambda s: _ttm(s, ttm_cols)) if ttm_cols else (lambda s: _v(s, col))

        def get(s):
            x = raw(s)
            return x * fx if x is not None else None
        rev = get(_row(is_, "Total Revenue", "Operating Revenue"))
        ni = get(_row(is_, "Net Income Common Stockholders", "Net Income"))
        ebit = get(_row(is_, "EBIT", "Operating Income"))
        rd = get(_row(is_, "Research And Development"))
        if not rd and rev and ticker in RD_HIDDEN:
            rd = RD_HIDDEN[ticker] * rev
        ocf = get(_row(cf, "Operating Cash Flow"))
        capex = get(_row(cf, "Capital Expenditure"))
        da = get(_row(cf, "Depreciation And Amortization", "Depreciation Amortization Depletion"))
        sbc = get(_row(cf, "Stock Based Compensation"))
        tax = tax_of(is_, col)
        ic = _v(_row(bs, "Invested Capital"), col) if bs is not None and col in bs.columns else None
        eq = _v(_row(bs, "Stockholders Equity", "Common Stock Equity"), col) if bs is not None and col in bs.columns else None
        ic = ic * fx if ic is not None else None
        eq = eq * fx if eq is not None else None
        ep = None if fin else _earning_power(ocf, capex, da or 0.0, sbc, rd, tax)
        if fin:
            roc = ni / eq if ni is not None and eq else None          # return on equity
        else:
            roc = ebit * (1 - tax) / ic if ebit is not None and ic else None
        return {"revenue": rev, "net_income": ni, "earning_power": ep, "roc": _f(roc)}

    out = {"fetched": date.today().isoformat(), "sector": info.get("sector"), "fin": fin,
           "currency": fcur if foreign else None, "fx": _f(fx, 5) if foreign else None,
           "hurdle": _f(hurdle), "mcap": mcap, "years": [], "quarters": []}

    # --- yearly, oldest first -----------------------------------------
    for col in sorted(c for c in a_is.columns):
        p = period(a_is, a_cf, a_bs, col)
        if not p["revenue"]:
            continue                                   # empty year column
        sh = _v(_row(a_is, "Diluted Average Shares", "Basic Average Shares"), col)
        if not sh and col in a_bs.columns:
            sh = _v(_row(a_bs, "Ordinary Shares Number", "Share Issued"), col)
        px = price_at(col)
        if foreign:      # ADR share counts differ from the filing's: scale today's cap by price
            mc = mcap * px / px_now if mcap and px and px_now else None
        else:
            mc = px * sh if px and sh else None
        p["pe"] = _f(mc / p["net_income"], 1) if mc and p["net_income"] and p["net_income"] > 0 else None
        p["cash_pe"] = _f(mc / p["earning_power"], 1) if mc and p["earning_power"] and p["earning_power"] > 0 else None
        p["period"] = str(col.year)
        out["years"].append(p)
    for prev, cur in zip(out["years"], out["years"][1:]):
        cur["growth"] = _f(cur["revenue"] / prev["revenue"] - 1) if prev["revenue"] else None

    # --- quarterly, oldest first (raw quarter, growth vs a year earlier) --
    qcols = sorted(q_is.columns)
    qs = []
    for col in qcols:
        p = period(q_is, q_cf, q_bs, col)
        if not p["revenue"]:
            continue
        if p["roc"] is not None and not fin:
            p["roc"] = _f(p["roc"] * 4)                # quarter's return, annualized
        elif p["roc"] is not None:
            p["roc"] = _f(p["roc"] * 4)
        p["period"] = f"Q{(col.month - 1) // 3 + 1} {col.year}"
        p["_col"] = col
        qs.append(p)
    by_col = {q["_col"]: q for q in qs}
    for q in qs:
        ago = [c for c in by_col if abs((q["_col"] - c).days - 365) <= 20]
        q["growth"] = _f(q["revenue"] / by_col[ago[0]]["revenue"] - 1) if ago and by_col[ago[0]]["revenue"] else None
    for q in qs:
        del q["_col"]
    out["quarters"] = qs[-5:]

    # --- now: trailing 12 months --------------------------------------
    newest = sorted(q_is.columns, reverse=True)
    now = period(q_is, q_cf, q_bs, newest[0] if newest else None, ttm_cols=newest) if newest else {}
    if not now.get("revenue") and out["years"]:
        now = dict(out["years"][-1])
    yrs = out["years"]
    cagr = None
    if len(yrs) >= 3 and yrs[0]["revenue"] > 0 and yrs[-1]["revenue"] > 0:
        cagr = (yrs[-1]["revenue"] / yrs[0]["revenue"]) ** (1 / (len(yrs) - 1)) - 1
    last_q = out["quarters"][-1]["growth"] if out["quarters"] else None
    now.update({
        "period": "Last 12 mo",
        "pe": _f(mcap / now["net_income"], 1) if mcap and now.get("net_income") and now["net_income"] > 0 else None,
        "cash_pe": _f(mcap / now["earning_power"], 1) if mcap and now.get("earning_power") and now["earning_power"] > 0 else None,
        "growth": _f(cagr), "last_q_growth": _f(last_q),
        "accel": None if cagr is None or last_q is None else ("up" if last_q > cagr + 0.01 else "down" if last_q < cagr - 0.01 else "flat"),
    })
    out["now"] = now
    return out


def due(tickers, data: dict) -> list:
    """Tickers to (re)fetch: missing, stale, or reported earnings since."""
    reported = {}
    try:
        ev = json.loads((STATE_DIR / "events.json").read_text(encoding="utf-8"))
        for r in ev.get("results", []):
            reported[r["ticker"]] = max(reported.get(r["ticker"], ""), r.get("date", ""))
    except Exception:
        pass
    out = []
    for tk in tickers:
        d = data.get(tk)
        if d and d.get("skip"):
            continue  # an ETF stays an ETF - saved without a date, it was refetched every run
        # Each ticker goes stale 0-29 days early, by a fixed per-ticker offset,
        # so a batch fetched on one day doesn't all come due on one day again
        cutoff = (date.today() - timedelta(days=STALE_DAYS - zlib.crc32(tk.encode()) % 30)).isoformat()
        if not d or d.get("fetched", "") < cutoff or reported.get(tk, "") >= d.get("fetched", "9"):
            out.append(tk)
    return out


def refresh(tickers, force=False, log=print) -> dict:
    data = load()
    todo = list(tickers) if force else due(tickers, data)
    if not todo:
        return data
    rf = treasury_10y()
    for i, tk in enumerate(todo, 1):
        try:
            data[tk] = compute(tk, rf)
        except Exception as e:
            data[tk] = {"fetched": date.today().isoformat(), "error": str(e)[:120]}
        if i % 25 == 0:
            save(data)
            log(f"  fundamentals {i}/{len(todo)}")
    save(data)
    return data


def _money(x):
    if x is None:
        return "-"
    a = abs(x)
    return f"{x / 1e9:,.1f}B" if a >= 1e9 else f"{x / 1e6:,.0f}M"


if __name__ == "__main__":
    args = [a.upper() for a in sys.argv[1:]]
    if args:
        d = refresh(args, force=True)
        for tk in args:
            f = d.get(tk, {})
            if f.get("skip") or f.get("error"):
                print(tk, f.get("skip") or f.get("error"))
                continue
            print(f"\n{tk}  ({f.get('sector')}, hurdle {f['hurdle'] * 100:.0f}%)")
            print(f'{"":12}{"revenue":>10}{"earn pwr":>10}{"RoC":>7}{"P/E":>7}{"Cash P/E":>9}{"growth":>8}')
            for p in f["years"] + f["quarters"] + [f["now"]]:
                pct = lambda x: "-" if x is None else f"{x * 100:.0f}%"
                print(f'{p["period"]:12}{_money(p.get("revenue")):>10}{_money(p.get("earning_power")):>10}'
                      f'{pct(p.get("roc")):>7}{p.get("pe") or "-":>7}{p.get("cash_pe") or "-":>9}{pct(p.get("growth")):>8}')
    else:
        import json as _j
        from .constants import STATE_DIR as _S
        tick = list(_j.loads((_S / "user_ratings.json").read_text(encoding="utf-8")))
        refresh(tick)
