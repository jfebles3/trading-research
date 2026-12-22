import test from "node:test";
import assert from "node:assert/strict";
import { routes, resolve, workspaces } from "./routes.ts";
import { compareCurves } from "./comparison.ts";

test("The desk and health view join all fourteen original destinations", () => {
  assert.equal(workspaces.length, 6);
  assert.equal(resolve("").page, "Command Desk");
  assert.equal(resolve("#/missing").page, "Command Desk");
  assert.equal(resolve("#/validation/calendar").page, "Calendar");
  assert.equal(resolve("#/validation/walk-forward").page, "Walk-forward");
  assert.equal(resolve("#/validation/stress-tests").page, "Stress tests");
  assert.equal(resolve("#/validation/checkpoints").page, "Checkpoints");
  assert.equal(resolve("#/ai/ai-trial").workspace.title, "Research Lab");
  assert.equal(resolve("#/research/quant-research").page, "Quant research");
  assert.equal(
    resolve("#/portfolio/strategy-manager").page,
    "Strategy Manager",
  );
  assert.equal(resolve("#/ai/strategy-manager").page, "Strategy Manager");
  assert.equal(resolve("#/gold/gold-data").page, "Gold data");
  assert.equal(resolve("#/gold/gold-charts").page, "Gold charts");
  assert.equal(resolve("#/gold/gold-charts").workspace.title, "Gold Desk");
  assert.equal(resolve("#/gold/gold-charts").index, 5);
  assert.equal(resolve("#/gold").page, "Command Desk");
  const original = [
    "Overview",
    "Market",
    "Quant Lab",
    "Calendar",
    "Strategies",
    "Backtesting",
    "Forward testing",
    "AI trial",
    "AI research",
    "Paper trading",
    "History",
    "Archived study",
    "Intraday CSV",
    "Settings",
    "Walk-forward",
    "Stress tests",
    "Checkpoints",
  ];
  assert.deepEqual(
    routes.map((r) => r.page).sort(),
    [
      ...original,
      "Command Desk",
      "Data & Health",
      "Strategy Manager",
      "Simulation books",
      "Allocation",
      "Models",
      "Quant research",
      "Shared memory",
      "Gold data",
      "Gold charts",
    ].sort(),
  );
  for (const route of routes) assert.equal(resolve(route.hash), route);
});

test("Returns use the ending open and the first shared valuation as baseline", () => {
  const run = [100, 200, 300].map((v, i) => ({
    date: "2026-01-0" + (i + 5),
    "Equal portfolio": v,
  }));
  const trial = [
    { date: "2026-01-05", valued_at: "2026-01-06T00:00:00", AI: 20, SPY: 80 },
    { date: "2026-01-06", valued_at: "2026-01-07", AI: 15, SPY: 100 },
  ];
  assert.deepEqual(compareCurves(run, trial), [
    { date: "2026-01-06", "Equal portfolio": 0, "AI trial": 0, SPY: 0 },
    { date: "2026-01-07", "Equal portfolio": 50, "AI trial": -25, SPY: 25 },
  ]);
  assert.deepEqual(compareCurves(run.slice(0, 2), trial), []);
  assert.deepEqual(
    compareCurves(
      run.map((r) => ({ ...r, "Equal portfolio": null })),
      trial,
    ),
    [],
  );
  assert.deepEqual(compareCurves(run, []), []);
});
