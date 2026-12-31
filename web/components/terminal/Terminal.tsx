"use client";

/**
 * Mockup 1, version 1: watchlist | candle chart | grades + ladder.
 *
 * Prices load once, then only when you ask (Refresh button or F5), so an
 * open tab costs no Schwab requests. The scan results
 * (ladders, grades) refresh after either Run button finishes. The ladder is
 * editable: type a price in the right panel or drag a line on the chart.
 * Edits stay a draft (amber lines) until Save.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import CandleChart, { type Average, type ChartLine, type Pick } from "./CandleChart";
import {
  closeness,
  dash,
  money,
  pct,
  type Bar,
  type RunStatus,
  type SchwabStatus,
  type StockDetail,
  type WatchRow,
  type Grade,
  GRADE_CHOICES,
  toWeekly,
  trendAt,
  type Trend,
} from "@/lib/dash";

type Filter = "near" | "fav" | "held" | "all" | "chart";
/** Always first in every list. */
const PINNED = "SPY";
/** Rung number (1-4, 5 = the 5-star) -> price, or null when cleared. */
type Ladder = Record<number, number | null>;

const ladderOf = (d: StockDetail | null): Ladder => {
  // 6 = the sell line (held stocks only).
  const l: Ladder = { 1: null, 2: null, 3: null, 4: null, 5: d?.five_star ?? null, 6: d?.sell_line ?? null };
  d?.buys.forEach((b) => (l[b.rating] = b.price));
  return l;
};
/** The two points of a T1 line, without its stored price/date. */
const lineOf = (t: Trend | null | undefined): Trend | null =>
  t ? { t1: t.t1, p1: t.p1, t2: t.t2, p2: t.p2, ...(t.broken ? { broken: t.broken } : {}) } : null;
const T1_COLOR = "#8957e5";
// Sell line is forest green (cash). Trendlines are purples: T1 violet, T0 orchid.
const SELL_COLOR = "#2f9e44";
const T0_COLOR = "#c65bdb";
// Buy rungs: cyan, kept clear of the lime price-now line.
const RUNG_COLOR = "#00e5ff";

// Price-now color by where the price sits on the buy ladder: red above R1,
// then red -> orange (R1 to R2) -> yellow (R2 to R3) -> lime (R3 to R4),
// bright green under R4. Between two rungs it blends by how far along it is.
const HEAT = ["#ff3030", "#ff9a1f", "#ffe31a", "#a3e635", "#22ff66"];
function mix(a: string, b: string, t: number) {
  const p = (h: string, i: number) => parseInt(h.slice(1 + i * 2, 3 + i * 2), 16);
  return "#" + [0, 1, 2].map((i) =>
    Math.round(p(a, i) + (p(b, i) - p(a, i)) * t).toString(16).padStart(2, "0")).join("");
}
function buyHeat(price: number | null, ladder: Ladder): string {
  const rungs = [1, 2, 3, 4].filter((k) => ladder[k] != null).map((k) => ({ k, p: ladder[k]! }));
  if (price == null || !rungs.length) return HEAT[3];
  const top = rungs[0], bottom = rungs[rungs.length - 1];
  if (price >= top.p) return top.k === 1 ? HEAT[0] : HEAT[top.k - 1];
  if (price <= bottom.p) return bottom.k === 4 ? HEAT[4] : HEAT[bottom.k];
  for (let i = 0; i + 1 < rungs.length; i++) {
    const a = rungs[i], b = rungs[i + 1];
    if (price <= a.p && price >= b.p) {
      const t = (a.p - price) / (a.p - b.p);   // 0 at the upper rung, 1 at the lower
      return mix(HEAT[a.k - 1], HEAT[b.k - 1], t);
    }
  }
  return HEAT[3];
}
const perDay = (t: Trend) => ((t.p2 - t.p1) / (t.t2 - t.t1)) * 86400;

// Near list order: deepest level first (5-star, then R4 down to R1), then sells.
const LEVEL_RANK: Record<string, number> = { "5★": 0, T1: 1, R4: 2, R3: 3, R2: 4, R1: 5, Sell: 6 };

const sameLadder = (a: Ladder, b: Ladder) => [1, 2, 3, 4, 5, 6].every((k) => a[k] === b[k]);
// Your cost basis line (was gray).
const COST_COLOR = "#d2a8ff";   // lavender

// Moving averages (simple, of the close). 200-day is the one most traders
// watch, so it starts on; the week and month ones start off.
const AVERAGES = [
  { key: "ma200" as const, days: 200, color: "#d29922" },
  { key: "maMonth" as const, days: 21, color: "#db61a2" },
  { key: "maWeek" as const, days: 5, color: "#7ee787" },
];
type ToggleKey = "r1" | "r2" | "r3" | "r4" | "t1" | "t0" | "five" | "price" | "cost" | "sell" | "ma200" | "maMonth" | "maWeek";
const TOGGLES: { key: ToggleKey; label: string; color: string; tip: string }[] = [
  ...([1, 2, 3, 4] as const).map((k) => ({ key: `r${k}` as ToggleKey, label: `R${k}`, color: "#00e5ff", tip: `Buy rung ${k}` })),
  { key: "t1", label: "T1", color: "#8957e5", tip: "Your buy trendline" },
  { key: "t0", label: "T0", color: T0_COLOR, tip: "Your sell trendline" },
  { key: "five", label: "5-star", color: "#2f81f7", tip: "5-star watch price" },
  { key: "price", label: "Price", color: "#ff9a1f", tip: "Today's price line" },
  { key: "cost", label: "Cost", color: COST_COLOR, tip: "Your cost basis (held stocks)" },
  { key: "sell", label: "Sell", color: SELL_COLOR, tip: "Your sell line (held stocks)" },
  { key: "ma200", label: "200d", color: "#d29922", tip: "200-day simple moving average (40 weeks on W)" },
  { key: "maMonth", label: "Month", color: "#db61a2", tip: "21-day (one month) simple moving average" },
  { key: "maWeek", label: "Week", color: "#7ee787", tip: "5-day (one week) simple moving average; daily candles only" },
];
const DEFAULT_SHOW: Record<ToggleKey, boolean> = {
  r1: true, r2: false, r3: false, r4: true, t1: true, t0: true, five: true, price: true, cost: false, sell: true,
  ma200: true, maMonth: false, maWeek: false,
};

type GradeKey = "mgmt" | "ai" | "product";
const GRADE_KEYS: GradeKey[] = ["mgmt", "ai", "product"];
const GRADE_NAMES: Record<GradeKey, string> = { mgmt: "Mgmt", ai: "AI", product: "Product" };
const GRADE_LEVELS = [
  { label: "all", hide: "" },
  { label: "C+", hide: "DF" },
  { label: "B+", hide: "CDF" },
  { label: "A", hide: "BCDF" },
];
/** Passes the minimum? No grade yet counts as passing. */
const gradeOk = (g: string | null | undefined, lv: number) =>
  !g || !GRADE_LEVELS[lv].hide.includes(g.charAt(0).toUpperCase());

/** The default sell line: cost +2%, the scanner's quick-win rule. */
const defaultSell = (d: StockDetail | null) =>
  d?.position ? Math.round(d.position.cost * 1.02 * 100) / 100 : null;
/** R1 > R2 > R3 > R4 for the rungs that are set; "" when fine. */
const ladderError = (l: Ladder) => {
  const set = [1, 2, 3, 4].filter((k) => l[k] != null);
  for (let i = 1; i < set.length; i++)
    if (l[set[i]]! >= l[set[i - 1]]!)
      return `R${set[i]} is at or above R${set[i - 1]}: hit Fill the rest to rebuild the other rungs around the one you moved, or move it back, before saving.`;
  return "";
};

