import test from "node:test";
import assert from "node:assert/strict";
import {
  assumptionGroups,
  declutter,
  fanGeometry,
  histogram,
  linePath,
  logPositions,
  niceTicks,
  percent,
  sampleNote,
  scenarioRows,
  scaler,
} from "./montecarlo.ts";

const box = { width: 600, height: 300, left: 50, right: 10, top: 10, bottom: 30 };

test("Nice ticks round outward to 1, 2 or 5 steps and handle a flat range", () => {
  const t = niceTicks(4870, 6120, 5);
  assert.deepEqual(t.ticks, [4500, 5000, 5500, 6000, 6500]);
  assert.equal(t.lo, 4500);
  assert.equal(t.hi, 6500);
  const flat = niceTicks(5000, 5000);
  assert.ok(flat.lo < 5000 && flat.hi > 5000);
  assert.deepEqual(niceTicks(0, 252, 6).ticks.slice(0, 3), [0, 50, 100]);
});

test("Line paths start a new segment after a missing value", () => {
  assert.equal(linePath([[0, 1], [1, 2]]), "M0.0 1.0L1.0 2.0");
  assert.equal(linePath([[0, 1], [1, null], [2, 3]]), "M0.0 1.0M2.0 3.0");
  assert.equal(linePath([]), "");
});

test("Log positions space block lengths by ratio, not by rank", () => {
  const p = logPositions([1, 10, 100], 0, 200);
  assert.deepEqual(p.map(Math.round), [0, 100, 200]);
  const blocks = logPositions([1, 5, 10, 20, 60], 0, 100);
  assert.equal(blocks[0], 0);
  assert.equal(blocks[4], 100);
  assert.ok(blocks[2] - blocks[1] < blocks[1] - blocks[0], "5 to 10 is a shorter step than 1 to 5");
  assert.deepEqual(logPositions([20], 0, 100), [50]);
});

test("Fan geometry maps the band, median and observed path onto one scale", () => {
  const fan = [0, 1, 2].map((step) => ({ step, p5: 5000 - 100 * step, p50: 5000 + 50 * step, p95: 5000 + 200 * step }));
  const observed = [
    { step: 0, equity: 5000 },
    { step: 2, equity: 5900 },
  ];
  const g = fanGeometry(fan, observed, box);
  assert.equal(g.sx(0), 50);
  assert.equal(g.sx(2), 590);
  assert.ok(g.y.lo <= 4800 && g.y.hi >= 5900, "axis covers band and observed");
  assert.ok(g.sy(5400) < g.sy(4800), "higher equity sits higher on screen");
  assert.ok(g.band.startsWith("M") && g.band.endsWith("Z"));
  assert.equal(g.band.split("L").length, 6);
  assert.ok(g.median.startsWith("M50.0 "));
  assert.ok(g.observed.includes("L590.0 "));
  assert.equal(fanGeometry(fan, null, box).observed, "");
  assert.deepEqual(g.xTicks, [0, 0.5, 1, 1.5, 2]);
});

test("Histogram scales bars to the tallest bin and clamps markers into the axis", () => {
  const bins = [
    { lo: 0, hi: 5, count: 10 },
    { lo: 5, hi: 10, count: 40 },
    { lo: 10, hi: 20, count: 0 },
  ];
  const h = histogram(bins, [["p50", 7], ["p95", 99], ["low", -3]]);
  assert.equal(h.total, 50);
  assert.deepEqual(h.bars.map((b) => b.height), [0.25, 1, 0]);
  assert.deepEqual(h.bars.map((b) => b.left + b.width), [0.25, 0.5, 1]);
  assert.deepEqual(h.marks.map((m) => m.pos), [0.35, 1, 0]);
  const empty = histogram([], []);
  assert.deepEqual([empty.lo, empty.hi, empty.bars.length], [0, 1, 0]);
});

test("Scenario rows compare each median and drawdown with Base", () => {
  const s = (name, p5, p50, p95, dd) => ({
    name, description: "", assumptions: {}, p5_return: p5, p50_return: p50, p95_return: p95, p95_drawdown: dd,
  });
  const { rows, axis } = scenarioRows([s("Base", -8, 6, 21, 18), s("Gap", -17, 3, 19, 25)]);
  assert.equal(rows[0].median_vs_base, 0);
  assert.equal(rows[1].median_vs_base, -3);
  assert.equal(rows[1].drawdown_vs_base, 7);
  assert.ok(axis.lo <= -17 && axis.hi >= 21);
  assert.equal(scenarioRows([]).rows.length, 0);
});

test("Assumptions split into observed and assumed, and percent text is signed", () => {
  const g = assumptionGroups([
    { name: "a", value: "1", kind: "observed" },
    { name: "b", value: "2", kind: "assumption" },
  ]);
  assert.deepEqual([g.observed.length, g.assumed.length], [1, 1]);
  assert.equal(percent(4.26), "+4.3%");
  assert.equal(percent(-0.04, 2), "-0.04%");
  assert.equal(percent(null), "n/a");
  assert.equal(scaler(0, 10, 100, 200)(5), 150);
});

test("Sample note warns when history is short", () => {
  const run = (n, horizon, block) => ({ source: { observations: n }, horizon, paths: 2000, block });
  assert.match(sampleNote(run(300, 252, 20)), /Fewer than two horizons/);
  assert.match(sampleNote(run(600, 252, 60)), /few independent blocks/);
  assert.match(sampleNote(run(2000, 252, 20)), /cannot show events/);
});

test("Declutter spaces labels apart without reordering them", () => {
  assert.deepEqual(declutter([10, 12, 40], 14), [10, 24, 40]);
  assert.deepEqual(declutter([30, 10, 11], 12), [34, 10, 22]);
  assert.deepEqual(declutter([], 12), []);
});
