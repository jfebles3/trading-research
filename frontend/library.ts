// Pure helpers for the bounded algorithm library page. No React, so node can test them.
export type Status = "passed" | "failed" | "duplicate";
export type Row = {
  params: Record<string, number>;
  status: Status;
  attempt: string;
  verdict: string;
};
export type Budget = { limit: number; used: number; remaining: number };
export type Cell = {
  x: number;
  y: number | null;
  status: Status;
  duplicates: number;
  attempts: string[];
};

export const STATUSES: Status[] = ["passed", "failed", "duplicate"];

export const meterPct = (b: Budget) =>
  b.limit > 0 ? Math.min(100, Math.round((100 * b.used) / b.limit)) : 100;

export const meterText = (b: Budget) =>
  `${b.used} of ${b.limit} settings used · ${b.remaining} left`;

// One card per family: the entries share a hypothesis, inputs, limits and budget.
export function families(library: any[]) {
  const out: Record<string, any> = {};
  for (const item of library) {
    (out[item.family] ??= { ...item, entries: [] }).entries.push(item.name);
  }
  return Object.values(out);
}

// Cells on an ordinal grid. The period with most distinct values runs along x.
export function mapGrid(rows: Row[]) {
  const keys = [...new Set(rows.flatMap((r) => Object.keys(r.params)))];
  const spread = (k: string) => new Set(rows.map((r) => r.params[k])).size;
  keys.sort((a, b) => spread(b) - spread(a) || a.localeCompare(b));
  const [xKey, yKey = null] = keys;
  const axis = (k: string | null) =>
    k === null
      ? [null]
      : [...new Set(rows.map((r) => r.params[k]))].sort((a, b) => a - b);
  const cells = new Map<string, Cell>();
  for (const r of rows) {
    const x = r.params[xKey],
      y = yKey === null ? null : r.params[yKey],
      id = x + "|" + y;
    const cell = cells.get(id) ?? {
      x,
      y,
      status: "duplicate",
      duplicates: 0,
      attempts: [],
    };
    if (r.status === "duplicate") cell.duplicates++;
    else cell.status = r.status; // rows run oldest first: the latest real result wins
    cell.attempts.push(r.attempt);
    cells.set(id, cell);
  }
  return {
    xKey: xKey ?? null,
    yKey,
    xs: axis(xKey ?? null) as number[],
    ys: axis(yKey) as (number | null)[],
    cells: [...cells.values()],
  };
}

// Shape, not colour alone: circle passed, cross failed, diamond duplicate.
export function shape(status: Status, cx: number, cy: number, r: number) {
  if (status === "passed")
    return `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0Z`;
  if (status === "failed")
    return `M${cx - r} ${cy - r}L${cx + r} ${cy + r}M${cx + r} ${cy - r}L${cx - r} ${cy + r}`;
  return `M${cx} ${cy - r}L${cx + r} ${cy}L${cx} ${cy + r}L${cx - r} ${cy}Z`;
}

export function blockReason(item: any) {
  if (item.tested) return "Already known";
  if (!item.available) return "Needs " + item.missing.join(", ");
  if (item.budget.remaining < item.new_settings)
    return `Over budget: ${item.budget.remaining} left, needs ${item.new_settings}`;
  return "";
}

export const limitText = (limits: Record<string, number[]>) =>
  Object.entries(limits)
    .map(([k, [lo, hi]]) => `${k} ${lo} to ${hi}`)
    .join(" · ");
