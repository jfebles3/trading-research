// Pure helpers for the Gold Desk. No DOM and no charting library, so node can test them.
// Every time here is UTC epoch seconds unless a name says otherwise.

export type Json = Record<string, any>;
export const M5_S = 300;
export const H4_S = 14400;
export const SYNTHETIC_TEXT = "Synthetic data. Not market evidence.";

export function pairedCloses(rows?: [number, number, number][]) {
  if (!rows?.length || rows.some(([t, a, b], i) =>
    !Number.isSafeInteger(t) || t % M5_S !== 0 || (i && t <= rows[i - 1][0]) ||
    !Number.isFinite(a) || !Number.isFinite(b) || a <= 0 || b <= 0)) return [];
  return ([1, 2] as const).map((column) =>
    rows.map((row) => ({ time: row[0], value: row[column] })));
}

export const isoZ = (t: number) => new Date(t * 1000).toISOString().slice(0, 19) + "Z";
export const utcText = (t: number) =>
  new Date(t * 1000).toISOString().slice(0, 16).replace("T", " ") + " UTC";
export const isoText = (iso: string) =>
  iso.slice(0, 16).replace("T", " ") + " UTC";
// Four-hour buckets open at 00, 04, 08, 12, 16 and 20 UTC. A bar is known only at its close.
export const h4Open = (t: number) => Math.floor(t / H4_S) * H4_S;
export const h4Close = (open: number) => open + H4_S;

// ---- sessions -----------------------------------------------------------------------------
// Conventions only: local weekday clocks of three financial centres, not exchange rules. Because
// the zones follow daylight saving, the UTC hours move: London 07-16 UTC in BST and 08-17 in GMT,
// New York 12-21 UTC in EDT and 13-22 in EST, Asia (Tokyo, no DST) 00-08 UTC. Sessions overlap.
export const SESSIONS = [
  { name: "Asia", zone: "Asia/Tokyo", open: [9, 0], close: [17, 0], color: "rgba(128,191,255,0.16)" },
  { name: "London", zone: "Europe/London", open: [8, 0], close: [17, 0], color: "rgba(52,211,153,0.14)" },
  { name: "New York", zone: "America/New_York", open: [8, 0], close: [17, 0], color: "rgba(217,164,65,0.16)" },
] as const;
export const OVERLAP_COLOR = "rgba(192,172,245,0.22)";
export type Interval = { session: string; start: number; end: number };

const formats = new Map<string, Intl.DateTimeFormat>();
// Offset of a zone from UTC in minutes at an instant.
function offsetMinutes(ms: number, zone: string) {
  let f = formats.get(zone);
  if (!f) {
    f = new Intl.DateTimeFormat("en-US", {
      timeZone: zone, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric",
      hour: "numeric", minute: "numeric", second: "numeric",
    });
    formats.set(zone, f);
  }
  const p: Record<string, number> = {};
  for (const x of f.formatToParts(new Date(ms))) if (x.type !== "literal") p[x.type] = Number(x.value);
  return (Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) - Math.floor(ms / 1000) * 1000) / 60000;
}
// UTC epoch seconds of a wall-clock time in a zone. Checks the offset twice so a day that holds a
// clock change still lands right. The session hours never fall inside a change.
export function zonedEpoch(y: number, m: number, d: number, h: number, mi: number, zone: string) {
  const guess = Date.UTC(y, m - 1, d, h, mi);
  const first = guess - offsetMinutes(guess, zone) * 60000;
  return (guess - offsetMinutes(first, zone) * 60000) / 1000;
}
export function sessionIntervals(from: number, to: number): Interval[] {
  const out: Interval[] = [];
  for (const s of SESSIONS) {
    for (let day = Math.floor(from / 86400) - 1; day <= Math.floor(to / 86400) + 1; day++) {
      const date = new Date(day * 86400000);
      if ([0, 6].includes(date.getUTCDay())) continue;
      const [y, m, d] = [date.getUTCFullYear(), date.getUTCMonth() + 1, date.getUTCDate()];
      const start = zonedEpoch(y, m, d, s.open[0], s.open[1], s.zone);
      const end = zonedEpoch(y, m, d, s.close[0], s.close[1], s.zone);
      if (end > from && start < to) out.push({ session: s.name, start, end });
    }
  }
  return out.sort((a, b) => a.start - b.start || a.session.localeCompare(b.session));
}
// Sessions active at each ascending time. Intervals of one session never overlap, so each keeps a pointer.
export function sessionsAt(times: number[], intervals: Interval[]): string[][] {
  const out: string[][] = times.map(() => []);
  for (const s of SESSIONS) {
    const own = intervals.filter((i) => i.session === s.name);
    let j = 0;
    times.forEach((t, k) => {
      while (j < own.length && own[j].end <= t) j++;
      if (j < own.length && own[j].start <= t) out[k].push(s.name);
    });
  }
  return out;
}
export function sessionShading(times: number[]) {
  if (!times.length) return [];
  const active = sessionsAt(times, sessionIntervals(times[0], times[times.length - 1] + M5_S));
  return times.flatMap((time, i) => {
    const names = active[i];
    if (!names.length) return [];
    const color = names.length > 1 ? OVERLAP_COLOR : SESSIONS.find((s) => s.name === names[0])!.color;
    return [{ time, value: 1, color }];
  });
}

