"""Ideas-vs-assets mix and a lens-blended value grade ("Val2").

A company sits somewhere between IDEAS-heavy (software, biotech: value in
code, patents, people - R&D) and ASSET-heavy (utilities, retailers, data-
center builders: value in buildings and machines - net PP&E, capex). Each is
valued with the measures that fit it, blended by that mix:

  quality (both):  return on invested capital minus cost of capital, with
                   R&D treated as an investment (capitalized) not an expense
  price, ideas:    reverse DCF - the 10-yr free-cash-flow growth today's
                   price assumes, vs the revenue growth it actually has;
                   Rule of 40 (growth % + FCF margin %)
  price, assets:   EBIT / enterprise value (earnings yield) vs the 10-yr
                   Treasury
  price, both:     free-cash-flow yield after stock comp vs the 10-yr Treasury

Trailing four quarters for flows, latest quarter for the balance sheet.
Banks and insurers are skipped (their assets are loans and bonds).
Usage: python -m stock_checker.intensity MSFT META NEE ...
"""
import sys
import warnings

warnings.filterwarnings("ignore")

EQUITY_PREMIUM = 0.05   # cost of capital = 10-yr Treasury + this
TERMINAL_G = 0.03       # growth after year 10 in the reverse DCF
SKIP_SECTORS = {"Financial Services"}


def _ttm(df, *names):
    """Sum of the last 4 quarters for the first row name that exists."""
    for n in names:
        if df is not None and n in df.index:
            v = df.loc[n].iloc[:4].dropna()
            if len(v) == 4:
                return float(v.sum())
    return None


def _last(df, *names):
    for n in names:
        if df is not None and n in df.index:
            v = df.loc[n].dropna()
            if len(v):
                return float(v.iloc[0])
    return None


def treasury_10y() -> float:
    import yfinance as yf
    try:
        return float(yf.Ticker("^TNX").history(period="5d")["Close"].iloc[-1]) / 100
    except Exception:
        return 0.045


def _clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def _scale(x, bad, good):
    """Map x onto 0-100 where `bad` -> 0 and `good` -> 100 (either order)."""
    if x is None:
        return None
    return round(_clamp((x - bad) / (good - bad)) * 100)


def implied_growth(fcf, value, r, years=10, tg=TERMINAL_G):
    """Annual FCF growth for `years` that makes the DCF equal `value`."""
    if not fcf or fcf <= 0 or value <= 0 or r <= tg:
        return None

    def pv(g):
        total, cf = 0.0, fcf
        for y in range(1, years + 1):
            cf *= 1 + g
            total += cf / (1 + r) ** y
        return total + cf * (1 + tg) / (r - tg) / (1 + r) ** years
    lo, hi = -0.5, 1.0
    if pv(hi) < value:
        return hi
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if pv(mid) < value else (lo, mid)
    return (lo + hi) / 2


# R&D some companies book under another name (Amazon: "technology and
# infrastructure"), as a share of revenue - estimate from their 10-K
RD_HIDDEN = {"AMZN": 0.14}
REAL_G = 0.02            # long-run real growth of a healthy business


def breakeven_inflation() -> float:
    """Market's 10-yr expected inflation (FRED T10YIE), else 2.3%."""
    import requests
    try:
        r = requests.get("https://fred.stlouisfed.org/graph/fredgraph.csv?id=T10YIE", timeout=10)
        vals = [ln.split(",")[1] for ln in r.text.strip().splitlines()[1:]]
        vals = [float(v) for v in vals if v not in ("", ".")]
        return vals[-1] / 100
    except Exception:
        return 0.023


def dcf_value(cf0, g0, years, tg, r):
    """Value of cash flow cf0 growing at g0, fading straight-line to tg over
    `years`, then tg forever, discounted at r."""
    if cf0 <= 0 or r <= tg:
        return None
    total, cf = 0.0, cf0
    for y in range(1, years + 1):
        g = g0 + (tg - g0) * (y - 1) / max(1, years - 1)
        cf *= 1 + g
        total += cf / (1 + r) ** y
    return total + cf * (1 + tg) / (r - tg) / (1 + r) ** years


