// Pure helpers for the Walk-forward page. No imports: the tests load this file directly.
export type Settings = Record<string, number | string>;
export type SweepPoint = { settings: Settings; sharpe: number | null };
export type Fold = {
  index: number;
  train_start: string;
  train_end: string;
  purge_start: string | null;
  purge_end: string | null;
  test_start: string;
  test_end: string;
  chosen: Settings;
  is_sharpe: number | null;
  oos_sharpe: number | null;
  oos_benchmark_sharpe: number | null;
  oos_return_pct: number | null;
  trades: number;
  regime: string;
  chosen_reason?: string;
  sweep?: SweepPoint[];
};
export type Run = {
  id: string;
  created_utc: string;
  synthetic: boolean;
  label: string;
  strategy: string;
  group: string;
  scheme: string;
  window: Record<string, number>;
  costs: Record<string, number>;
  protected_from: string;
  axes: string[];
  folds: Fold[];
  efficiency: number | null;
  efficiency_folds?: number;
  regimes: {
    regime: string;
    folds: number;
    oos_sharpe_mean: number | null;
    sessions: number;
  }[];
};
export type Listing = {
  runs: {
    id: string;
    created_utc: string;
    synthetic: boolean;
    label: string;
    strategy: string;
    scheme: string;
    folds: number;
    efficiency: number | null;
  }[];
  sweeps: {
    time: string;
    name: string;
    verdict: string;
    spec: Record<string, any>;
    axes: string[];
    sweep: SweepPoint[];
    chosen_sharpe: number | null;
  }[];
  missing_sweeps: number;
  corrupt?: number;
};

const DAY = 86400000;
export const dayNum = (d: string) => Date.parse(d + "T00:00:00Z") / DAY;

// Fold rows with train/purge/test spans as percentages of one shared date axis.
// End dates are inclusive, so each span covers its last session's whole day.
export function timeline(folds: Fold[]) {
  if (!folds.length) return null;
  const all = folds.flatMap((f) => [f.train_start, f.test_end]);
  const min = all.reduce((a, b) => (b < a ? b : a));
  const max = all.reduce((a, b) => (b > a ? b : a));
  const origin = dayNum(min),
    total = dayNum(max) - origin + 1;
  const box = (kind: string, start: string, end: string) => ({
    kind,
    start,
    end,
    left: ((dayNum(start) - origin) / total) * 100,
    width: ((dayNum(end) - dayNum(start) + 1) / total) * 100,
  });
  return {
    min,
    max,
    ticks: ticks(min, max),
    rows: folds.map((f) => ({
      index: f.index,
      spans: [
        box("train", f.train_start, f.train_end),
        ...(f.purge_start && f.purge_end
          ? [box("purge", f.purge_start, f.purge_end)]
          : []),
        box("test", f.test_start, f.test_end),
      ],
    })),
  };
}
// Year ticks; quarter ticks when fewer than three years are in range.
export function ticks(min: string, max: string) {
  const origin = dayNum(min),
    last = dayNum(max),
    total = last - origin + 1;
  const make = (months: string[]) => {
    const out: { label: string; pos: number }[] = [];
    for (let y = +min.slice(0, 4); y <= +max.slice(0, 4); y++)
      for (const m of months) {
        const d = `${y}-${m}-01`,
          n = dayNum(d);
        if (n >= origin && n <= last)
          out.push({
            label: months.length === 1 ? String(y) : d.slice(0, 7),
            pos: ((n - origin) / total) * 100,
          });
      }
    return out;
  };
  const years = make(["01"]);
  return years.length >= 3 ? years : make(["01", "04", "07", "10"]);
}

const order = (a: number | string, b: number | string) =>
  typeof a === "number" && typeof b === "number"
    ? a - b
    : String(a).localeCompare(String(b));
export function axisValues(sweep: SweepPoint[], axis: string) {
  const seen = new Map<string, number | string>();
  for (const p of sweep)
    if (axis in p.settings) seen.set(String(p.settings[axis]), p.settings[axis]);
  return [...seen.values()].sort(order);
}
export const sweepSharpe = (sweep: SweepPoint[], at: Settings) =>
  sweep.find((p) => Object.keys(at).every((k) => p.settings[k] === at[k]))
    ?.sharpe ?? null;
export const maxAbs = (sweep: SweepPoint[]) =>
  Math.max(0, ...sweep.map((p) => Math.abs(p.sharpe ?? 0))) || 1;

