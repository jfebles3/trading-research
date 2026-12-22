// Pure helpers for the Checkpoints page. No imports: the tests load this file directly.
export type Status = "pending" | "failed" | "passed";
export type Comparison = {
  name: string;
  kind: "benchmark" | "control";
  return_pct: number;
  lead_pp: number;
  ahead: boolean;
};
export type Strategy = {
  name: string;
  status: Status;
  trades: number;
  minimum: number;
  control: string | null;
  return_pct: number | null;
  lead_pp: number | null;
  paused: boolean;
  comparisons: Comparison[];
  warnings: string[];
  reasons: string[];
  saved_result: string | null;
};
export type Curve = { date: string; [series: string]: number | string };
export type Checkpoint = {
  id: string;
  label?: string;
  kind: string;
  synthetic: boolean;
  frozen: boolean;
  universe: string;
  rule_hash: string;
  engine: string | null;
  registered: string | null;
  window: { start: string | null; end: string | null; sessions: number; done: number; closed: boolean };
  as_of: string | null;
  stale: boolean;
  sessions_behind: number;
  status: Status;
  reason: string;
  benchmarks: string[];
  strategies: Strategy[];
  curve: Curve[];
  criteria: string;
};
export type Listing = {
  real: Checkpoint[];
  synthetic: { id: string; label: string; items: Checkpoint[] }[];
};

// Status is always shown as a word and a symbol, never colour alone.
export const statusInfo: Record<Status, { word: string; symbol: string }> = {
  passed: { word: "Passed", symbol: "✓" },
  failed: { word: "Failed", symbol: "✕" },
  pending: { word: "Pending", symbol: "…" },
};

export const ratio = (done: number, total: number) =>
  total > 0 ? Math.max(0, Math.min(1, done / total)) : 0;

export const board = (items: { status: Status }[]) => ({
  passed: items.filter((i) => i.status === "passed").length,
  failed: items.filter((i) => i.status === "failed").length,
  pending: items.filter((i) => i.status === "pending").length,
});

export const shortHash = (hash: string) => hash.slice(0, 12);

export const label = (c: Checkpoint) =>
  c.label ?? `${c.universe} · ${c.id.slice(0, 8)}`;

export const sessionsText = (c: Checkpoint) =>
  `${c.window.done} of ${c.window.sessions} sessions`;
export const tradesText = (s: Strategy) =>
  `${s.trades} of ${s.minimum} independent trades`;

// A trial is only ever called passed or failed by the saved evaluation, never by this page.
export const verdictNote = (c: Checkpoint) =>
  c.status === "pending"
    ? c.window.done === 0
      ? "Nothing has matured yet."
      : "Progress only. Not a verdict."
    : c.status === "passed"
      ? "Frozen window complete and every criterion met."
      : "Frozen window complete. At least one criterion failed.";

const day = (s: string) => Date.parse(s + "T00:00:00Z");
const fmt = (n: number) => +n.toFixed(1);

export type Geometry = {
  series: { name: string; points: string; last: number }[];
  x0: number | null;
  x1: number | null;
  endBeyond: boolean;
  min: number;
  max: number;
  zeroY: number;
  ticks: { y: number; label: string }[];
  first: string;
  last: string;
} | null;

// Map a curve and its frozen window to SVG coordinates. Time is calendar-linear so the window start and
// end sit where they fall; an end date after the data is flagged, not clipped.
export function geometry(
  c: Checkpoint,
  width: number,
  height: number,
  pad = { left: 52, right: 12, top: 14, bottom: 26 },
): Geometry {
  const rows = c.curve;
  if (!rows.length) return null;
  const names = Object.keys(rows[0]).filter((k) => k !== "date");
  const dates = rows.map((r) => day(r.date));
  const from = Math.min(dates[0], c.window.start ? day(c.window.start) : Infinity);
  const dataEnd = dates[dates.length - 1];
  const to = Math.max(dataEnd, c.window.end ? day(c.window.end) : dataEnd);
  const values = rows.flatMap((r) => names.map((n) => r[n] as number));
  let min = Math.min(0, ...values),
    max = Math.max(0, ...values);
  if (max === min) max = min + 1;
  const w = width - pad.left - pad.right,
    h = height - pad.top - pad.bottom;
  const x = (t: number) => fmt(pad.left + (to === from ? 0 : ((t - from) / (to - from)) * w));
  const y = (v: number) => fmt(pad.top + (1 - (v - min) / (max - min)) * h);
  const step = (max - min) / 4;
  return {
    series: names.map((name) => ({
      name,
      points: rows.map((r, i) => `${x(dates[i])},${y(r[name] as number)}`).join(" "),
      last: rows[rows.length - 1][name] as number,
    })),
    x0: c.window.start ? x(day(c.window.start)) : null,
    x1: c.window.end ? x(day(c.window.end)) : null,
    endBeyond: !!c.window.end && day(c.window.end) > dataEnd,
    min,
    max,
    zeroY: y(0),
    ticks: [0, 1, 2, 3, 4].map((i) => ({ y: y(min + step * i), label: (min + step * i).toFixed(1) + "%" })),
    first: rows[0].date,
    last: rows[rows.length - 1].date,
  };
}
