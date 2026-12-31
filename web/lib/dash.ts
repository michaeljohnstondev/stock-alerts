/**
 * Client for the /dash endpoints (api/dashboard.py).
 *
 * These run in the browser, not on the Next server, because the terminal
 * page polls for fresh prices and run status while it is open.
 */

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

export interface SchwabStatus {
  logged_in: boolean;
  expires: string | null;
  hours_left: number;
}

export interface WatchRow {
  symbol: string;
  price: number | null;
  change_pct: number | null;
  held: boolean;
  shares: number | null;
  five_star: number | null;
  five_star_pct: number | null;
  deepest_hit: number;
  next_rung: number | null;
  next_rung_price: number | null;
  next_rung_pct: number | null;
  sell_line: number | null;
  sell_pct: number | null;
  ai: string | null;
  mgmt?: string | null;
  product?: string | null;
  /** Sitting out by the scanner's quality rule (never true for holdings). */
  benched?: boolean;
  bench_why?: string | null;
  /** The closest line either side of the price: 5★, R1-R4 or Sell. */
  near_label: string | null;
  near_pct: number | null;
  /** R1-R4 prices by rung number. */
  rungs?: Record<string, number>;
  /** Why the buy ladder should be redrawn; empty when it fits the chart. */
  needs_chart?: string[];
  /** Days since you last set a line here yourself; null if over 4 weeks. */
  charted_days?: number | null;
}

export interface Grade {
  key: string;
  label: string;
  grade: string | null;
  why: string | null;
  /** "hand" when you set it, "scanner" for computed ones, else Claude/RADAR. */
  by: string | null;
  set: string | null;
  editable: boolean;
}

export const GRADE_CHOICES = ["A+", "A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D+", "D", "D-", "F"];

/** A sloped rung: the line through (t1, p1) and (t2, p2), unix seconds. */
export interface Trend {
  t1: number;
  p1: number;
  t2: number;
  p2: number;
  /** Date the line broke; the rung is frozen at its value that day. */
  broken?: string | null;
}

export const trendAt = (tr: Trend, t: number) =>
  tr.t2 === tr.t1 ? tr.p2 : tr.p1 + ((tr.p2 - tr.p1) * (t - tr.t1)) / (tr.t2 - tr.t1);

export interface Rung {
  price: number;
  rating: number;
  /** Per-rung stamps, written by dashboard saves (older rungs lack them). */
  set?: string;
  set_price?: number;
  source?: string;
}

export interface StockDetail {
  symbol: string;
  price: number | null;
  change_pct: number | null;
  what: string | null;
  outlook: string | null;
  grades: Grade[];
  graded: string | null;
  buys: Rung[];
  five_star: number | null;
  /** Your one trendline (T1), at today's value; null when not drawn. */
  t1?: (Trend & { price: number; set?: string }) | null;
  /** Your sell trendline through highs (dashboard only). */
  t0?: (Trend & { price: number; set?: string }) | null;
  ladder_updated: string | null;
  position: { shares: number; cost: number } | null;
  sell_line: number | null;
  /** true when the sell line is your own price, not cost +2%. */
  sell_custom?: boolean;
  can_undo: boolean;
}

export interface Bar {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface RunStatus {
  kind: string | null;   // "scan", "claude" or "grade KLAC"
  running: boolean;
  started: string | null;
  finished: string | null;
  exit_code: number | null;
  lines: string[];
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { cache: "no-store", ...init });
  } catch {
    // The browser's bare "TypeError: Failed to fetch": nothing answered.
    throw new Error("Can't reach the stock-alerts API on port 8000. It may be restarting; try ↻ Refresh in a few seconds.");
  }
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`${res.status}: ${body}`);
  }
  return res.json() as Promise<T>;
}

export const dash = {
  watchlist: () => call<WatchRow[]>("/dash/watchlist"),
  stock: (s: string) => call<StockDetail>(`/dash/stock/${encodeURIComponent(s)}`),
  candles: (s: string, days = 1830) =>
    call<Bar[]>(`/dash/candles/${encodeURIComponent(s)}?days=${days}`),
  overview: () => call<{ markdown: string; updated: string | null }>("/dash/overview"),
  status: () => call<RunStatus>("/dash/run/status"),
  schwab: () => call<SchwabStatus>("/dash/schwab"),
  schwabStart: () => call<{ url: string }>("/dash/schwab/start", { method: "POST" }),
  schwabFinish: (url: string) =>
    call<SchwabStatus>("/dash/schwab/finish", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url }),
    }),
  runScan: () => call<RunStatus>("/dash/run/scan", { method: "POST" }),
  runClaude: () => call<RunStatus>("/dash/run/claude", { method: "POST" }),
  saveLadder: (s: string, body: {
    buys: { rating: number; price: number }[];
    five_star: number | null;
  }) =>
    call<StockDetail>(`/dash/ladder/${encodeURIComponent(s)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  saveGrade: (s: string, key: string, grade: string | null) =>
    call<StockDetail>(`/dash/grades/${encodeURIComponent(s)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key, grade }),
    }),
  runGrade: (s: string) => call<RunStatus>(`/dash/run/grade/${encodeURIComponent(s)}`, { method: "POST" }),
  fill: (s: string, pinned: Record<number, number>) =>
    call<{ price: number; step: number; rungs: Record<string, { price: number; pinned: boolean; why: string }> }>(
      `/dash/fill/${encodeURIComponent(s)}`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pinned }) },
    ),
  favorites: () => call<string[]>("/dash/favorites"),
  setFavorite: (s: string, on: boolean) =>
    call<string[]>(`/dash/favorites/${encodeURIComponent(s)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ on }),
    }),
  saveT0: (s: string, trend: Trend | null) =>
    call<StockDetail>(`/dash/t0/${encodeURIComponent(s)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ trend }),
    }),
  saveT1: (s: string, trend: Trend | null) =>
    call<StockDetail>(`/dash/t1/${encodeURIComponent(s)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ trend }),
    }),
  saveSell: (s: string, price: number | null) =>
    call<StockDetail>(`/dash/sell/${encodeURIComponent(s)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ price }),
    }),
  undoLadder: (s: string) =>
    call<StockDetail>(`/dash/ladder/${encodeURIComponent(s)}/undo`, { method: "POST" }),
};

/** Distance to the closest line (5★, any rung, sell), absolute %, smaller = closer. */
export function closeness(r: WatchRow): number {
  return r.near_pct == null ? Infinity : Math.abs(r.near_pct);
}

export const money = (n: number | null | undefined) =>
  n == null ? "—" : n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export const pct = (n: number | null | undefined, signed = true) =>
  n == null ? "—" : `${signed && n > 0 ? "+" : ""}${n.toFixed(2)}%`;

/** Daily bars rolled up into weekly ones (Mon-Fri), for the W view. */
export function toWeekly(bars: Bar[]): Bar[] {
  const out: Bar[] = [];
  let key = -1;
  for (const b of bars) {
    const d = new Date(b.time * 1000);
    // Monday of this bar's week, as a day number, groups the week.
    const monday = Math.floor(b.time / 86400) - ((d.getUTCDay() + 6) % 7);
    const last = out[out.length - 1];
    if (monday !== key || !last) {
      out.push({ ...b });
      key = monday;
    } else {
      last.high = Math.max(last.high, b.high);
      last.low = Math.min(last.low, b.low);
      last.close = b.close;
      last.volume += b.volume;
    }
  }
  return out;
}
