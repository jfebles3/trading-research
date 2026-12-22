// Pure helpers for the Stress tests page. No imports: the tests load this file directly.
export type FanPoint = { step: number; p5: number; p50: number; p95: number };
export type Assumption = { name: string; value: string; kind: "observed" | "assumption" };
export type Scenario = {
  name: string;
  description: string;
  assumptions: Record<string, number | string>;
  p5_return: number;
  p50_return: number;
  p95_return: number;
  p95_drawdown: number;
};
export type Sensitivity = Omit<Scenario, "name" | "description" | "assumptions"> & { block: number };
export type Run = {
  id: string;
  created_utc: string;
  synthetic: boolean;
  label: string;
  source: { kind: string; id: string | null; column?: string; start: string; end: string; observations: number };
  method: string;
  seed: number;
  paths: number;
  block: number;
  horizon: number;
  starting_cash: number;
  assumptions: Assumption[];
  fan: FanPoint[];
  observed: { step: number; equity: number }[] | null;
  observed_note?: string | null;
  drawdowns: { bins: { lo: number; hi: number; count: number }[]; p50: number; p95: number; worst: number };
  scenarios: Scenario[];
  block_sensitivity: Sensitivity[];
  uncertainty: { p5_return_se: number | null; note: string };
};
export type Listing = {
  runs: { id: string; created_utc: string; synthetic: boolean; label: string; paths: number; block: number; horizon: number }[];
  corrupt?: number;
};

// Round bounds out to a tidy step (1, 2, 5 times a power of ten) and list the ticks between them.
export function niceTicks(lo: number, hi: number, count = 5) {
  if (!(hi > lo)) {
    const pad = Math.abs(lo) * 0.05 || 1;
    lo -= pad;
    hi += pad;
  }
  const raw = (hi - lo) / count,
    mag = 10 ** Math.floor(Math.log10(raw)),
    step = ([1, 2, 5, 10].find((m) => m * mag >= raw) ?? 10) * mag,
    first = Math.floor(lo / step + 1e-9) * step,
    last = Math.ceil(hi / step - 1e-9) * step,
    ticks: number[] = [];
  for (let v = first; v <= last + step / 2; v += step) ticks.push(+v.toFixed(10));
  return { lo: first, hi: last, ticks };
}

export const scaler = (d0: number, d1: number, r0: number, r1: number) => (v: number) =>
  r0 + ((v - d0) / (d1 - d0 || 1)) * (r1 - r0);

// Position of each positive value on a log axis from r0 (smallest) to r1 (largest). One value sits at the middle.
export function logPositions(values: number[], r0: number, r1: number) {
  const logs = values.map((v) => Math.log(Math.max(v, 1e-9))),
    lo = Math.min(...logs),
    hi = Math.max(...logs);
  return logs.map((l) => (hi > lo ? r0 + ((l - lo) / (hi - lo)) * (r1 - r0) : (r0 + r1) / 2));
}

// "M x y L x y ..." with a fresh M after every null value, so a gap is not bridged.
export function linePath(points: [number, number | null][]) {
  let out = "",
    pen = false;
  for (const [x, y] of points) {
    if (y == null || !Number.isFinite(y)) pen = false;
    else {
      out += (pen ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1);
      pen = true;
    }
  }
  return out;
}

export type Box = { width: number; height: number; left: number; right: number; top: number; bottom: number };

// Fan chart geometry. The y domain covers the 5th to 95th band and the observed path.
export function fanGeometry(fan: FanPoint[], observed: { step: number; equity: number }[] | null, box: Box) {
  const lows = [...fan.map((p) => p.p5), ...(observed ?? []).map((p) => p.equity)],
    highs = [...fan.map((p) => p.p95), ...(observed ?? []).map((p) => p.equity)],
    y = niceTicks(Math.min(...lows), Math.max(...highs)),
    last = fan[fan.length - 1].step,
    x = niceTicks(0, last, 6),
    sx = scaler(0, last, box.left, box.width - box.right),
    sy = scaler(y.lo, y.hi, box.height - box.bottom, box.top),
    top = fan.map((p) => [sx(p.step), sy(p.p95)] as [number, number]),
    bottom = fan.map((p) => [sx(p.step), sy(p.p5)] as [number, number]);
  return {
    sx,
    sy,
    y,
    xTicks: x.ticks.filter((t) => t <= last),
    band:
      "M" + [...top, ...bottom.reverse()].map(([a, b]) => a.toFixed(1) + " " + b.toFixed(1)).join("L") + "Z",
    median: linePath(fan.map((p) => [sx(p.step), sy(p.p50)])),
    observed: linePath((observed ?? []).map((p) => [sx(p.step), sy(p.equity)])),
  };
}

// Histogram bars as fractions of the tallest bin, plus p50/p95 markers as positions on the same axis (0 to 1).
export function histogram(bins: { lo: number; hi: number; count: number }[], marks: [string, number][]) {
  const lo = bins[0]?.lo ?? 0,
    hi = bins[bins.length - 1]?.hi ?? 1,
    max = Math.max(1, ...bins.map((b) => b.count)),
    total = bins.reduce((a, b) => a + b.count, 0),
    at = (v: number) => (hi > lo ? Math.min(1, Math.max(0, (v - lo) / (hi - lo))) : 0);
  return {
    lo,
    hi,
    max,
    total,
    bars: bins.map((b) => ({ ...b, left: at(b.lo), width: at(b.hi) - at(b.lo), height: b.count / max })),
    marks: marks.map(([label, value]) => ({ label, value, pos: at(value) })),
  };
}

// Scenario rows with the change in the median against Base, and a shared return axis.
export function scenarioRows(scenarios: Scenario[]) {
  const base = scenarios[0],
    axis = niceTicks(Math.min(0, ...scenarios.map((s) => s.p5_return)), Math.max(0, ...scenarios.map((s) => s.p95_return)), 4);
  return {
    axis,
    rows: scenarios.map((s) => ({
      ...s,
      median_vs_base: base ? s.p50_return - base.p50_return : 0,
      drawdown_vs_base: base ? s.p95_drawdown - base.p95_drawdown : 0,
    })),
  };
}

export const assumptionGroups = (list: Assumption[]) => ({
  observed: list.filter((a) => a.kind === "observed"),
  assumed: list.filter((a) => a.kind !== "observed"),
});

export const percent = (v: number | null, digits = 1) =>
  v == null ? "n/a" : (v > 0 ? "+" : "") + v.toFixed(digits) + "%";

// How much history sits behind the paths, in plain words.
export function sampleNote(run: Pick<Run, "source" | "horizon" | "paths" | "block">) {
  const n = run.source.observations,
    years = (n / 252).toFixed(1),
    lead = `${n} daily returns (about ${years} years) feed ${run.paths} paths of ${run.horizon} sessions.`;
  if (n < run.horizon * 2)
    return lead + " Fewer than two horizons of history: paths reuse the same sessions heavily, so treat the ranges as rough.";
  if (n < run.block * 20)
    return lead + " Blocks are long for this much history, so few independent blocks exist.";
  return lead + " Paths are shuffled copies of this one history and cannot show events it never contained.";
}

// Nudge label positions apart so none sit closer than `gap`, keeping their order. Returns the new positions.
export function declutter(ys: number[], gap: number) {
  const order = ys.map((y, i) => i).sort((a, b) => ys[a] - ys[b]),
    out = [...ys];
  for (let k = 1; k < order.length; k++)
    out[order[k]] = Math.max(out[order[k]], out[order[k - 1]] + gap);
  return out;
}
