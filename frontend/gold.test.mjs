import test from "node:test";
import assert from "node:assert/strict";
import {
  sessionIntervals, sessionsAt, sessionShading, zonedEpoch, h4Open, h4Close, classifyDay, calendarWeeks,
  heatmapCells, rowsOf, h4RowsOf, seriesOf, candlesCsv, h4Csv, parseCsv, manifestRows, qualityFlags,
  bucketSpread, costEvidence, qualityModel, qualityJson, snapTime, levelSteps, tradeCosts, tradeMarkers,
  runCosts, windowStart, isoZ, OVERLAP_COLOR, pairedCloses,
} from "./gold.ts";

const at = (s) => Date.parse(s) / 1000;
test("Provider overlay preserves the saved pair and leaves legacy or invalid data empty", () => {
  assert.deepEqual(pairedCloses([[300, 10, 12], [900, 11, 13]]), [
    [{time: 300, value: 10}, {time: 900, value: 11}],
    [{time: 300, value: 12}, {time: 900, value: 13}],
  ]);
  for (const rows of [undefined, [], [[300, 10, NaN]], [[300, 10, 12], [300, 15, 13]]])
    assert.deepEqual(pairedCloses(rows), []);
});
const hours = (iv, name, day) => {
  const x = iv.find((i) => i.session === name && isoZ(i.start).startsWith(day));
  return [new Date(x.start * 1000).getUTCHours(), new Date(x.end * 1000).getUTCHours()];
};

test("Session hours follow daylight saving in each zone", () => {
  // US clocks change on 2019-03-10, UK clocks on 2019-03-31, so the two zones move on different weeks.
  const iv = sessionIntervals(at("2019-03-04T00:00:00Z"), at("2019-04-05T00:00:00Z"));
  assert.deepEqual(hours(iv, "New York", "2019-03-08"), [13, 22]);
  assert.deepEqual(hours(iv, "New York", "2019-03-11"), [12, 21]);
  assert.deepEqual(hours(iv, "London", "2019-03-29"), [8, 17]);
  assert.deepEqual(hours(iv, "London", "2019-04-01"), [7, 16]);
  assert.deepEqual(hours(iv, "Asia", "2019-03-11"), [0, 8]);
  assert.deepEqual(hours(iv, "Asia", "2019-04-01"), [0, 8]);
  assert.equal(zonedEpoch(2019, 11, 4, 8, 0, "America/New_York"), at("2019-11-04T13:00:00Z"));
  assert.equal(zonedEpoch(2019, 10, 28, 8, 0, "Europe/London"), at("2019-10-28T08:00:00Z"));
  assert.equal(zonedEpoch(2019, 10, 25, 8, 0, "Europe/London"), at("2019-10-25T07:00:00Z"));
});

test("Weekends carry no session and an interval can start before the window", () => {
  const iv = sessionIntervals(at("2019-03-09T00:00:00Z"), at("2019-03-11T00:00:00Z"));
  assert.equal(iv.length, 0);
  // Friday New York session ends 21:00 UTC under DST-free March 8; a window starting at 20:00 still sees it.
  const late = sessionIntervals(at("2019-03-08T20:00:00Z"), at("2019-03-08T23:00:00Z"));
  assert.deepEqual(late.map((i) => i.session), ["New York"]);
});

test("Shading marks overlaps and leaves the gaps empty", () => {
  const times = ["2019-03-12T03:00:00Z", "2019-03-12T08:30:00Z", "2019-03-12T13:00:00Z", "2019-03-12T22:00:00Z"].map(at);
  const iv = sessionIntervals(times[0], times[3] + 300);
  assert.deepEqual(sessionsAt(times, iv), [["Asia"], ["London"], ["London", "New York"], []]);
  const shade = sessionShading(times);
  assert.equal(shade.length, 3);
  assert.equal(shade[2].color, OVERLAP_COLOR);
  assert.deepEqual(sessionShading([]), []);
});