GRADES = [(85, "A+"), (80, "A"), (75, "A-"), (70, "B+"), (65, "B"), (60, "B-"), (55, "C+"),
          (50, "C"), (45, "C-"), (40, "D+"), (35, "D"), (30, "D-")]


def grade(score):
    if score is None:
        return None
    return next((g for s, g in GRADES if score >= s), "F")


def analyze(ticker: str, rf: float, infl: float = 0.023) -> dict:
    import yfinance as yf
    t = yf.Ticker(ticker)
    info = t.info or {}
    out = {"ticker": ticker, "sector": info.get("sector")}
    if info.get("sector") in SKIP_SECTORS or info.get("quoteType") == "ETF":
        out["skip"] = "financial/ETF - use the old Val"
        return out
    q_is, q_cf, q_bs = t.quarterly_income_stmt, t.quarterly_cashflow, t.quarterly_balance_sheet

    rev = _ttm(q_is, "Total Revenue", "Operating Revenue")
    rd = _ttm(q_is, "Research And Development") or 0.0
    ebit = _ttm(q_is, "EBIT", "Operating Income")
    ocf = _ttm(q_cf, "Operating Cash Flow")
    capex = abs(_ttm(q_cf, "Capital Expenditure") or 0.0)
    sbc = _ttm(q_cf, "Stock Based Compensation") or 0.0
    assets = _last(q_bs, "Total Assets")
    ppe = _last(q_bs, "Net PPE") or 0.0
    inv = _last(q_bs, "Inventory") or 0.0   # homebuilders' land/homes, retailers' stock
    da = _ttm(q_cf, "Depreciation And Amortization", "Depreciation Amortization Depletion") or 0.0
    ic = _last(q_bs, "Invested Capital")
    debt = _last(q_bs, "Total Debt") or 0.0
    cash = _last(q_bs, "Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents") or 0.0
    tax = _last(q_is, "Tax Rate For Calcs")
    tax = tax if tax is not None and 0 <= tax <= 0.4 else 0.21
    try:
        mcap = float(t.fast_info["market_cap"])
    except Exception:
        mcap = info.get("marketCap")
    if not (rev and assets and mcap and ocf is not None and ebit is not None):
        out["skip"] = "missing financials"
        return out
    if not rd and ticker in RD_HIDDEN:
        rd = RD_HIDDEN[ticker] * rev

    # revenue growth: latest quarter vs the same quarter a year earlier
    growth = info.get("revenueGrowth")   # latest quarter vs a year earlier
    if "Total Revenue" in q_is.index:
        r = q_is.loc["Total Revenue"].dropna()
        if len(r) >= 5 and r.iloc[4]:
            growth = float(r.iloc[0] / r.iloc[4] - 1)

    # --- the mix: ideas vs assets -------------------------------------
    asset_lean = 0.5 * _clamp(((ppe + inv) / assets) / 0.6) + 0.5 * _clamp((capex / rev) / 0.25)
    idea_lean = _clamp((rd / rev) / 0.20) * 0.8 + _clamp((sbc / rev) / 0.15) * 0.2
    # a neutral floor so a company light on both lands near the middle
    ideas = (idea_lean + 0.15) / (idea_lean + asset_lean + 0.30)

    # --- quality: ROIC (R&D capitalized: ~3 yrs of R&D on the books,
    #     amortized over 5) minus cost of capital ---------------------------
    # riskier (higher-beta) businesses must clear a higher bar; a regulated
    # utility a lower one
    beta = info.get("beta")
    beta = 1.0 if not isinstance(beta, (int, float)) else max(0.5, min(2.0, beta))
    wacc = rf + beta * EQUITY_PREMIUM
    adj_ebit = ebit + rd - (3 * rd) / 5
    adj_ic = (ic or (assets - cash)) + 3 * rd
    roic = adj_ebit * (1 - tax) / adj_ic if adj_ic > 0 else None
    quality = _scale(None if roic is None else roic - wacc, -0.10, 0.20)

    # --- price --------------------------------------------------------
    ev = mcap + debt - cash
    fcf = ocf - capex - sbc               # plain FCF after paying staff in stock
    fcf_y = fcf / mcap
    # owner earnings: only upkeep spending (~depreciation) comes off, so a
    # company building data centers isn't punished for growth investment
    owner = ocf - min(capex, da or capex) - sbc
    own_y = owner / mcap
    p_fcf = _scale(own_y - rf, -0.05, 0.05)
    ey = ebit / ev if ev > 0 else None
    p_asset = _scale(None if ey is None else ey - rf, -0.04, 0.08)
    g_imp = implied_growth(owner, mcap, wacc)
    rule40 = None if growth is None else (growth + owner / rev) * 100
    p_ideas = None
    if g_imp is not None and growth is not None:
        # a price needing much more growth than the company shows scores low
        p_ideas = _scale(growth - g_imp, -0.25, 0.10)
    elif g_imp is None and owner <= 0:
        p_ideas = 0
    if rule40 is not None and p_ideas is not None:
        p_ideas = round(0.75 * p_ideas + 0.25 * _scale(rule40, 10, 60))

    # --- per-stock growth: pricing power, reinvestment, runway -----------
    a_is, a_bs = t.income_stmt, t.balance_sheet
    yrs = list(a_is.columns)[::-1]               # oldest -> newest (~2022-2025)
    rev_row = next((n for n in ("Total Revenue", "Operating Revenue") if n in a_is.index), None)
    gms, roics, revs = [], [], []
    for c in yrs:
        try:
            rv = float(a_is.at[rev_row, c]) if rev_row else float("nan")
            if rv != rv:
                continue                          # empty year column
            revs.append(rv)
            if "Gross Profit" in a_is.index and rv:
                gp = a_is.at["Gross Profit", c]
                if gp == gp:
                    gms.append(float(gp) / rv)
            e = a_is.at["EBIT", c] if "EBIT" in a_is.index else None
            icy = a_bs.at["Invested Capital", c] if c in a_bs.columns and "Invested Capital" in a_bs.index else None
            if e == e and icy == icy and e is not None and icy:
                roics.append(float(e) * (1 - tax) / float(icy))
        except (KeyError, ValueError, TypeError):
            continue
    # pricing power: gross margin held through the 2022 inflation spike
    # -> keeps all of inflation; squeezed -> keeps a quarter of it
    if len(gms) >= 3:
        pp = _clamp(0.75 + (gms[-1] - gms[0]) / 0.04 * 0.25, 0.25, 1.0)
    else:
        pp = 0.6                                  # no gross margin reported
    tg = min(REAL_G + pp * infl, wacc - 0.02)
    # runway: years of above-hurdle growth, from how steadily ROIC beat it
    worst = min(roics) - wacc if roics else (roic or 0) - wacc
    runway = 15 if worst >= 0.10 else 10 if worst >= 0 else 5
    # fundamental growth = reinvestment rate x return on capital
    nopat = adj_ebit * (1 - tax)
    net_reinvest = max(0.0, capex - da) + 0.4 * rd   # new assets + R&D not yet amortized
    rr = _clamp(net_reinvest / nopat) if nopat > 0 else 0.0
    fund_g = _clamp(rr * (roic or 0), 0.0, 0.30)
    lt = None
    try:
        ge = t.growth_estimates
        v = ge.at["LTG", "stockTrend"] if ge is not None and "LTG" in ge.index else None
        lt = float(v) if v == v and v is not None else None
    except Exception:
        pass
    # recent growth: 3-yr revenue trend blended with the latest quarter, so
    # one oil-price or chip-cycle quarter doesn't set a 10-year path
    cagr = None
    if len(revs) >= 3 and revs[0] > 0 and revs[-1] > 0:
        cagr = (revs[-1] / revs[0]) ** (1 / (len(revs) - 1)) - 1
    recent = [x for x in (cagr, cagr, growth) if x is not None]
    recent_g = sum(recent) / len(recent) if recent else fund_g
    g_parts = [fund_g, _clamp(recent_g, -0.10, 0.40)]
    if lt is not None:
        g_parts.append(_clamp(lt, -0.05, 0.40))
    g0 = sum(g_parts) / len(g_parts)
    value = dcf_value(owner, g0, runway, tg, wacc)
    ratio = value / mcap if value else None        # >1 = price below estimated value
    p_dcf = 0 if ratio is None else _scale(ratio, 0.4, 1.4)

    parts = [(p_fcf, 0.4)]
    if p_ideas is not None:
        parts.append((p_ideas, 0.6 * ideas))
    if p_asset is not None:
        parts.append((p_asset, 0.6 * (1 - ideas)))
    w = sum(wt for v, wt in parts if v is not None)
    price_old = round(sum(v * wt for v, wt in parts if v is not None) / w) if w else None
    price = None if price_old is None else round(0.6 * p_dcf + 0.4 * price_old)
    score = None if price is None or quality is None else round(0.4 * quality + 0.6 * price)

    out.update({
        "ideas": round(ideas * 100), "ppe_assets": ppe / assets, "capex_rev": capex / rev,
        "rd_rev": rd / rev, "sbc_rev": sbc / rev, "growth": growth, "roic": roic,
        "wacc": wacc, "beta": beta, "fcf_yield": fcf_y, "owner_yield": own_y, "earn_yield": ey, "implied_g": g_imp,
        "rule40": rule40, "quality": quality, "price": price, "score": score, "val2": grade(score),
        "q_grade": grade(quality), "p_grade": grade(price), "pp": pp, "tg": tg, "runway": runway,
        "fund_g": fund_g, "lt_g": lt, "g0": g0, "ratio": ratio, "cagr": cagr,
    })
    return out


