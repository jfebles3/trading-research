import test from "node:test";
import assert from "node:assert/strict";
import {
  board,
  geometry,
  ratio,
  sessionsText,
  statusInfo,
  tradesText,
  verdictNote,
} from "./checkpoints.ts";

const item = (over = {}) => ({
  id: "abcdef123456",
  kind: "frozen equity trial",
  synthetic: false,
  frozen: true,
  universe: "Watchlist",
  rule_hash: "h",
  engine: "e",
  registered: "2026-12-14",
  window: { start: "2026-01-05", end: "2026-01-30", sessions: 20, done: 8, closed: false },
  as_of: "2026-01-14",
  stale: false,
  sessions_behind: 0,
  status: "pending",
  reason: "",
  benchmarks: ["SPY"],
  strategies: [],
  curve: [
    { date: "2026-01-05", AI: 0, SPY: 0 },
    { date: "2026-01-14", AI: 4, SPY: -2 },
  ],
  criteria: "",
  ...over,
});

test("Status always carries a word and a symbol, never colour alone", () => {
  for (const s of ["passed", "failed", "pending"])
    assert.ok(statusInfo[s].word.length > 3 && statusInfo[s].symbol.length >= 1);
  assert.equal(new Set(Object.values(statusInfo).map((v) => v.symbol)).size, 3);
});

test("The board counts each status and progress ratios are clamped", () => {
  assert.deepEqual(board([{ status: "pending" }, { status: "pending" }, { status: "failed" }]), {
    passed: 0,
    failed: 1,
    pending: 2,
  });
  assert.deepEqual(board([]), { passed: 0, failed: 0, pending: 0 });
  assert.equal(ratio(8, 20), 0.4);
  assert.equal(ratio(30, 20), 1);
  assert.equal(ratio(-1, 20), 0);
  assert.equal(ratio(1, 0), 0);
});

test("Progress text states trades against the minimum and sessions against the window", () => {
  assert.equal(sessionsText(item()), "8 of 20 sessions");
  assert.equal(tradesText({ trades: 1, minimum: 3 }), "1 of 3 independent trades");
});

test("A pending checkpoint is never described as a verdict", () => {
  assert.equal(verdictNote(item()), "Progress only. Not a verdict.");
  assert.equal(verdictNote(item({ window: { start: null, end: null, sessions: 20, done: 0, closed: false } })), "Nothing has matured yet.");
  assert.match(verdictNote(item({ status: "passed" })), /complete and every criterion met/);
  assert.match(verdictNote(item({ status: "failed" })), /failed/);
});

test("Geometry places the frozen window by calendar date and flags an end past the data", () => {
  const g = geometry(item(), 400, 200, { left: 0, right: 0, top: 0, bottom: 0 });
  assert.equal(g.x0, 0);
  assert.equal(g.x1, 400);
  assert.equal(g.endBeyond, true);
  const last = g.series.find((s) => s.name === "AI");
  assert.equal(last.last, 4);
  // The last data point (Jan 14) sits 9 of 25 days into the window.
  assert.ok(last.points.endsWith(`${(400 * 9) / 25},0`));
  assert.equal(g.zeroY > 0 && g.zeroY < 200, true);
});

test("Geometry has no curve to draw before any evaluation, and handles a flat curve", () => {
  assert.equal(geometry(item({ curve: [] }), 400, 200), null);
  const flat = geometry(item({ curve: [{ date: "2026-01-05", SPY: 0 }], window: { start: null, end: null, sessions: 5, done: 1, closed: false } }), 400, 200);
  assert.equal(flat.endBeyond, false);
  assert.equal(flat.x0, null);
  assert.ok(Number.isFinite(flat.zeroY));
});
