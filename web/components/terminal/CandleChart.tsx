"use client";

/**
 * Candles + volume with your ladder drawn as price lines.
 *
 * lightweight-charts draws on a <canvas> and manages its own state, so
 * React only owns the container div. The chart is created once and its
 * data/lines are swapped when the props change, instead of rebuilding.
 */

import { useEffect, useRef } from "react";
import {
  CandlestickSeries,
  ColorType,
  createChart,
  createSeriesMarkers,
  HistogramSeries,
  LineSeries,
  LineStyle,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import { trendAt, type Bar, type Trend } from "@/lib/dash";

export interface ChartLine {
  price: number;
  title: string;
  color: string;
  dashed?: boolean;
  /** Set on lines you can drag (rungs, 5-star); passed back to onDrag. */
  id?: string;
  /** Sloped instead of flat; not draggable (redraw it instead). */
  trend?: Trend | null;
  /** Show the tag mid-chart at this fraction of the width instead of on the price axis. */
  tagAt?: number;
}

/** Where a click lands, snapped to a nearby candle low when close to one. */
export interface Pick {
  time: number;
  price: number;
}

// A click within this much of a candle low (that bar or 2 either side)
// snaps to the low, so trendlines sit exactly on the wicks.
const SNAP_PCT = 0.03;

// Rungs are grabbed by their labels only: the name tag ("R2", "5-star") or
// the price box beside it on the axis. The line body stays free.
// Height of one axis label at font size 11 (measured on the canvas); overlapping labels stack this far apart.
const LABEL_PX = 16;
const TAG_PX = 60;

// Zoom controls: the wheel zooms time, Ctrl+wheel zooms prices (handled
// below), dragging the time axis stretches time. Dragging the price axis is
// off: its labels are rung handles, and a miss there used to squash the chart.
const SCALE = {
  mouseWheel: true,
  pinch: true,
  axisPressedMouseMove: { time: true, price: false },
  axisDoubleClickReset: { time: true, price: true },
};

// How close (px) the pointer must be to the 5-star line to grab it.
const LINE_GRAB_PX = 8;   // covers its mid-chart tag too

// How close (px) the pointer must be to grab an end dot of T1.
const DOT_PX = 9;

/** Time of the candle closest to t (dots sit on a real candle in D or W view). */
function nearestBar(list: Bar[], t: number) {
  let best = list[0]?.time ?? t;
  for (const b of list) if (Math.abs(b.time - t) < Math.abs(best - t)) best = b.time;
  return best;
}

const UP = "#26a69a";
const DOWN = "#f6465d";

export interface Average {
  key: string;
  /** Length in candles (the caller converts days to weeks in W view). */
  period: number;
  color: string;
}

export default function CandleChart({ bars, lines, onDrag, rangeDays = 182, onPick, pickHigh = false, preview, onTrendMove, priceColor = "#a3e635", showPrice = true, averages = [] }: {
  bars: Bar[];
  /** Today's price line and its mid-chart tag. */
  showPrice?: boolean;
  /** Simple moving averages of the close to draw. */
  averages?: Average[];
  /** Color of today's price line and tag (set by how close to a buy). */
  priceColor?: string;
  /** Dragging an end dot of a movable trendline (id "t1" or "t0") reports the new line. */
  onTrendMove?: (id: string, tr: Trend) => void;
  /** Picks snap to candle highs instead of lows (drawing T0, a sell line). */
  pickHigh?: boolean;
  /** Set while drawing a trendline: each chart click reports a point. */
  onPick?: (p: Pick) => void;
  /** First point of a trendline being drawn, marked on the chart. */
  preview?: Pick | null;
  /** How many calendar days to show; the rest is a scroll away. */
  rangeDays?: number;
  lines: ChartLine[];
  onDrag?: (id: string, price: number) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const candles = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volume = useRef<ISeriesApi<"Histogram"> | null>(null);
  const drawn = useRef<IPriceLine[]>([]);
  const linesRef = useRef<ChartLine[]>(lines);
  const onDragRef = useRef(onDrag);
  onDragRef.current = onDrag;
  const onPickRef = useRef(onPick);
  onPickRef.current = onPick;
  const barsRef = useRef<Bar[]>(bars);
  barsRef.current = bars;
  const sloped = useRef<ISeriesApi<"Line">[]>([]);
  const priceTag = useRef<HTMLDivElement>(null);
  const floatTag = useRef<HTMLDivElement>(null);   // a line's tag shown mid-chart (5-star)
  const onTrendMoveRef = useRef(onTrendMove);
  onTrendMoveRef.current = onTrendMove;
  const pickHighRef = useRef(pickHigh);
  pickHighRef.current = pickHigh;
  /** The movable trendlines (T1, T0) as drawn now, for grabbing their end dots. */
  const trendRefs = useRef<Record<string, Trend>>({});
  /** Their chart series, so a dot drag can move a line without a redraw. */
  const trendSeries = useRef<Record<string, { main: ISeriesApi<"Line">; ext?: ISeriesApi<"Line">; future: number[]; dots?: ISeriesApi<"Line"> }>>({});

  // Create the chart once.
  useEffect(() => {
    if (!box.current) return;
    const c = createChart(box.current, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "#0e1117" },
        textColor: "#8b949e",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "#1b2029" },
        horzLines: { color: "#1b2029" },
      },
      rightPriceScale: { borderColor: "#262c36" },
      timeScale: { borderColor: "#262c36", rightOffset: 4 },
      crosshair: { mode: 0 },
      handleScale: SCALE,
    });
    candles.current = c.addSeries(CandlestickSeries, {
      upColor: UP,
      downColor: DOWN,
      borderVisible: false,
      wickUpColor: UP,
      wickDownColor: DOWN,
      // Today's price: bright lime, a color no rung or sell line uses.
      priceLineColor: "#a3e635",
      priceLineWidth: 2,
      priceLineStyle: LineStyle.Dashed,
      // Its price tag sits mid-chart on the line instead (see priceTag
      // below), so the right edge is left to the rung tags.
      lastValueVisible: false,
    });
    // Volume shares the chart but gets its own invisible scale squeezed
    // into the bottom fifth, the way Webull stacks it under the candles.
    volume.current = c.addSeries(HistogramSeries, {
      priceScaleId: "",
      priceFormat: { type: "volume" },
      lastValueVisible: false,
      priceLineVisible: false,
    });
    volume.current.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    chart.current = c;

    return () => {
      c.remove();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    if (!candles.current || !volume.current) return;
    candles.current.setData(
      bars.map((b) => ({ time: b.time as UTCTimestamp, open: b.open, high: b.high, low: b.low, close: b.close })),
    );
    volume.current.setData(
      bars.map((b) => ({
        time: b.time as UTCTimestamp,
        value: b.volume,
        color: b.close >= b.open ? "rgba(38,166,154,0.35)" : "rgba(246,70,93,0.35)",
      })),
    );
    // Zoom to the chosen range; scroll/zoom reveals the rest. Prices fit
    // the view again (undoing any Ctrl+wheel slide from the last stock).
    candles.current.priceScale().setAutoScale(true);
    const n = bars.length;
    if (!n) return;
    const from = bars[n - 1].time - rangeDays * 86400;
    const first = bars.findIndex((b) => b.time >= from);
    if (first > 0) chart.current?.timeScale().setVisibleLogicalRange({ from: first, to: n + 3 });
    else chart.current?.timeScale().fitContent();
  }, [bars, rangeDays]);

  useEffect(() => {
    const s = candles.current;
    if (!s) return;
    linesRef.current = lines;
    drawn.current.forEach((l) => s.removePriceLine(l));
    // Sloped lines are their own little line series from the first point
    // to the last candle; the series' last-value label sits on the axis.
    sloped.current.forEach((x) => chart.current?.removeSeries(x));
    sloped.current = [];
    const list = barsRef.current;
    const endT = list.length ? list[list.length - 1].time : 0;
    const startOf = (t: number) => list.find((b) => b.time >= t)?.time ?? t;
    const isMovable = (id?: string) => id === "t1" || id === "t0";
    const movable = lines.filter((l) => isMovable(l.id) && l.trend);
    trendRefs.current = Object.fromEntries(movable.map((l) => [l.id!, l.trend!]));
    const segs: { tr: Trend; color: string; title: string; mid?: string }[] = lines
      .filter((l) => l.trend)
      .map((l) => ({ tr: l.trend!, color: l.color, title: l.title, mid: isMovable(l.id) ? l.id : undefined }));
    trendSeries.current = {};
    if (preview) segs.push({ tr: { t1: preview.time, p1: preview.price, t2: preview.time, p2: preview.price }, color: "#e3b341", title: "" });
    segs.forEach(({ tr, color, title, mid }) => {
      if (!chart.current || !endT) return;
      const a = startOf(Math.min(tr.t1, tr.t2));
      const pts = a >= endT ? [{ t: a }] : [{ t: a }, { t: endT }];
      const ser = chart.current.addSeries(LineSeries, {
        color,
        lineWidth: 2,
        lineStyle: LineStyle.LargeDashed,   // wide dashes stay visible on a slope
        title,
        priceLineVisible: false,
        lastValueVisible: !!title,
        crosshairMarkerVisible: false,
        pointMarkersVisible: pts.length === 1,
        pointMarkersRadius: 4,
      });
      ser.setData(pts.map((p) => ({
        time: p.t as UTCTimestamp,
        value: trendAt(tr, p.t),
      })));
      sloped.current.push(ser);
      if (mid) trendSeries.current[mid] = { main: ser, future: [] };
      // Project it forward about 3 months, without a label, so
      // the price tag stays on today's value. Future times step like the
      // candles (weekdays for daily bars, weeks for weekly).
      if (pts.length < 2 || !title) return;
      const weekly = list.length > 1 && endT - list[list.length - 2].time >= 5 * 86400;
      const future: number[] = [endT];
      for (let t = endT; future.length <= (weekly ? 13 : 63); ) {
        t += (weekly ? 7 : 1) * 86400;
        const dow = new Date(t * 1000).getUTCDay();
        if (!weekly && (dow === 0 || dow === 6)) continue;
        future.push(t);
      }
      const ext = chart.current.addSeries(LineSeries, {
        color,
        lineWidth: 2,                       // same dashes as the drawn part
        lineStyle: LineStyle.LargeDashed,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      ext.setData(future.map((t) => ({ time: t as UTCTimestamp, value: trendAt(tr, t) })));
      sloped.current.push(ext);
      if (mid && trendSeries.current[mid]) Object.assign(trendSeries.current[mid], { ext, future });
    });
    // End dots on T1 / T0: grab one to move that end of the line.
    for (const m of movable) {
      if (!chart.current || !endT) break;
      const tr = m.trend!;
      const dots = chart.current.addSeries(LineSeries, {
        color: m.color,
        lineVisible: false,
        pointMarkersVisible: true,
        pointMarkersRadius: 4,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      const ts = [...new Set([nearestBar(list, tr.t1), nearestBar(list, tr.t2)])].sort((a, b) => a - b);
      dots.setData(ts.map((t) => ({ time: t as UTCTimestamp, value: trendAt(tr, t) })));
      sloped.current.push(dots);
      const g = trendSeries.current[m.id!];
      if (g) g.dots = dots;
    }
    drawn.current = lines.filter((l) => !l.trend).map((l) =>
      s.createPriceLine({
        price: l.price,
        color: l.color,
        lineWidth: 2,
        lineStyle: l.dashed === false ? LineStyle.Solid : LineStyle.Dashed,
        axisLabelVisible: l.tagAt == null,
        title: l.tagAt == null ? l.title : "",
      }),
    );
    linesRef.current = lines.filter((l) => !l.trend);
  }, [lines, preview, bars]);

  // Dragging a line. The chart library has no built-in drag for price
  // lines, so this listens on the container: grab a line within a few pixels,
  // move it with the pointer (straight on the canvas, no React re-render per
  // move), and report the final price once on release. While dragging, the
  // chart's own scroll/zoom is switched off so it doesn't pan underneath.
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    // offset: how far below its line the grabbed tag was drawn (stacked
    // labels), so the line moves with the pointer instead of jumping to it.
    let dragging: { index: number; id: string; price: number; offset: number } | null = null;

    const yOf = (e: PointerEvent) => e.clientY - el.getBoundingClientRect().top;
    const onAxis = (e: PointerEvent) =>
      e.clientX - el.getBoundingClientRect().left > (chart.current?.timeScale().width() ?? Infinity);
    const onLabels = (e: PointerEvent) => {
      const x = e.clientX - el.getBoundingClientRect().left;
      const pane = chart.current?.timeScale().width() ?? Infinity;
      return x > pane - TAG_PX;
    };
    /** Index of the closest draggable line within reach, or -1. */
    // Where each axis label is actually drawn. Labels closer than one label
    // height get pushed apart by the chart (top to bottom), so a tag can sit
    // well below its own line; grabbing follows the tag, not the line.
    const labelYs = () => {
      const s = candles.current;
      const out: { i: number; y: number }[] = [];
      if (!s) return out;
      // (today's price tag is mid-chart, not on the axis, so it never stacks)
      linesRef.current.forEach((l, i) => {
        if (l.tagAt != null) return;           // its tag is mid-chart, not on the axis
        const shown = drawn.current[i]?.options().price ?? l.price;
        const y = s.priceToCoordinate(shown);
        if (y != null) out.push({ i, y });
      });
      out.sort((a, b) => a.y - b.y || a.i - b.i);             // ties keep draw order
      for (let k = 1; k < out.length; k++)
        if (out[k].y < out[k - 1].y + LABEL_PX) out[k].y = out[k - 1].y + LABEL_PX;
      return out;
    };
    const hit = (e: PointerEvent) => {
      // Only the labels on the right grab; the line itself stays free so
      // clicking and panning the chart never moves a rung.
      if (!candles.current) return -1;
      const y = yOf(e);
      // The 5-star is the exception: its line grabs too, anywhere along it.
      if (!onLabels(e)) {
        const i = linesRef.current.findIndex((l) => l.id === "5");
        if (i < 0) return -1;
        const shown = drawn.current[i]?.options().price ?? linesRef.current[i].price;
        const ly = candles.current.priceToCoordinate(shown);
        return ly != null && Math.abs(ly - y) <= LINE_GRAB_PX ? i : -1;
      }
      let best = -1;
      let bestDist = Infinity;
      for (const { i, y: ly } of labelYs()) {
        if (i < 0 || !linesRef.current[i]?.id) continue;
        const d = Math.abs(ly - y);
        if (d <= LABEL_PX / 2 + 1 && d < bestDist) {
          best = i;
          bestDist = d;
        }
      }
      return best;
    };

    // Trendline drawing: a press and release in about the same spot is a
    // click; it reports its point, snapped to a nearby candle low. Done here
    // rather than with the chart's own click event, which can drop a click.
    let press: { x: number; y: number } | null = null;
    /** The chart point under (x, y), snapped to a nearby candle low unless `free`. */
    const pointAt = (x: number, y: number, free = false, high = false): Pick | null => {
      const c = chart.current, s = candles.current, list = barsRef.current;
      if (!c || !s || !list.length) return null;
      const logical = c.timeScale().coordinateToLogical(x);
      const price = s.coordinateToPrice(y);
      if (logical == null || price == null) return null;
      const i = Math.max(0, Math.min(list.length - 1, Math.round(logical)));
      const at = (b: Bar) => (high ? b.high : b.low);
      let best = list[i];
      for (let j = Math.max(0, i - 2); j <= Math.min(list.length - 1, i + 2); j++)
        if (Math.abs(at(list[j]) - price) < Math.abs(at(best) - price)) best = list[j];
      return !free && Math.abs(at(best) - price) / price <= SNAP_PCT
        ? { time: best.time, price: at(best) }
        : { time: list[i].time, price: Math.round(price * 100) / 100 };
    };
    const pickAt = (x: number, y: number) => {
      const pick = onPickRef.current && pointAt(x, y, false, pickHighRef.current);
      if (pick) onPickRef.current!(pick);
    };

    // Move T1 on the chart directly (no React redraw, so the time axis
    // can't shift under the pointer mid-drag).
    const redrawTrend = (id: string, tr: Trend) => {
      const g = trendSeries.current[id], list = barsRef.current;
      if (!g || !list.length) return;
      const endT = list[list.length - 1].time;
      const a = list.find((b) => b.time >= tr.t1)?.time ?? tr.t1;
      g.main.setData((a >= endT ? [a] : [a, endT]).map((t) => ({ time: t as UTCTimestamp, value: trendAt(tr, t) })));
      g.ext?.setData(g.future.map((t) => ({ time: t as UTCTimestamp, value: trendAt(tr, t) })));
      const ts = [...new Set([nearestBar(list, tr.t1), nearestBar(list, tr.t2)])].sort((x, y) => x - y);
      g.dots?.setData(ts.map((t) => ({ time: t as UTCTimestamp, value: trendAt(tr, t) })));
    };

    // T1's end dots: which one (1 or 2) is under the pointer, if any.
    let dotDrag: { id: string; end: 1 | 2; tr: Trend } | null = null;
    const dotAt = (e: PointerEvent): { id: string; end: 1 | 2 } | null => {
      const c = chart.current, s = candles.current;
      if (!c || !s || !onTrendMoveRef.current) return null;
      const r = el.getBoundingClientRect();
      const x = e.clientX - r.left, y = e.clientY - r.top;
      for (const [id, tr] of Object.entries(trendRefs.current))
        for (const end of [1, 2] as const) {
          const t = nearestBar(barsRef.current, end === 1 ? tr.t1 : tr.t2);
          const dx = c.timeScale().timeToCoordinate(t as UTCTimestamp);
          const dy = s.priceToCoordinate(trendAt(tr, t));
          if (dx != null && dy != null && Math.hypot(dx - x, dy - y) <= DOT_PX) return { id, end };
        }
      return null;
    };

    const down = (e: PointerEvent) => {
      // An end dot of T1: drag it to move that end (the other end stays).
      const dot = !onPickRef.current && !onLabels(e) ? dotAt(e) : null;
      if (dot && trendRefs.current[dot.id]) {
        e.preventDefault();
        e.stopPropagation();
        dotDrag = { ...dot, tr: { ...trendRefs.current[dot.id] } };
        // Hold the view still while the line moves under the pointer.
        const ps = candles.current?.priceScale();
        const vr = ps?.getVisibleRange();
        if (ps && vr) ps.setVisibleRange({ from: vr.from, to: vr.to });
        el.classList.add("rung-grabbing");
        chart.current?.applyOptions({ handleScroll: false, handleScale: false });
        el.setPointerCapture(e.pointerId);
        return;
      }
      // Grabbing the chart body: free the price scale so the drag moves the
      // chart up/down as well as sideways (with auto-fit on, the chart only
      // pans in time). Double-click the price axis, or a new stock, refits it.
      if (!onLabels(e) && !onPickRef.current && !(onDragRef.current && hit(e) >= 0)) {
        const ps = candles.current?.priceScale();
        const r = ps?.getVisibleRange();
        if (ps && r) ps.setVisibleRange({ from: r.from, to: r.to });
        return;
      }
      if (onPickRef.current && !onLabels(e)) {
        const r = el.getBoundingClientRect();
        press = { x: e.clientX - r.left, y: e.clientY - r.top };
        return;
      }
      if (!onDragRef.current) return;
      const i = hit(e);
      if (i < 0) return;
      e.preventDefault();
      e.stopPropagation();
      const l = linesRef.current[i];
      const lineY = candles.current?.priceToCoordinate(l.price) ?? yOf(e);
      dragging = { index: i, id: l.id!, price: l.price, offset: yOf(e) - lineY };
      focusOn(i);
      el.classList.add("rung-grabbing");
      chart.current?.applyOptions({ handleScroll: false, handleScale: false });
      el.setPointerCapture(e.pointerId);
    };
    const move = (e: PointerEvent) => {
      const y = yOf(e);
      if (dotDrag) {
        const r = el.getBoundingClientRect();
        const p = pointAt(e.clientX - r.left, y, e.altKey, dotDrag.id === "t0");   // Alt = don't snap
        if (!p) return;
        const d = dotDrag;
        const other = d.end === 1 ? d.tr.t2 : d.tr.t1;
        if (p.time === other) return;                          // needs two different days
        const next = d.end === 1
          ? { ...d.tr, t1: p.time, p1: p.price }
          : { ...d.tr, t2: p.time, p2: p.price };
        // Keep the earlier point first.
        const tr: Trend = next.t1 < next.t2 ? next
          : { t1: next.t2, p1: next.p2, t2: next.t1, p2: next.p1 };
        if (tr.t1 === d.tr.t1 && tr.p1 === d.tr.p1 && tr.t2 === d.tr.t2 && tr.p2 === d.tr.p2) return;
        dotDrag = { id: d.id, end: tr.t1 === p.time ? 1 : 2, tr };
        redrawTrend(d.id, tr);
        return;
      }
      if (!dragging) {
        if (e.currentTarget === window) return;
        // "grab" over a rung or a T1 end dot, so it reads differently from
        // the axis's own up-down stretch cursor.
        el.classList.toggle("rung-grab",
          (!!onDragRef.current && hit(e) >= 0) || (!onPickRef.current && !!dotAt(e)));
        return;
      }
      const p = candles.current?.coordinateToPrice(y - dragging.offset);
      if (p == null) return;
      dragging.price = Math.round(p * 100) / 100;
      drawn.current[dragging.index]?.applyOptions({ price: dragging.price });
    };
    const up = (e: PointerEvent) => {
      if (dotDrag) {
        const d = dotDrag;
        dotDrag = null;
        el.classList.remove("rung-grabbing");
        chart.current?.applyOptions({ handleScroll: true, handleScale: SCALE });
        if (el.hasPointerCapture(e.pointerId)) el.releasePointerCapture(e.pointerId);
        onTrendMoveRef.current?.(d.id, d.tr);
        return;
      }
      if (press) {
        const r = el.getBoundingClientRect();
        const x = e.clientX - r.left, y = e.clientY - r.top;
        const p = press;
        press = null;
        if (Math.hypot(x - p.x, y - p.y) <= 5) pickAt(x, y);
        return;
      }
      if (!dragging) return;
      const d = dragging;
      dragging = null;
      focusOn(null);
      el.classList.remove("rung-grabbing");
      chart.current?.applyOptions({ handleScroll: true, handleScale: SCALE });
      if (el.hasPointerCapture(e.pointerId)) el.releasePointerCapture(e.pointerId);
      onDragRef.current?.(d.id, d.price);
    };
    // The release is watched on the whole window: over the price axis the
    // chart's own layers can swallow it, and the drop must always land.
    // The browser can cancel a drag partway (focus change, a screenshot
    // tool, the pointer leaving the window). Keep where the line was left,
    // as a draft, rather than leaving it drawn somewhere the page doesn't know.
    // While a line is dragged, hide the others (rungs, sell, cost, T1) so
    // the candles show; the 5-star and today's price stay as references.
    const focusOn = (keep: number | null) => {
      linesRef.current.forEach((l, j) => {
        const show = keep == null || j === keep || l.id === "5";
        drawn.current[j]?.applyOptions({ lineVisible: show, axisLabelVisible: show && l.tagAt == null });
      });
      const ft = floatTag.current;
      if (ft) ft.style.visibility = "";
      sloped.current.forEach((x) => x.applyOptions({ visible: keep == null }));
    };

    const cancel = () => {
      if (dotDrag) {
        const d = dotDrag;                   // keep where it was left, as a draft
        dotDrag = null;
        el.classList.remove("rung-grabbing");
        chart.current?.applyOptions({ handleScroll: true, handleScale: SCALE });
        onTrendMoveRef.current?.(d.id, d.tr);
      }
      if (!dragging) return;
      const d = dragging;
      dragging = null;
      focusOn(null);
      el.classList.remove("rung-grabbing");
      chart.current?.applyOptions({ handleScroll: true, handleScale: SCALE });
      onDragRef.current?.(d.id, d.price);
    };

    // Ctrl + wheel stretches or squeezes the price axis, like dragging it,
    // centered on the price under the pointer (the plain wheel zooms time).
    // Changing the price range turns auto-fit off; a new stock turns it back on.
    const wheel = (e: WheelEvent) => {
      if (!e.ctrlKey || !candles.current) return;
      e.preventDefault();                 // also stops the browser's page zoom
      e.stopPropagation();
      const ps = candles.current.priceScale();
      const r = ps.getVisibleRange();
      if (!r) return;
      const anchor = candles.current.coordinateToPrice(yOf(e as unknown as PointerEvent)) ?? (r.from + r.to) / 2;
      const factor = e.deltaY > 0 ? 1.1 : 1 / 1.1;      // wheel down = zoom out
      ps.setVisibleRange({
        from: anchor - (anchor - r.from) * factor,
        to: anchor + (r.to - anchor) * factor,
      });
    };
    el.addEventListener("wheel", wheel, { capture: true, passive: false });

    // Capture phase, so a grab on a line wins over the chart's own panning.
    el.addEventListener("pointerdown", down, true);
    el.addEventListener("pointermove", move, true);
    window.addEventListener("pointermove", move, true);
    window.addEventListener("pointerup", up, true);
    window.addEventListener("pointercancel", cancel, true);
    el.addEventListener("lostpointercapture", cancel);
    window.addEventListener("blur", cancel);
    return () => {
      el.removeEventListener("wheel", wheel, { capture: true });
      el.removeEventListener("pointerdown", down, true);
      el.removeEventListener("pointermove", move, true);
      window.removeEventListener("pointermove", move, true);
      window.removeEventListener("pointerup", up, true);
      window.removeEventListener("pointercancel", cancel, true);
      el.removeEventListener("lostpointercapture", cancel);
      window.removeEventListener("blur", cancel);
    };
  }, []);

  useEffect(() => {
    candles.current?.applyOptions({ priceLineColor: priceColor, priceLineVisible: showPrice });
    if (priceTag.current) priceTag.current.style.background = priceColor;
  }, [priceColor, showPrice]);
  const showPriceRef = useRef(showPrice);
  showPriceRef.current = showPrice;

  // Moving averages: plain lines under everything else, no tags, not grabbable.
  const avgSeries = useRef<ISeriesApi<"Line">[]>([]);
  const avgKey = averages.map((a) => `${a.key}:${a.period}:${a.color}`).join(",");
  useEffect(() => {
    const c = chart.current;
    if (!c) return;
    // (a series from a chart that was rebuilt is already gone)
    avgSeries.current.forEach((x) => { try { c.removeSeries(x); } catch {} });
    avgSeries.current = averages.map((a) => {
      const ser = c.addSeries(LineSeries, {
        color: a.color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      const pts: { time: UTCTimestamp; value: number }[] = [];
      let sum = 0;
      bars.forEach((b, i) => {
        sum += b.close;
        if (i >= a.period) sum -= bars[i - a.period].close;
        if (i >= a.period - 1) pts.push({ time: b.time as UTCTimestamp, value: sum / a.period });
      });
      ser.setData(pts);
      return ser;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bars, avgKey]);

  // High / low labels: the highest high and lowest low among the candles
  // in view, marked on those candles. Recomputed as you pan and zoom.
  useEffect(() => {
    const c = chart.current, s = candles.current;
    if (!c || !s) return;
    const markers = createSeriesMarkers(s, []);
    const update = () => {
      const list = barsRef.current;
      const r = c.timeScale().getVisibleLogicalRange();
      if (!list.length || !r) return markers.setMarkers([]);
      const a = Math.max(0, Math.ceil(r.from)), b = Math.min(list.length - 1, Math.floor(r.to));
      if (a > b) return markers.setMarkers([]);
      let hi = list[a], lo = list[a];
      for (let i = a; i <= b; i++) {
        if (list[i].high > hi.high) hi = list[i];
        if (list[i].low < lo.low) lo = list[i];
      }
      markers.setMarkers([
        { time: hi.time as UTCTimestamp, position: "aboveBar" as const, shape: "arrowDown" as const, color: "#c9d1d9", text: hi.high.toFixed(2), size: 0.6 },
        { time: lo.time as UTCTimestamp, position: "belowBar" as const, shape: "arrowUp" as const, color: "#c9d1d9", text: lo.low.toFixed(2), size: 0.6 },
      ].sort((x, y) => x.time - y.time));
    };
    update();
    c.timeScale().subscribeVisibleLogicalRangeChange(update);
    return () => {
      c.timeScale().unsubscribeVisibleLogicalRangeChange(update);
      markers.detach();
    };
  }, [bars]);

  // Today's price tag, centered on the price line. Follows the line every
  // frame (panning and zooming have no single event to hook).
  useEffect(() => {
    let raf = 0;
    const tick = () => {
      const tag = priceTag.current, s = candles.current, c = chart.current;
      const last = barsRef.current[barsRef.current.length - 1];
      const y = last && s ? s.priceToCoordinate(last.close) : null;
      if (tag && c) {
        if (y == null || !showPriceRef.current) tag.style.display = "none";
        else {
          tag.style.display = "";
          tag.style.top = `${y}px`;
          tag.style.left = `${c.timeScale().width() / 2}px`;
          const text = last.close.toFixed(2);
          if (tag.textContent !== text) tag.textContent = text;
        }
      }
      // The 5-star's tag (any line with tagAt), following the line as drawn,
      // so it moves live while you drag it.
      const ft = floatTag.current;
      if (ft && s && c) {
        const i = linesRef.current.findIndex((l) => l.tagAt != null);
        const l = linesRef.current[i];
        const shown = l ? drawn.current[i]?.options().price ?? l.price : null;
        const fy = shown != null ? s.priceToCoordinate(shown) : null;
        if (!l || fy == null) ft.style.display = "none";
        else {
          ft.style.display = "";
          ft.style.top = `${fy}px`;
          ft.style.left = `${c.timeScale().width() * l.tagAt!}px`;
          ft.style.background = l.color;
          const text = `${l.title} ${shown!.toFixed(2)}`;
          if (ft.textContent !== text) ft.textContent = text;
        }
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, []);

  return (
    <div className="relative h-full w-full">
      <div ref={box} className="h-full w-full" />
      <div ref={floatTag}
        className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-1/2 rounded px-1.5 text-[11px] font-semibold leading-4 text-white" />
      <div ref={priceTag}
        style={{ background: priceColor }}
        className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-1/2 rounded px-1.5 text-[11px] font-semibold leading-4 text-[#0e1117]" />
    </div>
  );
}