def _pct(x, d=0):
    return "  -  " if x is None else f"{x * 100:.{d}f}%"


if __name__ == "__main__":
    import json
    from .constants import STATE_DIR
    old_val = {}
    try:
        old_val = {k: v.get("val") for k, v in json.load(open(STATE_DIR / "quality.json")).items()}
    except Exception:
        pass
    rf, infl = treasury_10y(), breakeven_inflation()
    print(f"10-yr Treasury {rf * 100:.2f}%  expected inflation {infl * 100:.2f}%  real growth {REAL_G * 100:.0f}%\n")
    print(f'{"tkr":6}{"idea/asset":>11}{"price pwr":>10}{"LT g":>6}{"run":>5}{"fund g":>8}{"3yr g":>7}'
          f'{"analyst":>8}{"g used":>8}{"val/px":>8}{"Qual":>6}{"Price":>6}{"Val2":>6}{"old":>5}')
    for tk in [a.upper() for a in sys.argv[1:]]:
        try:
            a = analyze(tk, rf, infl)
        except Exception as e:
            print(f"{tk:6} error {e}")
            continue
        if a.get("skip"):
            print(f'{tk:6} skipped: {a["skip"]}')
            continue
        print(f'{tk:6}{a["ideas"]:>5}/{100 - a["ideas"]:<5}{_pct(a["pp"]):>10}{_pct(a["tg"], 1):>6}{a["runway"]:>5}'
              f'{_pct(a["fund_g"]):>8}{_pct(a["cagr"]):>7}{_pct(a["lt_g"]):>8}{_pct(a["g0"]):>8}'
              f'{"-" if a["ratio"] is None else f"{a[chr(114)+chr(97)+chr(116)+chr(105)+chr(111)]:.2f}":>8}'
              f'{a["q_grade"] or "-":>6}{a["p_grade"] or "-":>6}{a["val2"] or "-":>6}{old_val.get(tk) or "-":>5}')