test("Four-hour buckets align to UTC and are known at their close", () => {
  assert.equal(h4Open(at("2019-03-12T09:55:00Z")), at("2019-03-12T08:00:00Z"));
  assert.equal(h4Open(at("2019-03-12T08:00:00Z")), at("2019-03-12T08:00:00Z"));
  assert.equal(h4Open(at("2019-03-12T07:55:00Z")), at("2019-03-12T04:00:00Z"));
  assert.equal(h4Close(at("2019-03-12T20:00:00Z")), at("2019-03-13T00:00:00Z"));
  for (let t = at("2019-03-10T00:00:00Z"); t < at("2019-03-12T00:00:00Z"); t += 300)
    assert.equal(new Date(h4Open(t) * 1000).getUTCHours() % 4, 0);
});

test("Days classify as complete, closed, unexplained or bars inside a closure", () => {
  const day = (date, expected, present, absent = {}) => classifyDay({ date, expected, present, absent });
  assert.equal(day("2019-03-07", 276, 276, { daily_break: 12 }).kind, "complete");
  assert.equal(day("2019-03-09", 0, 0, { weekend: 288 }).kind, "closed");
  const gap = day("2019-03-12", 275, 269, { daily_break: 12, unexplained: 6 });
  assert.equal(gap.kind, "unexplained");
  assert.equal(gap.unexplained, 6);
  assert.deepEqual(gap.closures, { daily_break: 12 });
  assert.match(gap.label, /6 missing without a closure/);
  const inside = day("2019-03-10", 36, 40, { weekend: 252 });
  assert.equal(inside.kind, "closure-bars");
  assert.equal(inside.closureBars, 4);
  // Unexplained outranks bars inside a closure.
  assert.equal(day("2019-03-13", 10, 9, { unexplained: 3 }).kind, "unexplained");
});

test("Calendar weeks start on Monday and pad the ends", () => {
  const days = ["2019-03-07", "2019-03-08", "2019-03-09", "2019-03-10", "2019-03-11", "2019-03-12"]
    .map((date) => classifyDay({ date, expected: 1, present: 1, absent: {} }));
  const weeks = calendarWeeks(days);
  assert.equal(weeks.length, 2);
  assert.deepEqual(weeks[0].map((d) => d && d.date), [null, null, null, "2019-03-07", "2019-03-08", "2019-03-09", "2019-03-10"]);
  assert.deepEqual(weeks[1].map((d) => d && d.date), ["2019-03-11", "2019-03-12", null, null, null, null, null]);
  assert.deepEqual(calendarWeeks([]), []);
});

test("Hour by weekday matrix is 7 by 24 and rejects other shapes", () => {
  const grid = (n) => Array.from({ length: 7 }, () => Array(24).fill(n));
  const present = grid(12), expected = grid(12);
  expected[5] = Array(24).fill(0);
  present[5][3] = 2;
  present[0][0] = 6;
  const cells = heatmapCells({ present, expected });
  assert.equal(cells.length, 168);
  assert.deepEqual([cells[0].weekday, cells[0].hour, cells[0].ratio], [0, 0, 0.5]);
  assert.equal(cells[5 * 24 + 3].unexpected, true);
  assert.equal(cells[5 * 24 + 4].ratio, null);
  assert.throws(() => heatmapCells({ present: grid(1).slice(1), expected }), /7 weekdays by 24/);
  assert.throws(() => heatmapCells({ present, expected: grid(1).map((r) => r.slice(1)) }), /7 weekdays by 24/);
});

const m5 = [
  [at("2019-03-07T00:00:00Z"), 1299.72, 1299.904, 1299.72, 1299.874, 4, 0.45, 0.45],
  [at("2019-03-07T00:05:00Z"), 1299.937, 1300.229, 1299.937, 1299.954, 4, 0.45, 0.5],
  [at("2019-03-07T00:10:00Z"), 1300.046, 1300.292, 1299.806, 1299.806, null, null, null],
];

