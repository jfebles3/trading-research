import test from "node:test";
import assert from "node:assert/strict";
import {
  axisValues,
  barSpan,
  efficiencyText,
  heatColor,
  heatGrid,
  maxAbs,
  plateau,
  plateauEdges,
  scored,
  sharpeRange,
  sweepSharpe,
  ticks,
  timeline,
} from "./walkforward.ts";

const point = (a, b, c, sharpe) => ({ settings: { a, b, c }, sharpe });
const sweep = [
  point(1, 10, 5, 1.0),
  point(2, 10, 5, 0.5),
  point(1, 20, 5, 0.3),
  point(2, 20, 5, null),
  point(1, 10, 9, 9.9),
];
const chosen = { a: 1, b: 10, c: 5 };

test("Heatmap slices the other axes at the chosen values and keeps null cells", () => {
  const g = heatGrid(sweep, ["a", "b", "c"], "a", "b", chosen);
  assert.deepEqual(g.xs, [1, 2]);
  assert.deepEqual(g.ys, [10, 20]);
  assert.deepEqual(g.cells, [
    [1.0, 0.5],
    [0.3, null],
  ]);
  assert.deepEqual([g.cx, g.cy], [0, 0]);
  assert.deepEqual(g.held, [["c", 5]]);
  // The c=9 point (9.9) belongs to another slice and must not appear.
  const c = heatGrid(sweep, ["a", "b", "c"], "c", "a", chosen);
  assert.deepEqual(c.cells, [[1.0, 9.9], [0.5, null]]);
  assert.deepEqual(axisValues(sweep, "c"), [5, 9]);
  // One-axis view holds both other axes.
  assert.deepEqual(heatGrid(sweep, ["a", "b", "c"], "a", undefined, chosen).cells, [
    [1.0, 0.5],
  ]);
});

test("Plateau is connected cells at 80% of the chosen Sharpe, not isolated highs", () => {
  const cells = [
    [1.0, 0.9, 0.2, 1.0],
    [0.5, 0.85, 0.8, null],
  ];
  const p = plateau(cells, 0, 0, 1.0);
  assert.deepEqual([...p].sort(), ["0,0", "1,0", "1,1", "2,1"]);
  assert.ok(!p.has("3,0")); // high but cut off by 0.2 and a null cell
  assert.ok(!p.has("0,1")); // 0.5 is below 80%
  assert.equal(plateauEdges(p).length, 10); // 4 cells x 4 sides - 3 shared sides x 2
  assert.equal(plateauEdges(new Set(["2,2"])).length, 4);
  assert.equal(plateau(cells, 0, 0, 0).size, 0);
  assert.equal(plateau(cells, 0, 0, -0.5).size, 0);
  assert.equal(plateau(cells, 0, 0, null).size, 0);
  assert.equal(plateau(cells, -1, 0, 1).size, 0);
});

test("Sweep lookups and colour scale", () => {
  assert.equal(sweepSharpe(sweep, chosen), 1.0);
  assert.equal(sweepSharpe(sweep, { a: 2, b: 20, c: 5 }), null);
  assert.equal(sweepSharpe(sweep, { a: 3, b: 1, c: 1 }), null);
  assert.equal(maxAbs(sweep), 9.9);
  assert.equal(maxAbs([point(1, 1, 1, null)]), 1);
  assert.equal(heatColor(0, 1), "rgb(33,38,46)");
  assert.equal(heatColor(1, 1), "rgb(49,185,137)");
  assert.equal(heatColor(9, 1), heatColor(1, 1));
  assert.equal(heatColor(-5, 5), "rgb(216,102,103)");
  assert.deepEqual(barSpan(1, -1, 3), { start: 0.25, size: 0.25 });
  assert.deepEqual(barSpan(-1, -1, 3), { start: 0, size: 0.25 });
  assert.deepEqual(sharpeRange([null, 0.5, -1]), { lo: -1, hi: 0.5 });
  assert.deepEqual(sharpeRange([null]), { lo: 0, hi: 1 });
});

const fold = (index, ts, te, ps, pe, ss, se) => ({
  index,
  train_start: ts,
  train_end: te,
  purge_start: ps,
  purge_end: pe,
  test_start: ss,
  test_end: se,
});
test("Timeline places train, purge and test spans on one shared axis", () => {
  const t = timeline([
    fold(0, "2020-01-01", "2020-01-10", "2020-01-11", "2020-01-12", "2020-01-13", "2020-01-20"),
    fold(1, "2020-01-05", "2020-01-10", null, null, "2020-01-11", "2020-01-20"),
  ]);
  const at = (r) => r.spans.map((s) => [s.kind, s.left, s.width]);
  assert.deepEqual(at(t.rows[0]), [
    ["train", 0, 50],
    ["purge", 50, 10],
    ["test", 60, 40],
  ]);
  assert.deepEqual(at(t.rows[1]), [
    ["train", 20, 30],
    ["test", 50, 50],
  ]);
  assert.deepEqual([t.min, t.max], ["2020-01-01", "2020-01-20"]);
  assert.equal(timeline([]), null);
});

test("Ticks use years, or quarters for short ranges", () => {
  assert.deepEqual(
    ticks("2020-11-15", "2023-02-01").map((t) => t.label),
    ["2021", "2022", "2023"],
  );
  const q = ticks("2024-01-01", "2024-12-31");
  assert.deepEqual(q.map((t) => t.label), ["2024-01", "2024-04", "2024-07", "2024-10"]);
  assert.equal(q[0].pos, 0);
  assert.ok(Math.abs(q[1].pos - (91 / 366) * 100) < 1e-9);
});

test("Efficiency text explains null and judges the ratio", () => {
  assert.match(efficiencyText(null, 3), /zero or negative/);
  assert.match(efficiencyText(null, 0), /no folds/);
  assert.match(efficiencyText(null, 3, 0), /no fold has both/);
  assert.match(efficiencyText(null, 3, 2), /zero or negative/);
  assert.match(efficiencyText(0.4, 5, 3), /Computed over the 3 of 5 folds/);
  assert.doesNotMatch(efficiencyText(0.4, 3, 3), /Computed over/);
  assert.match(efficiencyText(0.37, 3), /only 37%.*overfitting/);
  assert.match(efficiencyText(0.5, 3), /kept 50%/);
  assert.match(efficiencyText(-0.2, 3), /below zero/);
  assert.equal(scored([{ is_sharpe: null, oos_sharpe: null }]), 0);
  assert.equal(scored([{ is_sharpe: null, oos_sharpe: 0.1 }]), 1);
});