// ---- candles and export -------------------------------------------------------------------
export type Row = {
  time: number; open: number; high: number; low: number; close: number;
  ticks: number | null; spread_mean: number | null; spread_max: number | null;
};
export type H4Row = Pick<Row, "time" | "open" | "high" | "low" | "close">;
export const rowsOf = (m5: (number | null)[][]): Row[] =>
  m5.map(([time, open, high, low, close, ticks, spread_mean, spread_max]) => ({
    time, open, high, low, close, ticks, spread_mean, spread_max,
  } as Row));
export const h4RowsOf = (h4: number[][]): H4Row[] =>
  h4.map(([time, open, high, low, close]) => ({ time, open, high, low, close }));
// What the chart receives. The export is built from the same rows.
export const seriesOf = (rows: H4Row[]) =>
  rows.map(({ time, open, high, low, close }) => ({ time, open, high, low, close }));
const cell = (v: number | string | null) => (v == null ? "" : String(v));
export function toCsv(columns: string[], rows: (number | string | null)[][]) {
  return [columns, ...rows.map((r) => r.map(cell))].map((r) => r.join(",")).join("\n") + "\n";
}
export const CANDLE_COLUMNS = ["timestamp_utc", "open", "high", "low", "close", "ticks", "spread_mean", "spread_max"];
export const candlesCsv = (rows: Row[]) =>
  toCsv(CANDLE_COLUMNS, rows.map((r) => [isoZ(r.time), r.open, r.high, r.low, r.close, r.ticks, r.spread_mean, r.spread_max]));
export const h4Csv = (rows: H4Row[]) =>
  toCsv(CANDLE_COLUMNS.slice(0, 5), rows.map((r) => [isoZ(r.time), r.open, r.high, r.low, r.close]));
export function parseCsv(text: string) {
  const [head, ...lines] = text.trimEnd().split("\n").map((l) => l.split(","));
  return lines.map((l) => Object.fromEntries(head.map((k, i) => [k, l[i] === "" ? null : l[i]])));
}
// First time at or after t, else the last. Markers need a time that exists in their series.
export function snapTime(times: number[], t: number) {
  let lo = 0, hi = times.length - 1;
  if (!times.length) return t;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (times[mid] >= t) hi = mid;
    else lo = mid + 1;
  }
  return times[lo];
}
// Start of a "last N days" window measured back from the end of the data. null means everything.
export const windowStart = (end: number, days: number | null) =>
  days == null ? undefined : isoZ(end - days * 86400);