test("Export equals what the chart receives, row for row", () => {
  const rows = rowsOf(m5);
  const csv = parseCsv(candlesCsv(rows));
  const shown = seriesOf(rows);
  assert.equal(csv.length, shown.length);
  csv.forEach((r, i) => {
    assert.equal(r.timestamp_utc, isoZ(shown[i].time));
    for (const k of ["open", "high", "low", "close"]) assert.equal(Number(r[k]), shown[i][k]);
    assert.equal(r.ticks === null ? null : Number(r.ticks), rows[i].ticks);
    assert.equal(r.spread_max === null ? null : Number(r.spread_max), rows[i].spread_max);
  });
  const h4 = h4RowsOf([[at("2019-03-07T00:00:00Z"), 1, 3, 0.5, 2]]);
  assert.deepEqual(parseCsv(h4Csv(h4)), [{ timestamp_utc: "2019-03-07T00:00:00Z", open: "1", high: "3", low: "0.5", close: "2" }]);
  assert.equal(candlesCsv([]).trim().split("\n").length, 1);
});

test("Quality export is the displayed model", () => {
  const grid = Array.from({ length: 7 }, () => Array(24).fill(1));
  const detail = {
    id: "synthetic/synthetic/0001-x", synthetic: true, assumed: { spread: 0.2, slip: 0.03, fee: 0.02 },
    manifest: { provider: "synthetic", synthetic: true, calendar_version: "cal", coverage: { start: "a", end: "b" },
      entitlement_note: "Synthetic fixture.", revision_history: [], quality_findings: { import: { rejected: { crossed: 1 } } } },
    quality: { daily: [{ date: "2019-03-07", expected: 2, present: 2, absent: {} }], gaps: [{ reason: "unexplained", slots: 6, start: "2019-03-12T09:30:00Z", end: "x" }],
      matrix: { present: grid, expected: grid }, spread_hourly: [{ hour: "2019-03-07T00:00:00Z", mean: 0.45, max: 0.45, ticks: 12 }],
      bars_in_closure: 0, stale_runs: [], jumps: [] },
  };
  const model = qualityModel(detail);
  assert.deepEqual(JSON.parse(qualityJson(model)), JSON.parse(JSON.stringify(model)));
  assert.equal(model.heatmap.length, 168);
  assert.equal(model.unexplained_gaps.length, 1);
  assert.equal(model.cost.observed, true);
  assert.ok(model.flags.some((f) => f.text === "Synthetic data. Not market evidence."));
});

test("Provenance shows every manifest field, nested ones by path", () => {
  const m = { provider: "p", coverage: { start: "s", end: "e" }, source_files: [{ name: "f", sha256: "h" }],
    revision_history: [], retrieved_at: null, calendar: { week_close: [4, 1020] } };
  const rows = manifestRows(m);
  const paths = rows.map((r) => r[0]);
  assert.deepEqual(paths, ["provider", "coverage.start", "coverage.end", "source_files[0]", "revision_history", "retrieved_at", "calendar.week_close[0]", "calendar.week_close[1]"]);
  assert.equal(rows.find((r) => r[0] === "retrieved_at")[1], "null");
  for (const k of Object.keys(m)) assert.ok(paths.some((p) => p === k || p.startsWith(k + ".") || p.startsWith(k + "[")));
});

test("Flags name unexplained gaps, closure bars, rejects and unverified licences", () => {
  const flags = qualityFlags(
    { synthetic: false, calendar_version: "c", entitlement_note: "UNVERIFIED: owner must confirm licence.",
      quality_findings: { import: { rejected: { crossed: 2 }, incomplete_dropped: 3 } }, revision_history: [{ quarantined: ["a"] }] },
    { gaps: [{ reason: "unexplained", slots: 6, start: "2019-03-12T09:30:00Z" }, { reason: "weekend", slots: 9 }], bars_in_closure: 2, stale_runs: [1], jumps: [1, 2] },
  );
  const text = flags.map((f) => f.text).join("\n");
  assert.match(text, /1 unexplained gap run\(s\), 6 missing M5 slots, first at 2019-03-12 09:30 UTC/);
  assert.match(text, /2 bar\(s\) sit inside an expected closure/);
  assert.match(text, /crossed 2/);
  assert.match(text, /3 incomplete candle/);
  assert.match(text, /1 conflicting candle revision/);
  assert.match(text, /UNVERIFIED/);
  assert.equal(flags.some((f) => /Not market evidence/.test(f.text)), false);
});

