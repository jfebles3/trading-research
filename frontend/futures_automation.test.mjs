import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

const source = readFileSync(
  new URL("./futures/automation.js", import.meta.url),
  "utf8",
);
const html = readFileSync(
  new URL("./futures/index.html", import.meta.url),
  "utf8",
);

function harness(fetchImpl) {
  const element = () => ({
    children: [],
    textContent: "",
    hidden: false,
    disabled: false,
    value: "",
    className: "",
    classList: { add() {}, remove() {}, toggle() {} },
    append(child) {
      this.children.push(child);
    },
    replaceChildren() {
      this.children = [];
    },
    setAttribute(name, value) {
      this[name] = value;
    },
    addEventListener(type, handler) {
      this[type] = handler;
    },
    querySelector() {
      return element();
    },
    getBoundingClientRect() {
      return { width: 700, height: 190 };
    },
    getContext() {
      return new Proxy({}, { get: () => () => {} });
    },
  });
  const fields = Object.fromEntries(
    [...html.matchAll(/ id="([^"]+)"/g)].map((match) => [match[1], element()]),
  );
  for (const match of html.matchAll(/<[^>]*\bid="([^"]+)"[^>]*\bhidden[^>]*>/g))
    fields[match[1]].hidden = true;
  const markets = ["MNQ", "MGC"].map((root) => ({
    ...element(),
    dataset: { researchMarket: root },
  }));
  fields["research-chart"].parentElement = element();
  const window = element();
  window.devicePixelRatio = 1;
  runInNewContext(source, {
    window,
    document: {
      getElementById: (id) => fields[id],
      querySelectorAll: () => markets,
      createElement: element,
    },
    fetch: fetchImpl,
    ResizeObserver: class {
      observe() {}
    },
  });
  return { fields, markets };
}

const report = (overrides = {}) => ({
  synthetic: true,
  routing: false,
  id: "cycle-1",
  markets: [
    {
      root: "MNQ",
      winner: "ORB 5m",
      trials: 12,
      folds: [
        {
          train_start: 0,
          train_end: 19,
          test_start: 20,
          test_end: 29,
          chosen: "ORB 5m",
          is_sharpe: null,
          oos_sharpe: 0.2,
        },
      ],
      efficiency: -0.25,
      dsr: 0.6,
      oos: [100, -30, 50],
      shuffle: { p95_drawdown_cents: 140 },
      bootstrap: { p95_drawdown_cents: 175 },
      sensitivity: [{ name: "Opening range 10m", net_cents: -40 }],
      stress_cents: 150,
      final_cents: 120,
      verdict: "Review",
      reasons: ["Small sample"],
      forward: [
        {
          date: "2026-12-22",
          net_cents: 25,
          r_multiple: 0.5,
          reason: "Paper simulation",
        },
      ],
      status: "complete",
    },
    {
      root: "MGC",
      winner: "Fixed long",
      trials: 1,
      folds: [],
      efficiency: null,
      dsr: null,
      oos: [],
      shuffle: { p95_drawdown_cents: 0 },
      bootstrap: { p95_drawdown_cents: 0 },
      sensitivity: [],
      stress_cents: 0,
      final_cents: null,
      verdict: "Not evaluated",
      reasons: [],
      forward: [],
      status: "pending",
    },
  ],
  portfolio: { net_cents: 120, drawdown_cents: 175, paused: false },
  ...overrides,
});

test("loads saved synthetic report, switches market and runs a fresh cycle", async () => {
  const calls = [];
  const fetch = async (url, options) => {
    calls.push([url, JSON.parse(options.body)]);
    if (url.endsWith("/status"))
      return {
        ok: true,
        json: async () => ({
          report: report(),
          history: [{ id: "cycle-1", created: "2026-12-22" }],
          paused: false,
        }),
      };
    if (url.endsWith("/run"))
      return {
        ok: true,
        json: async () => ({
          report: report({ id: "cycle-2" }),
          history: [{ id: "cycle-2", created: "2026-12-22" }],
          paused: false,
        }),
      };
    throw new Error(url);
  };
  const { fields, markets } = harness(fetch);
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(fields["research-results"].hidden, false);
  assert.equal(fields["research-winner"].textContent, "ORB 5m");
  assert.equal(fields["research-folds"].children.length, 1);
  assert.equal(fields["research-forward"].children.length, 1);
  assert.equal(fields["research-stress"].textContent, "$1.50");
  assert.equal(fields["research-shuffle"].textContent, "−$1.40");
  assert.equal(fields["research-bootstrap"].textContent, "−$1.75");
  markets[1].click();
  assert.equal(fields["research-results"].hidden, false);
  assert.equal(fields["research-winner"].textContent, "Fixed long");
  assert.equal(fields["research-dsr"].textContent, "Not available");
  markets[0].click();
  await fields["run-research"].click();
  assert.equal(
    fields["research-report-id"].textContent,
    "Report cycle-2 · saved synthetic run",
  );
  assert.deepEqual(
    calls.map(([url]) => url),
    ["/api/research/status", "/api/research/run"],
  );
});

test("daily mode reuses today's saved report, and pause does not change historical risk state", async () => {
  const id = "synthetic-" + new Date().toISOString().slice(0, 10);
  const calls = [];
  const { fields } = harness(async (url) => {
    calls.push(url);
    if (url.endsWith("/status"))
      return {
        ok: true,
        json: async () => ({ report: null, history: [], paused: false }),
      };
    if (url.endsWith("/run"))
      return {
        ok: true,
        json: async () => ({
          report: report({
            id,
            portfolio: { paused: true, net_cents: -100, drawdown_cents: 100 },
          }),
          paused: false,
          history: [{ id, created: "today" }],
        }),
      };
    return { ok: true, json: async () => ({ paused: url.endsWith("/pause") }) };
  });
  await new Promise((resolve) => setTimeout(resolve, 0));
  const daily = fields["auto-research"];
  daily.checked = true;
  await daily.change();
  await daily.change();
  assert.equal(fields["portfolio-paused"].textContent, "Paused");
  assert.equal(fields["run-research"].disabled, false);
  await fields["toggle-monitoring"].click();
  assert.equal(fields["run-research"].disabled, true);
  await fields["toggle-monitoring"].click();
  assert.equal(fields["portfolio-paused"].textContent, "Paused");
  assert.equal(fields["run-research"].disabled, false);
  assert.equal(calls.filter((url) => url.endsWith("/run")).length, 1);
});

test("unsafe report fails closed and paused status blocks cycle action", async () => {
  let runCalls = 0;
  const { fields } = harness(async (url) => {
    if (url.endsWith("/status"))
      return {
        ok: true,
        json: async () => ({
          report: report({ routing: true }),
          history: [],
          paused: true,
        }),
      };
    runCalls += 1;
    return { ok: true, json: async () => ({}) };
  });
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(fields["research-results"].hidden, true);
  assert.equal(fields["automation-message"].hidden, false);
  assert.equal(fields["run-research"].disabled, true);
  await fields["run-research"].click();
  assert.equal(runCalls, 0);
});
