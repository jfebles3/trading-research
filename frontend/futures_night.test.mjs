import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";

const read = name => readFileSync(new URL("./futures/" + name, import.meta.url), "utf8");
const [html, js, charts] = ["night.html", "night.js", "charts.js"].map(read);
const scout = read("scout.js");
const scoutCss = read("scout.css");

test("every element the script asks for exists once, and nothing breaks the page's security policy", () => {
  const ids = [...html.matchAll(/ id="([^"]+)"/g)].map(m => m[1]);
  assert.equal(new Set(ids).size, ids.length);
  for (const [, id] of js.matchAll(/\$\("([^"]+)"\)/g)) assert.ok(ids.includes(id), id);
  assert.doesNotMatch(html, / style=| on\w+=|<script(?![^>]*src=)/);
  assert.doesNotMatch(js + charts, /innerHTML|https?:/);
});

test("every check in the lab and the weekly study has a picture", () => {
  const Charts = new Function("matchMedia", "document", "getComputedStyle", charts + "\nreturn Charts;")(() => ({matches: true}), {}, () => ({}));
  const python = ["lab.py", "evidence.py"].map(f => readFileSync(new URL("../trading_research/futures/" + f, import.meta.url), "utf8"));
  const names = [...python[0].match(/^CHECKS = \(([\s\S]*?)\)/m)[1].matchAll(/"([^"]+)"/g), ...python[1].match(/checks = \([\s\S]*?\n    scores/)[0].matchAll(/\("([A-Z][^"]+)",/g)].map(m => m[1]);
  assert.ok(names.length >= 18);
  for (const name of names) assert.equal(typeof Charts.pictures[name], "function", name);
});

test("the nearby settings picture draws one bar for each setting", () => {
  let bars = 0;
  const g = new Proxy({roundRect: () => bars++}, {get: (o, k) => o[k] ?? (() => ({width: 0}))});
  const Charts = new Function("matchMedia", "document", "getComputedStyle", charts + "\nreturn Charts;")(() => ({matches: true}), {}, () => ({getPropertyValue: () => "#fff"}));
  Charts.pictures["Nearby settings work"]({nearby: [100, -50, 20]})(g, 300, 200, 1);
  assert.equal(bars, 3);
});

test("money reads the same everywhere", () => {
  const Charts = new Function("matchMedia", "document", "getComputedStyle", charts + "\nreturn Charts;")(() => ({matches: true}), {}, () => ({}));
  assert.deepEqual([1234, -50, 0].map(Charts.money), ["+$1,234", "−$50", "$0"]);
});

test("columns sort by the number a cell starts with", () => {
  const rank = new Function(js.match(/  function rank[\s\S]*?\n  }/)[0] + "return rank;")();
  const cells = ["+$1,234", "−$50", "-$3.20", "$0", "61%, needs 99%", "3 of 10", "No trades", ""];
  assert.deepEqual(cells.map(textContent => rank({textContent, dataset: {}})), [1234, -50, -3.2, 0, 61, 3, "No trades", ""]);
  assert.equal(rank({textContent: "Day 1, 9:33", dataset: {sort: "1573"}}), 1573);
});

test("historical replay reveals the signal, fills and result only at their bars", async () => {
  const nodes = {}, frames = [], window = {};
  const element = () => ({
    append() {}, replaceChildren() {}, addEventListener(name, handler) { this[name] = handler; },
    setAttribute(name, value) { if (name === "id") nodes[value] = this; },
    querySelector(selector) { return nodes[selector.slice(1)]; },
  });
  const document = {getElementById: () => element(), createElement: element};
  new Function("window", "document", "Charts", read("historical.js"))(window, document,
    {candles: options => options, paint: (_, options) => frames.push(options)});
  const bars = Array.from({length: 6}, (_, i) => ({at: new Date(i * 60000).toISOString(),
    open_ticks: 100, high_ticks: 105, low_ticks: 95, close_ticks: 101}));
  const result = {key: "one", trade_index: 0, routing: false, evidence_source: "reconstructed_and_verified", bars,
    indicators: [{start: 0, end: 1, label: "Level", kind: "line", low_ticks: 100, high_ticks: 100}],
    trade: {side: 1, entry: {at: bars[2].at, price_ticks: 103}, exit: {at: bars[4].at, price_ticks: 98},
      stop_price_ticks: 99, target_price_ticks: 110, net_cents: -400, marked_low_cents: -400, liquidation_low_cents: -500}};
  window.Historical.show({state: "finished", ideas: [{key: "one", trades: 1}]}, async () => result);
  await Promise.resolve();
  const scrub = value => nodes["hist-scrub"].input({target: {value}});
  assert.equal(frames.at(-1).bars.length, 2);
  assert.equal(frames.at(-1).marks.length, 1);
  assert.equal(frames.at(-1).lines.length, 0);
  scrub(2);
  assert.deepEqual(frames.at(-1).lines.map(l => l.price), [103, 99, 110]);
  assert.equal(frames.at(-1).trades.length, 0);
  scrub(4);
  assert.equal(frames.at(-1).trades[0].net, -400);
  scrub(0);
  assert.equal(frames.at(-1).marks.length, 0);
  let requested;
  window.Historical.show({state: "finished", ideas: [{key: "one", trades: 4}]},
    async (_, body) => { requested = body; return {...result, trade_index: 3}; }, "one", 3);
  assert.deepEqual(requested, {key: "one", index: 3});
  assert.equal(frames.at(-1).trades.length, 0);
  window.Historical.hide();
});