test("Spread buckets keep weighted means and maxima, and cost evidence splits observed from assumed", () => {
  const hourly = [0, 1, 2, 3].map((h) => ({ hour: `2019-03-07T0${h}:00:00Z`, mean: [0.2, 0.4, 0.6, 0.1][h], max: [0.3, 0.5, 0.9, 0.2][h], ticks: [1, 3, 1, 1][h] }));
  assert.equal(bucketSpread(hourly, 10).length, 4);
  const two = bucketSpread(hourly, 2);
  assert.equal(two.length, 2);
  assert.ok(Math.abs(two[0].mean - (0.2 + 0.4 * 3) / 4) < 1e-12);
  assert.equal(two[1].max, 0.9);
  assert.deepEqual(bucketSpread([], 5), []);
  const e = costEvidence(hourly, { spread: 0.3, slip: 0.03, fee: 0.02 });
  assert.equal(e.observed, true);
  assert.equal(e.hours_above_assumed, 2);
  assert.equal(e.share_above_assumed, 0.5);
  assert.equal(e.max, 0.9);
  assert.equal(e.p50, 0.2);
  assert.equal(e.by_utc_hour.length, 24);
  assert.ok(Math.abs(e.by_utc_hour[1].mean - 0.4) < 1e-12);
  assert.equal(e.by_utc_hour[9].mean, null);
  const none = costEvidence([], { spread: 0.2, slip: 0, fee: 0 });
  assert.equal(none.observed, false);
});

test("Markers snap to real candle times and costs follow the engine's fill model", () => {
  assert.equal(snapTime([10, 20, 30], 15), 20);
  assert.equal(snapTime([10, 20, 30], 99), 30);
  assert.equal(snapTime([10, 20, 30], 1), 10);
  const trade = { run: "Development / Illustrative / Baseline / 2.5R", side: 1, reason: "stop", ambiguous: false, entry: 3000, stop: 2990, target: 3025,
    ounces: 10, exit: 2990, commission: 0.4, net: -100.4, r: -1, first: 0, pull: 0, second: 0, entry_bar: 100, exit_bar: 200 };
  const costs = { spread: 0.2, slip: 0.03, fee: 0.02 };
  const c = tradeCosts(trade, costs);
  assert.ok(Math.abs(c.entrySpread - 1) < 1e-12 && Math.abs(c.entrySlip - 0.3) < 1e-12 && Math.abs(c.exitSlip - 0.3) < 1e-12);
  assert.ok(Math.abs(c.total - 2) < 1e-12);
  assert.equal(tradeCosts({ ...trade, reason: "target" }, costs).exitSlip, 0);
  const marks = tradeMarkers([trade], costs, [90, 100, 150, 200, 210]);
  assert.deepEqual(marks.map((x) => x.time), [100, 200]);
  assert.match(marks[1].text, /stop -1.00R -\$100.40 costs \$2.00 \(assumed\)/);
  assert.doesNotMatch(tradeMarkers([trade], null, [100, 200])[1].text, /costs/);
  const config = { variants: { "Illustrative / Baseline / 2.5R": { spread: 0.2, slip: 0.03, fee: 0.02 } } };
  assert.deepEqual(runCosts(config, trade.run), costs);
  assert.equal(runCosts(config, "Development / Unknown"), null);
});

test("Level lines hold until the next confirmation and windows count back from the data end", () => {
  const levels = [
    { type: "high", pivot: 1, confirmed: 100, price: 5 },
    { type: "low", pivot: 2, confirmed: 120, price: 1 },
    { type: "high", pivot: 3, confirmed: 200, price: 6 },
  ];
  assert.deepEqual(levelSteps(levels, "high", 300), [{ time: 100, value: 5 }, { time: 200, value: 6 }, { time: 300, value: 6 }]);
  assert.deepEqual(levelSteps(levels, "low", 120), [{ time: 120, value: 1 }]);
  assert.equal(windowStart(at("2019-03-13T00:00:00Z"), 3), "2019-03-10T00:00:00Z");
  assert.equal(windowStart(at("2019-03-13T00:00:00Z"), null), undefined);
});