const gradeTone = (g: string | null) =>
  !g ? "text-[#6e7681]" : g.startsWith("A") ? "text-[#5dcaa5]" : g.startsWith("B") ? "text-[#c9d1d9]"
    : g.startsWith("C") ? "text-[#e3b341]" : "text-[#f6465d]";

export default function Terminal({ initial }: { initial: string }) {
  const [symbol, setSymbol] = useState(initial.toUpperCase());
  const [rows, setRows] = useState<WatchRow[]>([]);
  const [filter, setFilter] = useState<Filter>("near");
  const [favs, setFavs] = useState<string[]>([]);
  useEffect(() => {
    dash.favorites().then(setFavs).catch(() => {});
  }, []);
  const isFav = favs.includes(symbol);
  async function toggleFav() {
    try {
      setFavs(await dash.setFavorite(symbol, !isFav));
    } catch (e) {
      setError(String(e));
    }
  }
  // Quality filter: hide what the scanner benches (weak business and product,
  // or D/F management). On by default; remembered.
  const [quality, setQuality] = useState(true);
  useEffect(() => {
    if (localStorage.getItem("terminal.quality") === "off") setQuality(false);
  }, []);
  const toggleQuality = () =>
    setQuality((q) => {
      localStorage.setItem("terminal.quality", q ? "off" : "on");
      return !q;
    });
  // Grade filters, like the report page: per grade, all / C or better /
  // B or better / A only. Default C or better. A stock with no grade yet
  // stays in; your holdings and SPY always show. Remembered.
  const [mins, setMins] = useState<Record<GradeKey, number>>({ mgmt: 1, ai: 1, product: 1 });
  useEffect(() => {
    try {
      const m = JSON.parse(localStorage.getItem("terminal.gradeMins") ?? "null");
      if (m) setMins((d) => ({ ...d, ...m }));
    } catch {}
  }, []);
  const cycleMin = (k: GradeKey) =>
    setMins((m) => {
      const next = { ...m, [k]: (m[k] + 1) % GRADE_LEVELS.length };
      localStorage.setItem("terminal.gradeMins", JSON.stringify(next));
      return next;
    });
  const [search, setSearch] = useState("");
  const [detail, setDetail] = useState<StockDetail | null>(null);
  const [bars, setBars] = useState<Bar[]>([]);
  const [error, setError] = useState<string | null>(null);
  // Chart toggles (bottom right): which lines and averages to draw. Remembered.
  const [show, setShow] = useState<Record<ToggleKey, boolean>>(DEFAULT_SHOW);
  // Loaded per stock, so a temporary change (Fill showing every rung) ends
  // when you move to the next one.
  useEffect(() => {
    let saved: Partial<Record<ToggleKey, boolean>> = {};
    try { saved = JSON.parse(localStorage.getItem("terminal.show.v2") ?? "null") ?? {}; } catch {}
    setShow({ ...DEFAULT_SHOW, ...saved });
  }, [symbol]);
  const setAll = (next: Record<ToggleKey, boolean>) => {
    setShow(next);
    localStorage.setItem("terminal.show.v2", JSON.stringify(next));
  };
  const toggle = (k: ToggleKey) => setAll({ ...show, [k]: !show[k] });
  // Clicking a ladder row shows its line if it was hidden (this stock only,
  // like Fill; the toggles still decide the default for the next stock).
  const reveal = (k: ToggleKey) => setShow((s) => (s[k] ? s : { ...s, [k]: true }));
  const hideAll = () => setAll(Object.fromEntries(TOGGLES.map((t) => [t.key, false])) as Record<ToggleKey, boolean>);
  // Schwab login: the token lasts 7 days. The header warns as it runs out
  // and walks you through logging in again (on Schwab's own site).
  const [schwab, setSchwab] = useState<SchwabStatus | null>(null);
  const [schwabOpen, setSchwabOpen] = useState(false);
  const [schwabUrl, setSchwabUrl] = useState("");
  const [schwabBusy, setSchwabBusy] = useState(false);
  useEffect(() => {
    const load = () => dash.schwab().then(setSchwab).catch(() => {});
    load();
    const t = setInterval(load, 10 * 60 * 1000);
    return () => clearInterval(t);
  }, []);
  async function schwabLogin() {
    try {
      const { url } = await dash.schwabStart();
      window.open(url, "_blank", "noopener");
    } catch (e) {
      setError(String(e));
    }
  }
  async function schwabFinish() {
    setSchwabBusy(true);
    try {
      setSchwab(await dash.schwabFinish(schwabUrl.trim()));
      setSchwabOpen(false);
      setSchwabUrl("");
      setError(null);
      refresh();
    } catch (e) {
      setError(String(e).replace(/^Error: \d+: /, "").replace(/^\{"detail":"(.*)"\}$/, "$1"));
    } finally {
      setSchwabBusy(false);
    }
  }
  const [run, setRun] = useState<RunStatus | null>(null);
  const [overview, setOverview] = useState<{ markdown: string; updated: string | null } | null>(null);
  const [showOverview, setShowOverview] = useState(false);
  // The scan's output box: closed with its x, back when the next scan starts.
  const [hideLog, setHideLog] = useState(false);
  const running = !!run?.running;
  useEffect(() => { if (running) setHideLog(false); }, [running]);
  const [draft, setDraft] = useState<Ladder | null>(null);
  /** T1 in the draft: undefined = unchanged, null = cleared. */
  const [t1Draft, setT1Draft] = useState<Trend | null | undefined>(undefined);
  /** T0 (sell trendline) in the draft, same rules. */
  const [t0Draft, setT0Draft] = useState<Trend | null | undefined>(undefined);
  /** Drawing T1 (through lows) or T0 (through highs): waiting for the first or second click. */
  const [drawing, setDrawing] = useState<{ which: "t1" | "t0"; first: Pick | null } | null>(null);
  /** Rungs kept as-is by Fill; null = use the default (changed or set today). */
  const [pins, setPins] = useState<Set<number> | null>(null);
  // The buy rung (1-4) you moved last on this stock, kept across reloads:
  // Fill anchors on it by default.
  const [lastRung, setLastRung] = useState<number | null>(null);
  /** Why Fill picked each rung, shown under it until saved. */
  const [reasons, setReasons] = useState<Record<number, string>>({});
  const [filling, setFilling] = useState(false);
  const [saving, setSaving] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);

  const loadWatchlist = useCallback(
    () => dash.watchlist().then(setRows).catch((e) => setError(String(e))),
    [],
  );

  // Chart range and candle size: every stock opens on daily candles, 3 months.
  const [range, setRange] = useState("3M");
  const [interval, setIntervalKind] = useState<"D" | "W">("D");
  useEffect(() => {
    setRange("3M");
    setIntervalKind("D");
  }, [symbol]);
  const pickRange = (r: string) => setRange(r);
  // Weekly candles go with the 5-year view; daily back to 3 months.
  const pickInterval = (i: "D" | "W") => {
    setIntervalKind(i);
    setRange(i === "W" ? "5Y" : "3M");
  };
  const shownBars = useMemo(() => (interval === "W" ? toWeekly(bars) : bars), [bars, interval]);
  const weekly = interval === "W";

  const [refreshedAt, setRefreshedAt] = useState<Date | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  // Prices once on load; after that only on Refresh, so an idle tab is free.
  useEffect(() => {
    loadWatchlist().then(() => setRefreshedAt(new Date()));
  }, [loadWatchlist]);

  /** New prices and today's candle, keeping the list tab and any draft. */
  async function refresh() {
    setRefreshing(true);
    try {
      const [, b] = await Promise.all([loadWatchlist(), dash.candles(symbol)]);
      setBars(b);
      setRefreshedAt(new Date());
      setError(null);
    } catch (e) {
      setError(String(e));
    } finally {
      setRefreshing(false);
    }
  }

  useEffect(() => {
    dash.overview().then(setOverview).catch(() => {});
    dash.status().then(setRun).catch(() => {});
  }, []);

  // Selected stock: detail + candles. The URL follows along without a
  // page navigation, so the watchlist isn't refetched on every click.
  useEffect(() => {
    let live = true;
    setError(null);
    Promise.all([dash.stock(symbol), dash.candles(symbol)])
      .then(([d, b]) => {
        if (!live) return;
        setDetail(d);
        setBars(b);
        setDraft(null); setT1Draft(undefined); setT0Draft(undefined); setDrawing(null);
        setPins(null);
        let lr: number | null = null;
        try { lr = Number(localStorage.getItem(`terminal.lastRung.${symbol}`)) || null; } catch {}
        setLastRung(lr);
        setReasons({});
      })
      .catch((e) => live && setError(String(e)));
    window.history.replaceState(null, "", `/terminal/${symbol}`);
    return () => {
      live = false;
    };
  }, [symbol]);

  // Poll the run status while a job is going; refresh everything when it ends.
  useEffect(() => {
    if (!run?.running) return;
    const t = setInterval(async () => {
      const s = await dash.status();
      setRun(s);
      if (!s.running) {
        loadWatchlist();
        dash.overview().then(setOverview);
        if (s.kind === "claude" && !s.exit_code) setShowOverview(true);
        dash.stock(symbol).then(setDetail);
      }
    }, 2000);
    return () => clearInterval(t);
  }, [run?.running, loadWatchlist, symbol]);

  const shown = useMemo(() => {
    const q = search.trim().toUpperCase();
    let r = rows;
    if (quality && !q) r = r.filter((x) => !x.benched);
    if (!q) r = r.filter((x) => x.held || x.symbol === PINNED || GRADE_KEYS.every((k) => gradeOk(x[k], mins[k])));
    if (q) r = r.filter((x) => x.symbol.startsWith(q));
    else if (filter === "held") r = r.filter((x) => x.held);
    else if (filter === "fav") r = r.filter((x) => favs.includes(x.symbol));
    else if (filter === "chart") r = r.filter((x) => x.needs_chart?.length);
    // Near: 2.5% of a 5★ or sell line (the ones that matter most), 1% of any rung.
    else if (filter === "near")
      r = r.filter((x) =>
        Math.abs(x.five_star_pct ?? 99) <= 2.5 || Math.abs(x.sell_pct ?? 99) <= 2.5 || closeness(x) <= 1);
    const rank = (x: WatchRow) => LEVEL_RANK[x.near_label ?? ""] ?? 9;
    const sorted = [...r].filter((x) => x.symbol !== PINNED).sort((a, b) =>
      (filter === "all" || filter === "fav" || filter === "chart") && !q ? a.symbol.localeCompare(b.symbol)
        : rank(a) - rank(b) || closeness(a) - closeness(b),
    );
    // SPY heads every list (unless a search is for something else).
    const spy = rows.find((x) => x.symbol === PINNED);
    // Not on Needs chart: SPY is only there if its own ladder needs redoing.
    if (filter === "chart" && !q) return r.filter((x) => x.symbol === PINNED).concat(sorted).sort((a, b) => a.symbol.localeCompare(b.symbol));
    return spy && (!q || PINNED.startsWith(q)) ? [spy, ...sorted] : sorted;
  }, [rows, filter, search, quality, favs, mins]);
  const benchedCount = rows.filter((x) => x.benched).length;

  // Up/down arrows step through the list, like the grading-desk mockup.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).tagName === "INPUT") return;
      if (e.key === "Escape") setDrawing(null);
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      e.preventDefault();
      const i = shown.findIndex((r) => r.symbol === symbol);
      const next = shown[Math.min(shown.length - 1, Math.max(0, i + (e.key === "ArrowDown" ? 1 : -1)))];
      if (next) setSymbol(next.symbol);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [shown, symbol]);

  const row = rows.find((r) => r.symbol === symbol);
  const price = row?.price ?? detail?.price ?? null;
  const change = row?.change_pct ?? detail?.change_pct ?? null;

  const saved = useMemo(() => ladderOf(detail), [detail]);
  const ladder = draft ?? saved;
  const savedT1 = useMemo(() => lineOf(detail?.t1), [detail]);
  const t1 = t1Draft === undefined ? savedT1 : t1Draft;
  const t1Changed = JSON.stringify(t1) !== JSON.stringify(savedT1);
  // A broken T1 sits frozen at its stored price; a live one at today's value.
  const t1Price = t1 ? (t1.broken ? detail?.t1?.price ?? null : Math.round(trendAt(t1, Date.now() / 1000) * 100) / 100) : null;
  const savedT0 = useMemo(() => lineOf(detail?.t0), [detail]);
  const t0 = t0Draft === undefined ? savedT0 : t0Draft;
  const t0Changed = JSON.stringify(t0) !== JSON.stringify(savedT0);
  const t0Price = t0 ? Math.round(trendAt(t0, Date.now() / 1000) * 100) / 100 : null;
  const dirty = (draft != null && !sameLadder(draft, saved)) || t1Changed || t0Changed;
  const problem = dirty ? ladderError(ladder) : "";
  const editLocked = !!run?.running;

  // Default pin: the one rung you moved last, so Fill builds the rest of
  // the ladder around it. Without one, rungs you set today by hand.
  // Toggle any rung's pin to override.
  const today = new Date().toISOString().slice(0, 10);
  const defaultPins = useMemo(() => {
    const s = new Set<number>();
    if (lastRung && ladder[lastRung] != null) return s.add(lastRung);
    [1, 2, 3, 4].forEach((k) => {
      const stamp = detail?.buys.find((b) => b.rating === k)?.set;
      if (ladder[k] != null && (ladder[k] !== saved[k] || stamp === today)) s.add(k);
    });
    return s;
  }, [detail, ladder, saved, today, lastRung]);
  const pinned = pins ?? defaultPins;
  const togglePin = (k: number) =>
    setPins((p) => {
      const s = new Set(p ?? defaultPins);
      if (s.has(k)) s.delete(k);
      else s.add(k);
      return s;
    });

  async function fill() {
    const keep: Record<number, number> = {};
    pinned.forEach((k) => ladder[k] != null && (keep[k] = ladder[k]!));
    // Pins out of order (you moved a rung past its neighbor): keep only the
    // one you moved last and rebuild the rest around it.
    const ks = Object.keys(keep).map(Number).sort();
    if (ks.some((k, i) => i > 0 && keep[k] >= keep[ks[i - 1]]) && lastRung && keep[lastRung] != null)
      Object.keys(keep).forEach((k) => Number(k) !== lastRung && delete keep[Number(k)]);
    setFilling(true);
    try {
      const r = await dash.fill(symbol, keep);
      const next: Ladder = { ...ladder };
      const why: Record<number, string> = {};
      Object.entries(r.rungs).forEach(([k, v]) => {
        next[Number(k)] = v.price;
        if (!v.pinned) why[Number(k)] = v.why;
      });
      setDraft(next);
      setReasons(why);
      // Show every rung so you can see where Fill put them (this stock only;
      // your saved toggles come back on the next one).
      setShow((s) => ({ ...s, r1: true, r2: true, r3: true, r4: true }));
    } catch (e) {
      setError(String(e));
    } finally {
      setFilling(false);
    }
  }

  const setRung = useCallback((k: number, p: number | null) => {
    setDraft((d) => ({ ...(d ?? ladderOf(detail)), [k]: p == null ? null : Math.round(p * 100) / 100 }));
    if (k >= 1 && k <= 4 && p != null) {
      setLastRung(k);
      try { localStorage.setItem(`terminal.lastRung.${symbol}`, String(k)); } catch {}
    }
  }, [detail, symbol]);

  /** Chart click while drawing: first point, then second makes the line. */
  const onPick = useCallback((p: Pick) => {
    setDrawing((d) => {
      if (!d) return d;
      if (!d.first) return { ...d, first: p };
      if (p.time === d.first.time) return d;            // need two different days
      const [a, b] = p.time > d.first.time ? [d.first, p] : [p, d.first];
      (d.which === "t0" ? setT0Draft : setT1Draft)({ t1: a.time, p1: a.price, t2: b.time, p2: b.price });
      return null;
    });
  }, []);

  const lines = useMemo<ChartLine[]>(() => {
    if (!detail) return [];
    // A rung changed in the draft shows amber until it is saved.
    const tone = (k: number, base: string) => (ladder[k] !== saved[k] ? "#e3b341" : base);
    const l: ChartLine[] = [1, 2, 3, 4]
      .filter((k) => ladder[k] != null && show[`r${k}` as ToggleKey])
      .map((k) => ({ id: String(k), price: ladder[k]!, title: `R${k}`, color: tone(k, RUNG_COLOR) }));
    if (ladder[5] != null && show.five)
      l.push({ id: "5", price: ladder[5]!, title: "5-star", color: tone(5, "#2f81f7"), tagAt: 0.25 });
    // T1: sloped while live, flat at its frozen price once broken.
    if (t1 && t1Price != null && show.t1)
      l.push({
        id: t1.broken ? undefined : "t1",
        price: t1Price, color: t1Changed ? "#e3b341" : T1_COLOR,
        title: t1.broken ? "T1 broke" : "T1", trend: t1.broken ? null : t1,
      });
    if (t0 && t0Price != null && show.t0)
      l.push({ id: "t0", price: t0Price, color: t0Changed ? "#e3b341" : T0_COLOR, title: "T0", trend: t0 });
    if (ladder[6] != null && show.sell) l.push({ id: "6", price: ladder[6]!, title: "Sell", color: tone(6, SELL_COLOR) });
    if (detail.position && show.cost) l.push({ price: detail.position.cost, title: "Cost", color: COST_COLOR });
    return l;
  }, [detail, ladder, saved, t1, t1Price, t1Changed, t0, t0Price, t0Changed, show]);

  // Every change saves itself once it's valid (a drag, a typed price, Fill,
  // a drawn or cleared line). Undo steps back one save at a time.
  async function save() {
    if (!dirty || problem || saving) return;
    setSaving(true);
    try {
      const buys = [1, 2, 3, 4].filter((k) => ladder[k] != null).map((k) => ({ rating: k, price: ladder[k]! }));
      let d = detail;
      if ([1, 2, 3, 4, 5].some((k) => ladder[k] !== saved[k]))
        d = await dash.saveLadder(symbol, { buys, five_star: ladder[5] });
      if (t1Changed) d = await dash.saveT1(symbol, t1);
      if (t0Changed) d = await dash.saveT0(symbol, t0);
      if (draft && draft[6] !== saved[6])
        // Back at cost +2% means "no custom price", so it keeps tracking your cost.
        d = await dash.saveSell(symbol, draft[6] == null || draft[6] === defaultSell(detail) ? null : draft[6]);
      setDetail(d);
      setDraft(null); setT1Draft(undefined); setT0Draft(undefined);
      loadWatchlist();
    } catch (e) {
      setError(String(e));
    } finally {
      setSaving(false);
    }
  }

  async function reassess() {
    try {
      setRun(await dash.runGrade(symbol));
    } catch (e) {
      setError(String(e));
    }
  }

  async function undo() {
    try {
      setDetail(await dash.undoLadder(symbol));
      setDraft(null); setT1Draft(undefined); setT0Draft(undefined); setDrawing(null);
      setReasons({});
      loadWatchlist();
    } catch (e) {
      setError(String(e));
    }
  }
  const saveRef = useRef(save);
  saveRef.current = save;
  useEffect(() => {
    if (!dirty || problem || editLocked || drawing) return;
    const t = setTimeout(() => saveRef.current(), 300);
    return () => clearTimeout(t);
  }, [dirty, problem, editLocked, drawing, draft, t1Draft, t0Draft]);

  async function start(kind: "scan" | "claude") {
    if (kind === "claude" && !window.confirm(
      "Run full RADAR through Claude? It takes about 3-6 minutes and uses your Claude plan. " +
      "It can scan and update notes and the Overview, but cannot trade, commit or publish.")) return;
    try {
      setRun(await (kind === "scan" ? dash.runScan() : dash.runClaude()));
    } catch (e) {
      setError(String(e));
    }
  }

  const progress = run?.lines.filter((l) => l.includes("tickers fetched")).at(-1);

  return (
    // Full screen: covers the site header and fills the window, like a trading app.
    <div className="terminal fixed inset-0 z-20 flex flex-col bg-[#0e1117] p-3 text-[13px] text-[#c9d1d9]">
      {/* Top bar: run buttons and status */}
      <div className="mb-3 flex shrink-0 flex-wrap items-center gap-2 border-b border-[#262c36] pb-3">
        <a href="/" className="mr-2 font-medium text-[#e6edf3]">stock<span className="text-[#8b949e]">-alerts</span></a>
        <button onClick={() => start("scan")} disabled={run?.running}
          className="rounded-md border border-[#30363d] px-3 py-1.5 hover:bg-[#1c2330] disabled:opacity-50">
          Quick scan
        </button>
        <button onClick={() => start("claude")} disabled={run?.running}
          className="rounded-md border border-[#2f81f7] px-3 py-1.5 text-[#79b8ff] hover:bg-[#13233a] disabled:opacity-50">
          Claude scan
        </button>
        <button onClick={() => setShowOverview((v) => !v)} disabled={!overview}
          title={overview?.updated ? `Claude's write-up from the last Claude scan (${overview.updated.slice(5).replace("T", " ")})` : "No write-up yet"}
          className={`rounded-md border px-3 py-1.5 disabled:opacity-50 ${showOverview ? "border-[#2f81f7] bg-[#13233a] text-[#79b8ff]" : "border-[#30363d] hover:bg-[#1c2330]"}`}>
          Overview{overview?.updated ? ` ${overview.updated.slice(5, 10).replace("-", "/")} ${overview.updated.slice(11, 16)}` : ""}
        </button>
        <span className="mx-1 h-5 w-px bg-[#30363d]" />
        <button onClick={toggleQuality} aria-pressed={quality}
          title={quality
            ? `Hiding ${benchedCount} stocks the scanner benches: weak business and product, or D/F management. Click to show them.`
            : "Showing benched stocks (dimmed). Click to hide them."}
          className={`rounded-md border px-2.5 py-1.5 ${quality ? "border-[#2ea043] bg-[#12261e] text-[#5dcaa5]" : "border-[#30363d] text-[#8b949e] hover:bg-[#1c2330]"}`}>
          Quality{quality ? " ✓" : ""}
        </button>
        {GRADE_KEYS.map((k) => (
          <button key={k} onClick={() => cycleMin(k)}
            title={`Hide stocks graded under ${GRADE_LEVELS[mins[k]].label} on ${GRADE_NAMES[k]} (ungraded stocks and your holdings always show). Click to change.`}
            className={`rounded-md border px-2.5 py-1.5 ${mins[k] ? "border-[#2f81f7] text-[#79b8ff]" : "border-[#30363d] text-[#8b949e]"} hover:bg-[#1c2330]`}>
            {GRADE_NAMES[k]}: {GRADE_LEVELS[mins[k]].label}
          </button>
        ))}
        <span className="text-[#8b949e]">
          {run?.running
            ? `${run.kind === "claude" ? "Claude scan" : run.kind?.startsWith("grade") ? `Reassessing ${run.kind.slice(6)}` : "Scan"} running since ${run.started?.slice(11)}${progress ? ` · ${progress.trim()}` : ""}`
            : run?.finished
              ? `Last ${run.kind} finished ${run.finished.slice(11)}${run.exit_code ? ` with error ${run.exit_code}` : ""}`
              : "No run yet this session"}
        </span>
        {schwab && (() => {
          const h = schwab.hours_left;
          const out = !schwab.logged_in || h <= 0;
          const soon = !out && h <= 48;
          const left = h >= 24 ? `${Math.floor(h / 24)}d` : `${Math.max(0, Math.floor(h))}h`;
          return (
            <button onClick={() => setSchwabOpen((v) => !v)}
              title={schwab.expires ? `Schwab login runs out ${schwab.expires.replace("T", " ")}. Click to log in again.` : "Not logged in to Schwab"}
              className={`ml-auto rounded-md border px-2.5 py-1.5 ${out ? "border-[#f85149] bg-[#3a1620] text-[#ffa198]"
                : soon ? "border-[#e3b341] text-[#e3b341]" : "border-[#30363d] text-[#6e7681]"} hover:bg-[#1c2330]`}>
              {out ? "Schwab logged out: log in" : soon ? `Schwab login ends in ${left}: renew` : `Schwab ${left}`}
            </button>
          );
        })()}
        <button onClick={refresh} disabled={refreshing} title="Get new prices from Schwab (keeps your list tab and any unsaved draft)"
          className="rounded-md border border-[#30363d] px-3 py-1.5 hover:bg-[#1c2330] disabled:opacity-50">
          {refreshing ? "Refreshing..." : "↻ Refresh"}
        </button>
        <span className="text-[11px] text-[#6e7681]">
          {refreshedAt ? `prices ${refreshedAt.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}` : ""}
        </span>
      </div>

      {error && (
        <div className="mb-3 flex items-start gap-3 rounded-md bg-[#3a1620] px-3 py-2 text-[#ffa198]">
          <span className="flex-1">{error.replace(/^Error: /, "")}</span>
          <button onClick={() => setError(null)} title="Dismiss" className="text-[#ffa198] hover:text-white">×</button>
        </div>
      )}

      {schwabOpen && (
        <div className="mb-3 rounded-md border border-[#30363d] bg-[#161b22] px-3 py-2 leading-6">
          <div className="mb-1 font-medium text-[#e6edf3]">Log in to Schwab again</div>
          <div>
            1. <button onClick={schwabLogin} className="text-[#79b8ff] hover:underline">Open the Schwab login</button>{" "}
            (a new tab). Log in, approve the app, and pick your account.
          </div>
          <div>
            2. Schwab then sends you to a page that won&apos;t load (it starts with https://127.0.0.1). That&apos;s
            expected. Copy the whole address from that tab&apos;s address bar and paste it here:
          </div>
          <div className="mt-1 flex gap-2">
            <input value={schwabUrl} onChange={(e) => setSchwabUrl(e.target.value)} placeholder="https://127.0.0.1/?code=..."
              className="flex-1 rounded-md border border-[#30363d] bg-[#0d1117] px-2 py-1 outline-none focus:border-[#2f81f7]" />
            <button onClick={schwabFinish} disabled={schwabBusy || !schwabUrl.trim()}
              className="rounded-md bg-[#238636] px-3 py-1 text-white hover:bg-[#2ea043] disabled:opacity-50">
              {schwabBusy ? "Saving..." : "Finish"}
            </button>
            <button onClick={() => setSchwabOpen(false)} className="rounded-md border border-[#30363d] px-3 py-1 hover:bg-[#1c2330]">Cancel</button>
          </div>
          <div className="mt-1 text-[11px] text-[#6e7681]">
            Your password only goes to Schwab. The new token is saved on this PC (state/schwab_token.json), same as the terminal login.
          </div>
        </div>
      )}

      {showOverview && overview && (
        <div className="relative mb-3 shrink-0">
          <div className="max-h-[40vh] overflow-auto whitespace-pre-wrap rounded-md bg-[#161b22] p-3 pr-8 text-[13px] leading-6">
            <OverviewText md={overview.markdown} onTicker={setSymbol} />
          </div>
          <CloseX onClick={() => setShowOverview(false)} title="Close the Overview (the Overview button opens it again)" />
        </div>
      )}

      {run && (run.running || run.exit_code) && !hideLog ? (
        <div className="relative mb-3 shrink-0">
          <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-all rounded-md bg-[#161b22] p-2 pr-8 text-[11px] text-[#8b949e]">
            {run.lines.map(stripAnsi).filter((l) => !NOISE.test(l)).slice(-12).join("\n")}
          </pre>
          <CloseX onClick={() => setHideLog(true)} title={run.running ? "Hide the output (the scan keeps running)" : "Close the scan output"} />
        </div>
      ) : null}

      <div className="grid min-h-0 flex-1 grid-cols-[260px_minmax(0,1fr)_270px] gap-3">
        {/* Watchlist */}
        <div className="flex min-h-0 flex-col border-r border-[#262c36] pr-2">
          <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search ticker"
            className="mb-2 w-full rounded-md border border-[#30363d] bg-[#0d1117] px-2 py-1 outline-none focus:border-[#2f81f7]"
            onKeyDown={(e) => {
              if (e.key === "Enter" && shown[0]) {
                setSymbol(shown[0].symbol);
                setSearch("");
              }
            }} />
          <div className="mb-2 flex gap-1 text-[12px]">
            {(["near", "fav", "held", "all", "chart"] as Filter[]).map((f) => (
              <button key={f} onClick={() => setFilter(f)} aria-pressed={filter === f}
                className={`whitespace-nowrap rounded px-1.5 py-0.5 ${filter === f ? "bg-[#1c2330] text-[#e6edf3]" : "text-[#8b949e] hover:text-[#e6edf3]"}`}>
                {f === "near" ? "Near" : f === "fav" ? "Fav" : f === "held" ? "Held" : f === "all" ? "All"
                  : <span title="Ladders that no longer fit the chart: price 20%+ above R1 or 10%+ under R4, moved 20%+ since set, set 90+ days ago, auto and never reviewed, or no ladder">Needs chart</span>}
              </button>
            ))}
            <span className="ml-auto text-[#6e7681]">{shown.length}</span>
          </div>
          <div ref={listRef} className="min-h-0 flex-1 overflow-y-auto">
            {shown.map((r) => (
              <button key={r.symbol} onClick={() => setSymbol(r.symbol)}
                title={r.benched ? `Benched: ${r.bench_why ?? "quality"}` : undefined}
                className={`flex w-full items-center justify-between rounded px-2 py-1 text-left ${r.benched ? "opacity-45" : ""} ${r.symbol === symbol ? "bg-[#1c2330]" : "hover:bg-[#161b22]"}`}>
                <span className="flex items-baseline text-[#e6edf3]">
                  {/* $ = you hold it */}
                  <span className="w-3 shrink-0 text-[11px] font-semibold text-[#3fb950]"
                    title={r.held ? "You hold this" : undefined}>
                    {r.held ? "$" : ""}
                  </span>
                  {r.symbol}
                  {/* # = you set a line here yourself in the last 4 weeks;
                      red once that ladder needs redrawing anyway */}
                  {r.charted_days != null && (
                    <span className={`ml-1 text-[13px] font-semibold leading-none ${r.needs_chart?.length ? "text-[#f6465d]" : "text-[#4f7cff]"}`}
                      title={`You charted this ${r.charted_days === 0 ? "today" : `${r.charted_days}d ago`}`
                        + (r.needs_chart?.length ? ` · needs charting again: ${r.needs_chart.join(" · ")}` : "")}>#</span>
                  )}
                  {favs.includes(r.symbol) && <span className="ml-1 text-[11px] text-[#e3b341]">★</span>}
                  {r.five_star_pct != null && r.five_star_pct <= 2.5 && <span className="ml-1 text-[#5dcaa5]">*</span>}
                </span>
                <span className="flex items-baseline gap-2">
                  {filter === "chart" && r.needs_chart?.length ? (
                    <span className="w-[130px] truncate text-right text-[11px] text-[#e3b341]" title={r.needs_chart.join(" · ")}>
                      {r.needs_chart[0]}
                    </span>
                  ) : r.near_label && (
                    <span className={`w-[78px] text-right text-[11px] ${r.rungs && Object.keys(r.rungs).length ? "" : nearTone(r)}`}
                      style={r.rungs && Object.keys(r.rungs).length ? { color: buyHeat(r.price, r.rungs as unknown as Ladder) } : undefined}
                      title="Closest line and how far the price is from it; colored red (above R1) to green (under R4)">
                      {r.near_label} {pct(r.near_pct)}
                    </span>
                  )}
                  <span className={`w-[52px] text-right ${r.change_pct == null ? "text-[#6e7681]" : r.change_pct < 0 ? "text-[#f6465d]" : "text-[#26a69a]"}`} title="Today's change">
                    {pct(r.change_pct, true).replace(/(\.\d)\d%/, "$1%")}
                  </span>
                </span>
              </button>
            ))}
          </div>
        </div>

        {/* Chart */}
        <div className="flex min-h-0 min-w-0 flex-col">
          <div className="mb-2 flex items-baseline gap-3">
            <span className="text-lg font-medium text-[#e6edf3]">{symbol}</span>
            <span className="text-lg text-[#e6edf3]">{money(price)}</span>
            <span className={change == null ? "" : change < 0 ? "text-[#f6465d]" : "text-[#26a69a]"}>{pct(change)}</span>
            {detail?.position && (
              <span className="text-[#8b949e]">
                {detail.position.shares} @ {money(detail.position.cost)}
                {price != null && (
                  <span className={price >= detail.position.cost ? " text-[#26a69a]" : " text-[#f6465d]"}>
                    {" "}{pct((price / detail.position.cost - 1) * 100)}
                  </span>
                )}
              </span>
            )}
          </div>
          <div className="mb-1 flex items-center gap-1 text-[11px]">
            {Object.keys(RANGES).map((r) => (
              <button key={r} onClick={() => pickRange(r)} aria-pressed={range === r}
                className={`rounded px-2 py-0.5 ${range === r ? "bg-[#1c2330] text-[#e6edf3]" : "text-[#8b949e] hover:text-[#e6edf3]"}`}>
                {r}
              </button>
            ))}
            <span className="mx-1 h-3 w-px bg-[#30363d]" />
            {(["D", "W"] as const).map((i) => (
              <button key={i} onClick={() => pickInterval(i)} aria-pressed={interval === i}
                title={i === "D" ? "Daily candles: one per trading day" : "Weekly candles: one per week"}
                className={`rounded px-2 py-0.5 ${interval === i ? "bg-[#1c2330] text-[#e6edf3]" : "text-[#8b949e] hover:text-[#e6edf3]"}`}>
                {i}
              </button>
            ))}
          </div>
          <div className="min-h-0 flex-1">
            {drawing && (
              <div className="mb-1 rounded border border-[#e3b341] bg-[#2a2111] px-2 py-1 text-[12px] text-[#e3b341]">
                {drawing.which === "t0" ? "T0 sell trendline" : "T1 trendline"}: click the {drawing.first ? "second" : "first"} {drawing.which === "t0" ? "high" : "low"}{" "}
                on the chart (it snaps to the nearest candle {drawing.which === "t0" ? "high" : "low"}) · <button onClick={() => setDrawing(null)} className="underline">cancel</button> or Esc
              </div>
            )}
            <CandleChart bars={shownBars} lines={lines} rangeDays={RANGES[range]}
              priceColor={buyHeat(price, ladder)} showPrice={show.price}
              averages={AVERAGES.filter((a) => show[a.key] && !(weekly && a.days < 7))
                .map((a) => ({ key: a.key, color: a.color, period: weekly ? Math.round(a.days / 5) : a.days }))}
              onPick={drawing ? onPick : undefined} pickHigh={drawing?.which === "t0"} preview={drawing?.first ?? null}
              onTrendMove={drawing ? undefined : (id, tr) => (id === "t0" ? setT0Draft : setT1Draft)(tr)}
              onDrag={editLocked ? undefined : (id, p) => setRung(Number(id), p)} />
          </div>
        </div>

        {/* Grades + ladder */}
        <div className="min-h-0 overflow-y-auto border-l border-[#262c36] pl-3">
          <div className="mb-1 flex items-center justify-between">
            <span className="text-[#8b949e]">
              Grades{detail?.graded && <span className="text-[#6e7681]"> · {detail.graded}</span>}
            </span>
            <button onClick={reassess} disabled={editLocked} title="Claude re-researches this stock and updates its grades"
              className="rounded border border-[#2f81f7] px-2 py-0.5 text-[11px] text-[#79b8ff] hover:bg-[#13233a] disabled:opacity-50">
              Reassess
            </button>
          </div>
          {detail?.grades.map((g) => (
            <GradeRow key={`${symbol}-${g.key}`} g={g} locked={editLocked}
              onChange={async (grade) => {
                try {
                  setDetail(await dash.saveGrade(symbol, g.key, grade));
                } catch (e) {
                  setError(String(e));
                }
              }} />
          ))}

          <div className="mb-1 mt-4 text-[#8b949e]">
            Ladder{detail?.ladder_updated && <span className="text-[#6e7681]"> · set {detail.ladder_updated}</span>}
          </div>
          {detail && (
            <div onClickCapture={() => reveal("t0")}>
            <T1Row name="T0" price={t0Price} live={price} trend={t0} changed={t0Changed} locked={editLocked}
              drawing={drawing?.which === "t0"} onDraw={() => setDrawing({ which: "t0", first: null })} onClear={() => setT0Draft(null)} />
            </div>
          )}
          {detail && (
            <div onClickCapture={() => reveal("t1")}>
            <T1Row price={t1Price} live={price} trend={t1} changed={t1Changed} locked={editLocked}
              drawing={drawing?.which === "t1"} onDraw={() => setDrawing({ which: "t1", first: null })} onClear={() => setT1Draft(null)} />
            </div>
          )}
          {detail && [5, 1, 2, 3, 4].map((k) => (
            <div key={`${symbol}-${k}`} onClickCapture={() => reveal(k === 5 ? "five" : (`r${k}` as ToggleKey))}>
            <EditRung label={k === 5 ? "5-star" : `R${k}`} value={ladder[k]} price={price}
              changed={ladder[k] !== saved[k]} locked={editLocked}
              pin={k === 5 ? undefined : { on: pinned.has(k), toggle: () => togglePin(k) }}
              reason={reasons[k]}
              tone={k === 5 ? "text-[#79b8ff]" : "text-[#c9d1d9]"}
              onChange={(p) => setRung(k, p)}
              suggest={() => {
                // A starting point for a new rung: 5% under the rung above it, or under the price.
                const above = [4, 3, 2, 1].map((j) => (j < k ? ladder[j] : null)).find((x) => x != null);
                return Math.round((k === 5 ? price ?? 0 : (above ?? price ?? 0) * 0.95) * 100) / 100;
              }} />
            </div>
          ))}
          {detail?.position && (
            <div onClickCapture={() => reveal("sell")}>
            <EditRung key={`${symbol}-sell`} label="Sell" value={ladder[6]} price={price} sell
              changed={ladder[6] !== saved[6]} locked={editLocked} tone="text-[#2f9e44]"
              reason={ladder[6] === defaultSell(detail) ? undefined
                : `your price (default is cost +2% = ${money(defaultSell(detail))})`}
              clearTitle="Reset to cost +2%"
              onChange={(p) => setRung(6, p ?? defaultSell(detail))}
              suggest={() => defaultSell(detail) ?? 0} />
            </div>
          )}

          {problem && <div className="mt-2 text-[#e3b341]">{problem}</div>}
          {editLocked && <div className="mt-2 text-[#8b949e]">Editing pauses while a scan runs.</div>}
          <div className="mt-2 flex flex-wrap gap-2">
            <button onClick={fill} disabled={editLocked || filling}
              title="Keep the pinned rungs and fill the others from chart levels (saves right away; Undo puts them back)"
              className="rounded-md border border-[#2f81f7] px-3 py-1 text-[#79b8ff] hover:bg-[#13233a] disabled:opacity-50">
              {filling ? "Filling..." : "Fill the rest"}
            </button>
            {problem && (
              <button onClick={() => { setDraft(null); setT1Draft(undefined); setT0Draft(undefined); setDrawing(null); setReasons({}); }}
                title="Put the rungs back the way they're saved"
                className="rounded-md border border-[#30363d] px-3 py-1 hover:bg-[#1c2330]">Put back</button>
            )}
            <button onClick={undo} disabled={editLocked || saving || dirty || !detail?.can_undo}
              title="Step back one save for this stock (press again to go further back)"
              className="rounded-md border border-[#30363d] px-3 py-1 hover:bg-[#1c2330] disabled:opacity-40">
              {saving ? "Saving..." : "Undo last save"}
            </button>
          </div>

          {detail?.what && <p className="mt-4 leading-5 text-[#8b949e]">{detail.what}</p>}

          {/* Chart toggles: which lines and averages to draw */}
          <button onClick={toggleFav} aria-pressed={isFav}
            className={`mt-4 w-full rounded-md border px-3 py-1.5 text-left ${isFav ? "border-[#e3b341] bg-[#2a2111] text-[#e3b341]" : "border-[#30363d] text-[#8b949e] hover:text-[#e6edf3]"}`}>
            {isFav ? `★ ${symbol} is a favorite` : `☆ Add ${symbol} to favorites`}
          </button>
          <div className="mb-1 mt-4 text-[#8b949e]">On the chart</div>
          <div className="mb-1 grid grid-cols-2 gap-1 text-[13px]">
            <button onClick={hideAll} title="Hide every line and average"
              className="rounded border border-[#30363d] bg-[#161b22] py-1.5 font-medium text-[#c9d1d9] hover:bg-[#1c2330] hover:text-[#e6edf3]">
              Hide
            </button>
            <button onClick={() => setAll(DEFAULT_SHOW)} title="Back to the default set"
              className="rounded border border-[#30363d] bg-[#161b22] py-1.5 font-medium text-[#c9d1d9] hover:bg-[#1c2330] hover:text-[#e6edf3]">
              Default
            </button>
          </div>
          <div className="grid grid-cols-3 gap-1 text-[12px]">
            {TOGGLES.map((t) => {
              const off = weekly && AVERAGES.some((a) => a.key === t.key && a.days < 7);
              return (
                <button key={t.key} onClick={() => toggle(t.key)} disabled={off} aria-pressed={show[t.key]}
                  title={off ? "Not shown on weekly candles" : t.tip}
                  className={`rounded border px-1.5 py-1 text-left disabled:opacity-40 ${show[t.key] ? "border-[#30363d] text-[#e6edf3]" : "border-[#21262d] text-[#6e7681] line-through"} hover:bg-[#1c2330]`}>
                  <span style={{ color: show[t.key] ? t.color : undefined }}>●</span> {t.label}
                </button>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}

/** The Overview: ## headings, **bold**, and [[TICKER]] as links that open the chart. */
function OverviewText({ md, onTicker }: { md: string; onTicker: (s: string) => void }) {
  const inline = (text: string, key: string): React.ReactNode[] =>
    text.split(/(\*\*[^*]+\*\*|\[\[[^\]]+\]\])/).map((part, i) => {
      const k = `${key}.${i}`;
      if (part.startsWith("**") && part.endsWith("**"))
        return <strong key={k} className="font-semibold text-[#e6edf3]">{inline(part.slice(2, -2), k)}</strong>;
      const t = part.match(/^\[\[([^\]]+)\]\]$/);
      if (t)
        return (
          <button key={k} onClick={() => onTicker(t[1].toUpperCase())} title={`Open ${t[1]} on the chart`}
            className="font-medium text-[#58a6ff] hover:underline">{t[1]}</button>
        );
      return part;
    });
  return (
    <>
      {md.split("\n").map((line, i) =>
        line.startsWith("## ") ? (
          <div key={i} className={`font-semibold text-[#e6edf3] ${i ? "mt-2" : ""}`}>{inline(line.slice(3), `h${i}`)}</div>
        ) : (
          <div key={i} className="text-[#c9d1d9]">{inline(line, `l${i}`)}</div>
        ),
      )}
    </>
  );
}

function CloseX({ onClick, title }: { onClick: () => void; title: string }) {
  return (
    <button onClick={onClick} title={title} aria-label={title}
      className="absolute right-2 top-1.5 rounded px-1.5 text-[15px] leading-6 text-[#8b949e] hover:bg-[#30363d] hover:text-[#e6edf3]">
      ×
    </button>
  );
}

// Green once a buy line is reached (or a sell line passed), amber when close.
function nearTone(r: WatchRow) {
  const p = r.near_pct ?? 99;
  const reached = r.near_label === "Sell" ? p >= 0 : p <= 0;
  if (reached) return r.near_label === "Sell" ? "text-[#2f9e44]" : "text-[#5dcaa5]";
  return Math.abs(p) <= 2.5 ? "text-[#e3b341]" : "text-[#6e7681]";
}

// Claude Code's harmless startup notes (e.g. "Permission allow rule "Read(*)"
// adds nothing...") from your settings file: not about the scan, so hidden.
const NOISE = /^Permission allow rule /;

// Claude Code colors its warnings with terminal escape codes; drop them.
const stripAnsi = (s: string) => s.replace(/\u001b\[[0-9;]*m/g, "");

/**
 * One grade: hover for why it got that grade, click to change it (the
 * hand-set ones). Pricing and Fundamentals are computed by the scanner.
 */
const RANGES: Record<string, number> = { "3M": 91, "6M": 182, "1Y": 365, "2Y": 730, "5Y": 1826 };

function GradeRow({ g, locked, onChange }: { g: Grade; locked: boolean; onChange: (grade: string | null) => void }) {
  const [editing, setEditing] = useState(false);
  const source = g.by === "hand" ? `Set by you${g.set ? ` on ${g.set}` : ""}`
    : g.by === "scanner" ? "Computed by the scanner from fundamentals, every scan"
    : "Graded by Claude";
  return (
    <div className="group relative flex items-center justify-between py-0.5">
      <span className="text-[#8b949e]">
        {g.label}
        {g.by === "hand" && <span className="ml-1 text-[10px] text-[#6e7681]">you</span>}
      </span>
      {editing ? (
        <select autoFocus defaultValue={g.grade ?? ""} onBlur={() => setEditing(false)}
          onChange={(e) => {
            setEditing(false);
            onChange(e.target.value || null);
          }}
          className="rounded border border-[#2f81f7] bg-[#0d1117] px-1 text-[12px] outline-none">
          <option value="">none</option>
          {GRADE_CHOICES.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      ) : (
        <button onClick={() => g.editable && !locked && setEditing(true)}
          className={`rounded bg-[#1c2330] px-1.5 ${gradeTone(g.grade)} ${g.editable ? "hover:ring-1 hover:ring-[#2f81f7]" : "cursor-default"}`}>
          {g.grade ?? "missing"}
        </button>
      )}
      {/* Tooltip: below the row, inside the panel so it never runs off-screen. */}
      {!editing && (
        <div className="pointer-events-none absolute right-0 top-full z-30 hidden w-full rounded-md border border-[#30363d] bg-[#161b22] p-2 text-[12px] leading-5 text-[#c9d1d9] shadow-lg group-hover:block">
          {g.why ?? "No reason recorded yet."}
          <div className="mt-1 text-[11px] text-[#6e7681]">{source}{g.editable ? " · click the grade to change it" : ""}</div>
        </div>
      )}
    </div>
  );
}

/** One editable rung: click the price to type, x to clear, + add when empty. */
/** T1: your one trendline, drawn on the chart, separate from the rungs. */
function T1Row({ name = "T1", price, live, trend, changed, locked, drawing, onDraw, onClear }: {
  /** "T1" = buy trendline through lows; "T0" = sell trendline through highs. */
  name?: "T1" | "T0";
  price: number | null; live: number | null; trend: Trend | null; changed: boolean; locked: boolean;
  drawing: boolean; onDraw: () => void; onClear: () => void;
}) {
  const sell = name === "T0";
  const color = sell ? T0_COLOR : T1_COLOR;
  const pts = sell ? "two highs" : "two lows";
  const draw = (
    <button onClick={onDraw} disabled={locked}
      title={`${trend ? "Redraw" : "Draw"} ${name}: click ${pts} on the chart`}
      style={drawing ? undefined : { color }}
      className={`${drawing ? "text-[#e3b341]" : ""} hover:underline disabled:opacity-50`}>
      {trend ? "↗ redraw" : "↗ draw"}
    </button>
  );
  if (!trend || price == null)
    return (
      <div className="flex justify-between py-0.5">
        <span className="ml-5 text-[#6e7681]">{name} {sell ? "sell trendline" : "trendline"}</span>
        {draw}
      </div>
    );
  const away = live ? (live / price - 1) * 100 : null;
  // T1 is hit when the price drops to it; T0 when the price rises to it.
  const hit = away != null && (sell ? away >= 0 : away <= 0);
  return (
    <div className="py-0.5">
      <div className="group flex items-center justify-between">
        <span className="ml-5" style={{ color: changed ? "#e3b341" : color }}>{name} {money(price)}</span>
        <span className="flex items-center gap-2">
          <span className="opacity-0 group-hover:opacity-100">{draw}</span>
          <span className={hit ? "text-[#5dcaa5]" : Math.abs(away ?? 99) <= 2.5 ? "text-[#e3b341]" : "text-[#6e7681]"}>
            {hit ? "hit" : pct(away)}
          </span>
          <button onClick={onClear} disabled={locked} aria-label={`Clear ${name}`} title={`Clear ${name}`}
            className="text-[#6e7681] opacity-0 hover:text-[#f6465d] group-hover:opacity-100">x</button>
        </span>
      </div>
      <div className="ml-5 text-[11px] leading-4 text-[#8b949e]">{sell ? trendNote(trend)?.replace(", updated each scan", "") : trendNote(trend)}</div>
    </div>
  );
}

/** The line under T1: its slope, or that it broke. */
function trendNote(t: Trend | null | undefined) {
  if (!t) return undefined;
  if (t.broken) return `broke ${t.broken}: frozen here. Redraw it or clear it.`;
  const d = perDay(t);
  const sign = d >= 0 ? "+" : "-";
  return `trendline ${sign}$${Math.abs(d).toFixed(2)}/day (${sign}$${Math.abs(d * 30).toFixed(0)}/month), updated each scan`;
}

function EditRung({ label, value, price, changed, locked, tone, onChange, suggest, pin, reason, sell = false, clearTitle,
 }: {
  label: string; value: number | null; price: number | null; changed: boolean; locked: boolean;
  tone: string; onChange: (p: number | null) => void; suggest: () => number;
  pin?: { on: boolean; toggle: () => void }; reason?: string;
  /** A sell line is "hit" when the price is above it, not below. */
  sell?: boolean; clearTitle?: string;
}) {
  const pinButton = pin && (
    <button onClick={pin.toggle} aria-pressed={pin.on} title={pin.on ? "Pinned: Fill keeps this rung" : "Not pinned: Fill may move this rung"}
      className={`mr-1 w-4 text-[11px] ${pin.on ? "text-[#e3b341]" : "text-[#30363d] hover:text-[#8b949e]"}`}>
      {pin.on ? "●" : "○"}
    </button>
  );
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  const begin = (start: number) => {
    if (locked) return;
    setText(start ? String(start) : "");
    setEditing(true);
  };
  const commit = () => {
    const p = parseFloat(text);
    if (p > 0) onChange(p);
    setEditing(false);
  };

  if (editing)
    return (
      <div className="flex items-center justify-between gap-2 py-0.5">
        <span className={tone}>{label}</span>
        <input autoFocus value={text} inputMode="decimal" onChange={(e) => setText(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") commit();
            if (e.key === "Escape") setEditing(false);
          }}
          className="w-24 rounded border border-[#2f81f7] bg-[#0d1117] px-1 text-right outline-none" />
      </div>
    );

  if (value == null)
    return (
      <div className="flex justify-between py-0.5">
        <span className="text-[#6e7681]">{label}</span>
        <button onClick={() => begin(suggest())} disabled={locked}
          className="text-[#79b8ff] hover:underline disabled:opacity-50">+ add</button>
      </div>
    );

  const away = price ? (price / value - 1) * 100 : null;
  const hit = away != null && (sell ? away >= 0 : away <= 0);
  return (
    <div className="py-0.5">
    <div className="group flex items-center justify-between">
      <span className="flex items-center">
      {pinButton}
      <button onClick={() => begin(value)} disabled={locked} title="Click to type a new price"
        className={`${changed ? "text-[#e3b341]" : tone} rounded px-0.5 text-left hover:bg-[#1c2330]`}>
        {label} {money(value)}
      </button>
      </span>
      <span className="flex items-center gap-2">
        <span className={hit ? "text-[#5dcaa5]" : Math.abs(away ?? 99) <= 2.5 ? "text-[#e3b341]" : "text-[#6e7681]"}>
          {hit ? "hit" : pct(away)}
        </span>
        <button onClick={() => onChange(null)} disabled={locked} aria-label={clearTitle ?? `Clear ${label}`} title={clearTitle}
          className="text-[#6e7681] opacity-0 hover:text-[#f6465d] group-hover:opacity-100">x</button>
      </span>
    </div>
    {reason && <div className="ml-5 text-[11px] leading-4 text-[#8b949e]">{reason}</div>}
    </div>
  );
}