// Heatmap on axes x and y. Every other axis is held at the chosen value (the slice).
// Values on x and y are every value tried anywhere in the sweep; combinations absent
// from the slice, or scored null, are null cells ("not tested"). cells[row][column].
export function heatGrid(
  sweep: SweepPoint[],
  axes: string[],
  x: string,
  y: string | undefined,
  chosen: Settings,
) {
  const held = axes.filter((a) => a !== x && a !== y);
  const slice = sweep.filter((p) => held.every((a) => p.settings[a] === chosen[a]));
  const xs = axisValues(sweep, x),
    ys = y ? axisValues(sweep, y) : [""];
  const cells = ys.map((yv) =>
    xs.map(
      (xv) =>
        slice.find(
          (p) => p.settings[x] === xv && (!y || p.settings[y] === yv),
        )?.sharpe ?? null,
    ),
  );
  const cx = xs.indexOf(chosen[x]),
    cy = y ? ys.indexOf(chosen[y]) : 0;
  return { xs, ys, cells, cx, cy, held: held.map((a) => [a, chosen[a]] as const) };
}

// 4-connected cells reachable from the chosen cell whose Sharpe is at least 80% of
// the chosen Sharpe. Empty when the chosen Sharpe is null or not positive.
export function plateau(
  cells: (number | null)[][],
  cx: number,
  cy: number,
  chosen: number | null,
) {
  const out = new Set<string>();
  if (chosen == null || chosen <= 0 || cx < 0 || cy < 0) return out;
  const floor = chosen * 0.8,
    ok = (x: number, y: number) => (cells[y]?.[x] ?? -Infinity) >= floor;
  const stack: [number, number][] = ok(cx, cy) ? [[cx, cy]] : [];
  while (stack.length) {
    const [x, y] = stack.pop()!;
    if (out.has(x + "," + y)) continue;
    out.add(x + "," + y);
    for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]])
      if (ok(x + dx, y + dy)) stack.push([x + dx, y + dy]);
  }
  return out;
}
// Border segments [x1, y1, x2, y2] in cell-corner units around a set of "x,y" cells.
export function plateauEdges(set: Set<string>) {
  const edges: [number, number, number, number][] = [];
  for (const key of set) {
    const [x, y] = key.split(",").map(Number);
    if (!set.has(x + "," + (y - 1))) edges.push([x, y, x + 1, y]);
    if (!set.has(x + "," + (y + 1))) edges.push([x, y + 1, x + 1, y + 1]);
    if (!set.has(x - 1 + "," + y)) edges.push([x, y, x, y + 1]);
    if (!set.has(x + 1 + "," + y)) edges.push([x + 1, y, x + 1, y + 1]);
  }
  return edges;
}

// Diverging scale centred at 0: neutral panel colour, red below, green above.
const neutral = [33, 38, 46],
  up = [52, 211, 153],
  down = [248, 113, 113];
export function heatColor(s: number, limit: number) {
  const t = Math.max(-1, Math.min(1, s / limit)),
    to = t < 0 ? down : up,
    w = Math.abs(t) * 0.85;
  return (
    "rgb(" + neutral.map((n, i) => Math.round(n + (to[i] - n) * w)).join(",") + ")"
  );
}
export const heatInk = (s: number, limit: number) =>
  Math.abs(s / limit) > 0.55 ? "#0b0d10" : "#e6e9ee";

// Bar from zero to value on a [lo, hi] axis, as fractions from the low end.
export function barSpan(v: number, lo: number, hi: number) {
  const at = (n: number) => (n - lo) / (hi - lo),
    a = at(0),
    b = at(v);
  return { start: Math.min(a, b), size: Math.abs(b - a) };
}
export function sharpeRange(values: (number | null)[]) {
  const nums = values.filter((v): v is number => v != null);
  const lo = Math.min(0, ...nums),
    hi = Math.max(0, ...nums);
  return hi === lo ? { lo: 0, hi: 1 } : { lo, hi };
}
export const scored = (folds: Fold[]) =>
  folds.filter((f) => f.is_sharpe != null || f.oos_sharpe != null).length;

// `used` is the number of folds with both Sharpes finite (absent in older saved runs).
export function efficiencyText(
  efficiency: number | null,
  folds: number,
  used?: number,
) {
  if (efficiency == null)
    return !folds
      ? "No efficiency ratio: there are no folds."
      : used === 0
        ? "No efficiency ratio: no fold has both an in-sample and an out-of-sample Sharpe, so there is nothing to compare."
        : "No efficiency ratio: the mean in-sample Sharpe over comparable folds is zero or negative, so out-of-sample divided by in-sample would not mean anything.";
  const pct = Math.round(efficiency * 100) + "%",
    of =
      used != null && used < folds
        ? ` Computed over the ${used} of ${folds} folds that have both scores.`
        : "";
  return (
    (efficiency < 0
      ? `Efficiency ${efficiency.toFixed(2)}: out-of-sample Sharpe fell below zero while in-sample was positive.`
      : efficiency >= 0.5
        ? `Efficiency ${efficiency.toFixed(2)}: out-of-sample kept ${pct} of the in-sample Sharpe.`
        : `Efficiency ${efficiency.toFixed(2)}: out-of-sample kept only ${pct} of the in-sample Sharpe, a sign of overfitting.`) +
    of
  );
}
