import test from "node:test";
import assert from "node:assert/strict";
import {
  blockReason,
  families,
  limitText,
  mapGrid,
  meterPct,
  meterText,
  shape,
} from "./library.ts";

const row = (span, fast, status, attempt = "A") => ({
  params: fast === undefined ? { span } : { span, fast },
  status,
  attempt,
  verdict: status,
});

test("meter clamps and reads honestly", () => {
  assert.equal(meterPct({ limit: 20, used: 5, remaining: 15 }), 25);
  assert.equal(meterPct({ limit: 20, used: 25, remaining: 0 }), 100);
  assert.equal(meterPct({ limit: 0, used: 0, remaining: 0 }), 100);
  assert.equal(
    meterText({ limit: 20, used: 5, remaining: 15 }),
    "5 of 20 settings used · 15 left",
  );
});

test("families groups entries and keeps shared metadata", () => {
  const f = families([
    { family: "X", name: "X 63d", budget: 1 },
    { family: "Y", name: "Y 63d" },
    { family: "X", name: "X 126d" },
  ]);
  assert.deepEqual(
    f.map((x) => x.entries),
    [["X 63d", "X 126d"], ["Y 63d"]],
  );
});

test("empty history gives an empty map", () => {
  const g = mapGrid([]);
  assert.equal(g.cells.length, 0);
  assert.equal(g.xKey, null);
});

test("map puts the widest period on x and latest real result wins", () => {
  const g = mapGrid([
    row(50, 4, "failed"),
    row(63, 5, "failed"),
    row(76, 6, "failed"),
    row(90, 6, "failed"),
    row(63, 5, "duplicate"),
    row(63, 5, "passed"),
    row(63, 5, "duplicate"),
  ]);
  assert.equal(g.xKey, "span");
  assert.equal(g.yKey, "fast");
  assert.deepEqual(g.xs, [50, 63, 76, 90]);
  assert.deepEqual(g.ys, [4, 5, 6]);
  const cell = g.cells.find((c) => c.x === 63 && c.y === 5);
  assert.equal(cell.status, "passed");
  assert.equal(cell.duplicates, 2);
  assert.equal(g.cells.length, 4);
});

test("one period gives one row and duplicate-only cells stay duplicates", () => {
  const g = mapGrid([
    row(63, undefined, "duplicate"),
    row(70, undefined, "failed"),
  ]);
  assert.equal(g.yKey, null);
  assert.deepEqual(g.ys, [null]);
  assert.equal(g.cells.find((c) => c.x === 63).status, "duplicate");
});

test("each status has a distinct shape", () => {
  const paths = ["passed", "failed", "duplicate"].map((s) =>
    shape(s, 10, 10, 5),
  );
  assert.equal(new Set(paths).size, 3);
  assert.match(paths[0], /a5 5/);
  assert.match(paths[1], /^M5 5L15 15M15 5L5 15$/);
  assert.match(paths[2], /Z$/);
});

test("block reasons name the cause", () => {
  const ok = {
    tested: false,
    available: true,
    missing: [],
    new_settings: 5,
    budget: { remaining: 5 },
  };
  assert.equal(blockReason(ok), "");
  assert.equal(blockReason({ ...ok, tested: true }), "Already known");
  assert.equal(
    blockReason({ ...ok, available: false, missing: ["spy"] }),
    "Needs spy",
  );
  assert.equal(
    blockReason({ ...ok, budget: { remaining: 4 } }),
    "Over budget: 4 left, needs 5",
  );
  assert.equal(
    limitText({ span: [21, 252], fast: [2, 21] }),
    "span 21 to 252 · fast 2 to 21",
  );
});