// ---- levels -------------------------------------------------------------------------------
export type Level = { type: "high" | "low"; pivot: number; confirmed: number; price: number };
// A level holds from its confirmed time until the next level of the same side is confirmed.
export function levelSteps(levels: Level[], type: "high" | "low", end: number) {
  const own = levels.filter((l) => l.type === type).sort((a, b) => a.confirmed - b.confirmed);
  const out = own.map((l) => ({ time: l.confirmed, value: l.price }));
  if (out.length && out[out.length - 1].time < end) out.push({ time: end, value: out[out.length - 1].value });
  return out;
}
export type Marker = {
  time: number; position: "aboveBar" | "belowBar" | "inBar"; shape: "arrowUp" | "arrowDown" | "circle" | "square";
  color: string; text: string;
};
// Long labels on the dense five-minute chart overlap, so there they are one letter (the table lists the rest).
export const levelMarkers = (levels: Level[], times: number[], at: "confirmed" | "pivot", long: boolean): Marker[] =>
  levels.map((l) => ({
    time: snapTime(times, l[at]),
    position: l.type === "high" ? "aboveBar" : "belowBar",
    shape: "square",
    color: "#80bfff",
    text: long ? (l.type === "high" ? "H4 high " : "H4 low ") + l.price.toFixed(2) : l.type === "high" ? "H" : "L",
  }));

// ---- trades and costs ---------------------------------------------------------------------
export type Trade = {
  run: string; side: number; reason: string; ambiguous: boolean; entry: number; stop: number; target: number;
  ounces: number; exit: number; commission: number; net: number; r: number;
  first: number; pull: number; second: number; entry_bar: number; exit_bar: number;
};
export type Costs = { spread: number; slip: number; fee: number };
// Variant settings for a run named "Split / Variant". Assumed values from config.json, never observed.
export function runCosts(config: Json, run: string): Costs | null {
  const v = config.variants?.[run.split(" / ").slice(1).join(" / ")];
  return v ? { spread: v.spread, slip: v.slip, fee: v.fee } : null;
}
// Exact parts of the engine's fill model: entry pays half the spread plus slippage, stop-type exits
// pay slippage, targets none. Exit spread is already inside the executable stop and target levels.
export function tradeCosts(t: Trade, c: Costs) {
  const entrySpread = (c.spread / 2) * t.ounces,
    entrySlip = c.slip * t.ounces,
    exitSlip = t.reason === "target" ? 0 : c.slip * t.ounces;
  return { entrySpread, entrySlip, exitSlip, commission: t.commission, total: entrySpread + entrySlip + exitSlip + t.commission };
}
const usd = (v: number) => (v < 0 ? "-$" : "$") + Math.abs(v).toFixed(2);
export function tradeMarkers(trades: Trade[], costs: Costs | null, times: number[]): Marker[] {
  return trades.flatMap((t) => {
    const long = t.side > 0, c = costs && tradeCosts(t, costs);
    const note = c ? ` costs ${usd(c.total)} (assumed)` : "";
    return [
      {
        time: snapTime(times, t.entry_bar), position: long ? "belowBar" : "aboveBar", shape: long ? "arrowUp" : "arrowDown",
        color: long ? "#34d399" : "#f87171", text: `${long ? "Long" : "Short"} ${t.entry.toFixed(2)}${c ? ` entry ${usd(c.entrySpread + c.entrySlip)}` : ""}`,
      } as Marker,
      {
        time: snapTime(times, t.exit_bar), position: long ? "aboveBar" : "belowBar", shape: "circle",
        color: t.net >= 0 ? "#34d399" : "#f87171", text: `${t.reason} ${t.r.toFixed(2)}R ${usd(t.net)}${note}`,
      } as Marker,
    ];
  });
}