test("a forming bar starts at its open and ends as the real bar", () => {
  const Charts = new Function("matchMedia", "document", "getComputedStyle", charts + "\nreturn Charts;")(() => ({matches: true}), {}, () => ({}));
  for (const bar of [[100, 112, 96, 108], [100, 104, 88, 90], [100, 100, 100, 100]]) {
    assert.deepEqual(Charts.forming(bar, 0), [bar[0], bar[0], bar[0], bar[0]]);
    assert.deepEqual(Charts.forming(bar, 1), bar);
    for (let part = 0; part < 1; part += .05) {
      const [, up, down, close] = Charts.forming(bar, part);
      assert.ok(up <= bar[1] && down >= bar[2] && close <= up && close >= down);
    }
  }
});

test("Scout launch summary and overnight controls use the non-routing API", () => {
  assert.doesNotMatch(scout, /Write a proposal|proposalForm|scout\/add/);
  assert.match(html, /id="st-scout"/);
  assert.match(js, /Scout\.launchSummary\(call\)/);
  for (const route of ["scout/morning", "scout/configure", "scout/import"]) assert.ok(scout.includes(route), route);
  for (const field of ["routing", "enabled", "budget", "state", "started", "finished", "sources", "discovered", "duplicates", "tested", "promising", "blockers", "decisions", "recent"]) assert.ok(scout.includes(field), field);
  assert.match(scout, /budget\.min = "1"/);
  assert.match(scout, /budget\.max = "10"/);
  assert.match(scout, /20:00 and 06:00/);
  assert.match(scout, /app must be running/);
  assert.match(scout, /after restart/);
  assert.match(scout, /standing overnight schedule/);
  assert.match(scout, /Strategies per night/);
  assert.match(scout, /budget\.value = "10"/);
  assert.match(scout, /parsed\.protocol !== "https:"/);
  assert.match(scout, /noopener noreferrer/);
  assert.doesNotMatch(scout + scoutCss, /<script|innerHTML/);
});

test("Scout renders overnight counts and decisions without a manual proposal form", async () => {
  const element = () => ({
    children: [], append(...kids) { this.children.push(...kids); },
    replaceChildren(...kids) { this.children = kids; },
    setAttribute() {}, addEventListener() {}, removeAttribute() {},
  });
  const root = element(), window = {};
  const document = {getElementById: () => root, createElement: element};
  new Function("window", "document", "setInterval", scout)(window, document, () => 1);
  const summary = {enabled: true, sources: 17, tested: 4, discovered: 6, duplicates: 2,
    promising: [], blockers: ["Source unavailable"], decisions: ["Review changes"]};
  const call = async path => path === "scout/morning" ? summary : {items: [], cards: []};
  const contents = node => typeof node === "object" ? node.children.map(contents).join(" ") : String(node);
  await window.Scout.launchSummary(call);
  assert.match(contents(root), /4 tested.*1 blocker.*1 decision/);
  window.Scout.show(call);
  await new Promise(resolve => setImmediate(resolve));
  assert.match(contents(root), /Sources 17.*Tested 4.*Source unavailable.*Review changes/);
  assert.doesNotMatch(contents(root), /Write a proposal|object Object/);
});

test("the Scout button turns it on, then off, with the nightly limit", async () => {
  const made = [];
  const element = () => {
    const node = {children: [], append(...kids) { this.children.push(...kids); }, replaceChildren(...kids) { this.children = kids; },
      setAttribute() {}, removeAttribute() {}, addEventListener(type, run) { this[type] = run; }};
    made.push(node);
    return node;
  };
  const root = element(), window = {}, sent = [];
  new Function("window", "document", "setInterval", scout)(window, {getElementById: () => root, createElement: element}, () => 1);
  const summary = {enabled: false, budget: 7, blockers: [], decisions: [], promising: []};
  const settle = () => new Promise(resolve => setImmediate(resolve));
  window.Scout.show(async (path, body) => {
    if (path === "scout/configure") { sent.push(body); return {...summary, ...body}; }
    return path === "scout/morning" ? summary : {items: [], cards: []};
  });
  const power = made.find(node => node.children[0] === "Turn on Scout");
  assert.equal(power.disabled, true);
  await settle();
  assert.equal(power.disabled, false);
  power.click(); await settle();
  assert.equal(power.children[0], "Turn off Scout");
  power.click(); await settle();
  assert.equal(power.children[0], "Turn on Scout");
  assert.deepEqual(sent, [{enabled: true, budget: 7}, {enabled: false, budget: 7}]);
});
