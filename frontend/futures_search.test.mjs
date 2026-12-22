import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

const source = readFileSync(new URL("./futures/search.js", import.meta.url), "utf8");
const html = readFileSync(new URL("./futures/index.html", import.meta.url), "utf8");

function harness(fetchImpl) {
  const element = () => ({
    children: [],
    textContent: "",
    hidden: false,
    disabled: false,
    append(...kids) {
      this.children.push(...kids);
    },
    replaceChildren(...kids) {
      this.children = kids;
      this.redraws = (this.redraws || 0) + 1;
    },
    setAttribute() {},
    addEventListener(type, handler) {
      this[type] = handler;
    },
    focus() {
      document.activeElement = this;
    },
  });
  const fields = Object.fromEntries([...html.matchAll(/ id="([^"]+)"/g)].map((m) => [m[1], element()]));
  fields["search-stop"].hidden = true;
  const document = { getElementById: (id) => fields[id], createElement: element, activeElement: null };
  const timers = [];
  runInNewContext(source, {
    document,
    fetch: fetchImpl,
    setTimeout: (fn, ms) => timers.push({ fn, ms }) && timers.length,
    clearTimeout: (id) => id && (timers[id - 1].fn = null),
  });
  const next = () => timers.filter((t) => t.fn).at(-1);
  return { fields, document, timers, next };
}

const settle = () => new Promise((resolve) => setImmediate(resolve));
const outcomes = (n = 0) => ({ "made money after costs": n, "too few trades": 5 });
const market = (root, over = {}) => ({
  root, state: "ready", done: 0, total: 1000, minutes_left: null, outcomes: {}, stage: "search",
  results: [], error: null, ...over,
});
const ok = (markets) => ({ ok: true, json: async () => ({ routing: false, markets }) });
const text = (el) => [el.textContent, ...el.children.map(text)].join("|");
const result = (over = {}) => ({
  text: "Follow a strong 30-minute move", label: "trend-30", passed: false, reasons: ["lost money later"],
  search: 5000, check: -1200, search_trades: 80, check_trades: 40, ...over,
});

test("ready: start button on, stop hidden, rule count shown", async () => {
  const calls = [];
  const { fields, next } = harness(async (url) => (calls.push(url), ok([market("MNQ"), market("MGC")])));
  await settle();
  assert.deepEqual(calls, ["/api/search/status"]);
  assert.equal(fields["search-start"].disabled, false);
  assert.equal(fields["search-start"].textContent, "Start big search");
  assert.equal(fields["search-stop"].hidden, true);
  assert.match(text(fields["search-markets"]), /Not started\. 1,000 rules to test\./);
  assert.equal(next(), undefined, "no polling when nothing runs");
});

test("running shows minutes left, polls every 3 s, keeps list when unchanged", async () => {
  const running = [market("MNQ", { state: "running", done: 250, outcomes: outcomes(2), minutes_left: 12 }), market("MGC", { state: "finished" })];
  const { fields, next } = harness(async () => ok(running));
  await settle();
  assert.match(text(fields["search-markets"]), /250 of 1,000 rules tested · about 12 min left/);
  assert.match(text(fields["search-markets"]), /2 made money after costs/);
  assert.equal(fields["search-start"].textContent, "Searching…");
  assert.equal(fields["search-start"].disabled, true);
  assert.equal(fields["search-stop"].hidden, false);
  assert.equal(next().ms, 3000);
  next().fn();
  await settle();
  assert.equal(fields["search-markets"].redraws, 1, "same data is not redrawn");
});

test("stopped with error keeps Continue enabled even if the other market runs", async () => {
  const { fields } = harness(async () =>
    ok([market("MNQ", { state: "stopped", done: 400, error: "No internet" }), market("MGC", { state: "running", done: 10 })]));
  await settle();
  assert.match(text(fields["search-markets"]), /Stopped by a problem: No internet\. 400 of 1,000 rules tested\. Progress is saved\./);
  assert.equal(fields["search-start"].textContent, "Continue big search");
  assert.equal(fields["search-start"].disabled, false);
  assert.equal(fields["search-stop"].hidden, false);
});

test("finished with none passed", async () => {
  const { fields } = harness(async () =>
    ok([market("MNQ", { state: "finished", done: 1000, results: [result()] }), market("MGC", { state: "finished", done: 1000 })]));
  await settle();
  const all = text(fields["search-markets"]);
  assert.match(all, /Finished\. None survived the check on later years\./);
  assert.match(all, /Finished\. No rule was good enough to check on later years\./);
  assert.match(all, /Failed: Follow a strong 30-minute move/);
  assert.match(all, /Why it failed: lost money later\./);
  assert.match(all, /Later years -\$12 \(40 trades\)/);
  assert.equal(fields["search-start"].textContent, "Big search finished");
  assert.equal(fields["search-start"].disabled, true);
});

test("finished with one passed", async () => {
  const { fields } = harness(async () =>
    ok([market("MNQ", { state: "finished", done: 1000, results: [result({ passed: true, reasons: [], check: 3400 })] }), market("MGC")]));
  await settle();
  const all = text(fields["search-markets"]);
  assert.match(all, /Finished\. 1 passed the check\./);
  assert.match(all, /Passed: Follow a strong/);
  assert.match(all, /Later years \+\$34 \(40 trades\)/);
  assert.doesNotMatch(all, /Why it failed/);
});

test("a click during a poll is queued and sent after it, not lost", async () => {
  const calls = [];
  let release;
  const { fields } = harness((url) => {
    calls.push(url);
    if (calls.length === 1) return new Promise((resolve) => (release = () => resolve(ok([market("MNQ")]))));
    return Promise.resolve(ok([market("MNQ", { state: "running" })]));
  });
  await fields["search-start"].click();
  fields["search-start"].click();
  assert.deepEqual(calls, ["/api/search/status"]);
  release();
  await settle();
  await settle();
  assert.deepEqual(calls, ["/api/search/status", "/api/search/start"]);
  assert.equal(fields["search-stop"].hidden, false);
});

test("server error shows a message, retries in 10 s, then recovers", async () => {
  let fail = true;
  const { fields, next } = harness(async () =>
    fail ? { ok: false, json: async () => ({ error: "Data is busy" }) } : ok([market("MNQ")]));
  await settle();
  assert.equal(fields["search-message"].textContent, "Search unavailable. Data is busy Trying again soon.");
  assert.equal(next().ms, 10000);
  fail = false;
  next().fn();
  await settle();
  assert.equal(fields["search-message"].textContent, "");
  assert.equal(fields["search-start"].disabled, false);
  assert.equal(next(), undefined);
});

test("focus moves to the list when the focused Stop button disappears", async () => {
  let state = "running";
  const { fields, document, next } = harness(async () => ok([market("MNQ", { state })]));
  await settle();
  document.activeElement = fields["search-stop"];
  state = "finished";
  next().fn();
  await settle();
  assert.equal(document.activeElement, fields["search-markets"]);
});

test("page wires the section and the script", () => {
  assert.match(html, /<script defer src="\/search\.js"><\/script>/);
  for (const id of ["search-start", "search-stop", "search-message", "search-markets"]) assert.match(html, new RegExp(`id="${id}"`));
  assert.match(html, /id="search-message" role="status"/);
});