// ---- data quality -------------------------------------------------------------------------
export type Day = { date: string; expected: number; present: number; absent: Record<string, number> };
export type DayKind = "complete" | "closed" | "unexplained" | "closure-bars";
export type Classified = {
  date: string; kind: DayKind; expected: number; present: number; unexplained: number;
  closureBars: number; closures: Record<string, number>; label: string;
};
// Unexplained gaps outrank everything. Bars inside an expected closure are flagged separately.
// A day with nothing expected and nothing present is a closed day, not a gap.
export function classifyDay(d: Day): Classified {
  const unexplained = d.absent.unexplained ?? 0;
  const closures = Object.fromEntries(Object.entries(d.absent).filter(([k]) => k !== "unexplained"));
  const closureBars = Math.max(0, d.present - (d.expected - unexplained));
  const kind: DayKind = unexplained > 0 ? "unexplained" : closureBars > 0 ? "closure-bars"
    : d.expected === 0 && d.present === 0 ? "closed" : "complete";
  const closed = Object.entries(closures).map(([k, v]) => `${v} ${k.replace("_", " ")}`).join(", ");
  return {
    date: d.date, kind, expected: d.expected, present: d.present, unexplained, closureBars, closures,
    label: `${d.date} UTC: ${d.present} bars, ${d.expected} expected` +
      (unexplained ? `, ${unexplained} missing without a closure` : "") +
      (closureBars ? `, ${closureBars} inside a closure` : "") + (closed ? `. Closed slots: ${closed}` : ""),
  };
}
export const classifyDays = (days: Day[]) => days.map(classifyDay);
// Monday-first weeks. Days outside the data are null.
export function calendarWeeks(days: Classified[]): (Classified | null)[][] {
  const weeks: (Classified | null)[][] = [];
  for (const d of days) {
    const col = (new Date(d.date + "T00:00:00Z").getUTCDay() + 6) % 7;
    if (!weeks.length || col === 0) weeks.push(Array(7).fill(null));
    weeks[weeks.length - 1][col] = d;
  }
  return weeks;
}
export type Cell = { weekday: number; hour: number; present: number; expected: number; ratio: number | null; unexpected: boolean };
export function heatmapCells(m: { present: number[][]; expected: number[][] }): Cell[] {
  for (const grid of [m.present, m.expected])
    if (grid.length !== 7 || grid.some((r) => r.length !== 24))
      throw new Error("Bar counts must be 7 weekdays by 24 UTC hours.");
  return m.present.flatMap((row, weekday) =>
    row.map((present, hour) => {
      const expected = m.expected[weekday][hour];
      return { weekday, hour, present, expected, ratio: expected ? present / expected : null, unexpected: !expected && present > 0 };
    }),
  );
}
export type Flag = { level: "warn" | "info"; text: string };
export function qualityFlags(m: Json, q: Json): Flag[] {
  const out: Flag[] = [];
  const warn = (text: string) => out.push({ level: "warn", text });
  const info = (text: string) => out.push({ level: "info", text });
  if (m.synthetic) warn(SYNTHETIC_TEXT);
  const lost = (q.gaps ?? []).filter((g: Json) => g.reason === "unexplained");
  if (lost.length)
    warn(`${lost.length} unexplained gap run(s), ${lost.reduce((n: number, g: Json) => n + g.slots, 0)} missing M5 slots, first at ${isoText(lost[0].start)}.`);
  if (q.bars_in_closure) warn(`${q.bars_in_closure} bar(s) sit inside an expected closure. Check the calendar assumptions.`);
  if (q.stale_runs?.length) warn(`${q.stale_runs.length} stale run(s) of identical candles, 12 or more in a row.`);
  if (q.jumps?.length) warn(`${q.jumps.length} candle(s) moved more than 0.5%. Flagged, never removed.`);
  const rejected = m.quality_findings?.import?.rejected ?? {};
  if (Object.keys(rejected).length)
    info("Ticks rejected at import: " + Object.entries(rejected).map(([k, v]) => `${k.replace("_", " ")} ${v}`).join(", ") + ".");
  const incomplete = m.quality_findings?.import?.incomplete_candles ?? m.quality_findings?.import?.incomplete_dropped ?? 0;
  if (incomplete) info(`${incomplete} incomplete candle(s) dropped by the completeness rule.`);
  const held = (m.revision_history ?? []).reduce((n: number, r: Json) => n + (r.quarantined?.length ?? 0), 0);
  if (held) warn(`${held} conflicting candle revision(s) are quarantined and not in the data.`);
  if (/^UNVERIFIED/.test(m.entitlement_note ?? "")) warn(m.entitlement_note);
  info(`Closure calendar ${m.calendar_version} (New York time) is an unverified assumption, not an exchange schedule.`);
  return out;
}
// One row per manifest field, nested fields by path. Arrays of objects get one compact row each.
export function manifestRows(m: Json): [string, string][] {
  const rows: [string, string][] = [];
  const text = (v: unknown) => (typeof v === "object" && v !== null ? JSON.stringify(v) : String(v));
  const walk = (path: string, v: unknown) => {
    if (Array.isArray(v)) {
      if (!v.length) rows.push([path, "[]"]);
      v.forEach((x, i) => rows.push([`${path}[${i}]`, text(x)]));
    } else if (v && typeof v === "object" && Object.keys(v).length) {
      for (const [k, x] of Object.entries(v)) walk(path ? `${path}.${k}` : k, x);
    } else rows.push([path, v && typeof v === "object" ? "{}" : String(v)]);
  };
  walk("", m);
  return rows;
}
export type Hourly = { hour: string; mean: number; max: number; ticks: number };
export type Point = { time: number; mean: number; max: number; ticks: number };
// At most `limit` points. Buckets keep the tick-weighted mean and the largest maximum.
export function bucketSpread(hourly: Hourly[], limit: number): Point[] {
  const pts = hourly.map((h) => ({ time: Date.parse(h.hour) / 1000, mean: h.mean, max: h.max, ticks: h.ticks }));
  const step = Math.max(1, Math.ceil(pts.length / limit));
  const out: Point[] = [];
  for (let i = 0; i < pts.length; i += step) {
    const b = pts.slice(i, i + step), ticks = b.reduce((n, p) => n + p.ticks, 0);
    out.push({ time: b[0].time, ticks, max: Math.max(...b.map((p) => p.max)),
      mean: b.reduce((n, p) => n + p.mean * p.ticks, 0) / ticks });
  }
  return out;
}
const rank = (sorted: number[], p: number) => sorted[Math.max(0, Math.ceil(p * sorted.length) - 1)];
// Observed spread from ticks against the engine's assumed full spread (USD per oz).
export function costEvidence(hourly: Hourly[], assumed: Costs) {
  const means = hourly.map((h) => h.mean).sort((a, b) => a - b), ticks = hourly.reduce((n, h) => n + h.ticks, 0);
  const byHour = Array.from({ length: 24 }, (_, hour) => {
    const own = hourly.filter((h) => new Date(h.hour).getUTCHours() === hour), n = own.reduce((s, h) => s + h.ticks, 0);
    return { hour, ticks: n, mean: n ? own.reduce((s, h) => s + h.mean * h.ticks, 0) / n : null };
  });
  if (!hourly.length)
    return { observed: false as const, assumed_spread: assumed.spread, by_utc_hour: byHour };
  const above = hourly.filter((h) => h.mean > assumed.spread).length;
  return {
    observed: true as const, hours: hourly.length, ticks, assumed_spread: assumed.spread,
    mean: hourly.reduce((n, h) => n + h.mean * h.ticks, 0) / ticks, p50: rank(means, 0.5), p95: rank(means, 0.95),
    max: Math.max(...hourly.map((h) => h.max)), hours_above_assumed: above, share_above_assumed: above / hourly.length,
    by_utc_hour: byHour,
  };
}
// Everything the data page draws, as one object. The JSON export is exactly this object.
export function qualityModel(detail: Json) {
  const { manifest, quality, assumed } = detail;
  return {
    dataset: detail.id, synthetic: detail.synthetic, provenance: manifestRows(manifest),
    flags: qualityFlags(manifest, quality), days: classifyDays(quality.daily),
    unexplained_gaps: (quality.gaps as Json[]).filter((g) => g.reason === "unexplained"),
    heatmap: heatmapCells(quality.matrix), spread: bucketSpread(quality.spread_hourly, 600),
    cost: costEvidence(quality.spread_hourly, assumed),
  };
}
export const qualityJson = (model: ReturnType<typeof qualityModel>) => JSON.stringify(model, null, 2) + "\n";
