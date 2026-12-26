import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

const source = readFileSync(new URL("./futures/prop.js", import.meta.url), "utf8");
const html = readFileSync(new URL("./futures/index.html", import.meta.url), "utf8");

function harness(fetchImpl) {
  const element = () => ({
    children: [],
    textContent: "",
    disabled: false,
    append(...kids) {
      this.children.push(...kids);
    },
    replaceChildren(...kids) {
      this.children = kids;
    },
    addEventListener(type, handler) {
      this[type] = handler;
    },
  });
  const fields = Object.fromEntries([...html.matchAll(/ id="([^"]+)"/g)].map((m) => [m[1], element()]));
  const document = { getElementById: (id) => fields[id], createElement: element };
  const calls = [];
  runInNewContext(source, {
    document,
    fetch: (url, opts) => (calls.push({ url, opts }), fetchImpl(url, opts)),
  });
  return { fields, calls };
}

const settle = () => new Promise((resolve) => setImmediate(resolve));
const text = (el) => [el.textContent, ...el.children.map(text)].join("|");
const sim = (over = {}) => ({
  paths: 500, horizon: 252, sessions: 1000, attempts: 1200, pass_rate: 0.31, payout_chance: 0.42,
  profit_chance: 0.37, mean_net_cents: 1234500, median_net_cents: -50000, p5_net_cents: -900000,
  p95_net_cents: 4000000, mean_fees_cents: 210000, mean_received_cents: 180000, failed_per_path: 2.1,
  closed_per_path: 0.456, median_first_payout: 38, ...over,
});
const answer = (over = {}) => ({
  rules: { name: "Topstep 50K, standard payouts", checked: "2026-12-25" }, result: sim(),
  control: sim({ mean_net_cents: -200000, median_first_payout: null }), verdict: "Loses money after fees.",
  routing: false, assumed: true, ...over,
});
const ok = (value) => ({ ok: true, json: async () => value });
const fill = (fields) => {
  Object.assign(fields["prop-win"], { value: "45" });
  Object.assign(fields["prop-reward"], { value: "1.5" });
  Object.assign(fields["prop-stop"], { value: "20" });
  Object.assign(fields["prop-micros"], { value: "5" });
  Object.assign(fields["prop-path"], { value: "standard" });
  Object.assign(fields["prop-daily"], { checked: true });
};
const submit = (fields) => {
  let prevented = false;
  fields["prop-form"].submit({ preventDefault: () => (prevented = true) });
  return () => prevented;
};

test("page: section sits before Big search, labelled inputs, deferred script", () => {
  assert.match(html, /<script defer src="\/prop\.js"><\/script>/);
  assert.ok(html.indexOf('aria-labelledby="prop-title"') < html.indexOf('aria-labelledby="search-title"'));
  assert.match(html, /<h2 id="prop-title">Prop firm simulator<\/h2>/);
  assert.match(html, /nothing here uses real prices or places orders/i);
  assert.match(html, /<form id="prop-form"/);
  assert.match(html, /id="prop-message" role="status"/);
  assert.match(html, /id="prop-result" class="connection-grid" aria-label="Simulator result"/);
  for (const id of ["prop-win", "prop-reward", "prop-stop", "prop-micros", "prop-path", "prop-daily"]) {
    assert.match(html, new RegExp(`<label[^>]*>[^<]*<(?:input|select) id="${id}"`), `${id} is labelled`);
  }
  assert.match(html, /id="prop-win"[^>]*value="45"/);
  assert.match(html, /id="prop-reward"[^>]*value="1\.5"/);
  assert.match(html, /id="prop-stop"[^>]*value="20"/);
  assert.match(html, /id="prop-micros"[^>]*value="5"/);
  assert.match(html, /id="prop-daily"[^>]*checked/);
  assert.match(html, /<button type="submit" id="prop-run" class="run-button">Run simulator<\/button>/);
});

test("no request on load", async () => {
  const { calls, fields } = harness(async () => ok(answer()));
  await settle();
  assert.equal(calls.length, 0);
  assert.equal(fields["prop-result"].children.length, 0);
});

test("sends exactly the form numbers, path and daily flag", async () => {
  const { fields, calls } = harness(async () => ok(answer()));
  fill(fields);
  fields["prop-path"].value = "consistency";
  fields["prop-daily"].checked = false;
  fields["prop-reward"].value = "2.5";
  const prevented = submit(fields);
  await settle();
  assert.equal(prevented(), true);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "/api/prop/run");
  assert.equal(calls[0].opts.method, "POST");
  assert.deepEqual(JSON.parse(calls[0].opts.body), {
    win: 45, reward: 2.5, stop: 20, micros: 5, path: "consistency", daily: false,
  });
});

test("renders verdict, two-column table, rules note and re-enables the button", async () => {
  const { fields } = harness(async () => ok(answer()));
  fill(fields);
  submit(fields);
  await settle();
  const all = text(fields["prop-result"]);
  assert.match(all, /Loses money after fees\./);
  assert.match(all, /Measure\|This record\|Same record, no edge/);
  assert.match(all, /Average net per year\|\+\$12,345\|-\$2,000/);
  assert.match(all, /Middle year\|-\$500\|/);
  assert.match(all, /Bad year \(1 in 20\)\|-\$9,000/);
  assert.match(all, /Chance of a profitable year\|37%/);
  assert.match(all, /Chance of any payout\|42%/);
  assert.match(all, /Evaluations passed\|31%/);
  assert.match(all, /Funded accounts lost per year\|0\.46/);
  assert.match(all, /Average fees\|\$2,100/);
  assert.match(all, /Average received\|\$1,800/);
  assert.match(all, /Typical first payout\|38 sessions\|None/);
  assert.match(all, /Rules: Topstep 50K, standard payouts, read on 2026-12-25\. The firm can change them\. One trade per session, 252 sessions per year\./);
  assert.equal(fields["prop-message"].textContent, "");
  assert.equal(fields["prop-run"].disabled, false);
  assert.equal(fields["prop-run"].textContent, "Run simulator");
});

test("button is disabled while running and a second submit sends nothing", async () => {
  let finish;
  const { fields, calls } = harness(() => new Promise((resolve) => (finish = () => resolve(ok(answer())))));
  fill(fields);
  submit(fields);
  submit(fields);
  assert.equal(fields["prop-run"].disabled, true);
  assert.equal(fields["prop-run"].textContent, "Simulating…");
  assert.equal(fields["prop-message"].textContent, "Simulating…");
  assert.equal(calls.length, 1);
  finish();
  await settle();
  assert.equal(fields["prop-run"].disabled, false);
  assert.equal(fields["prop-run"].textContent, "Run simulator");
});

test("server error shows its message and re-enables the button", async () => {
  const { fields } = harness(async () => ({ ok: false, json: async () => ({ error: "Win rate must be 1 to 99." }) }));
  fill(fields);
  submit(fields);
  await settle();
  assert.equal(fields["prop-message"].textContent, "Win rate must be 1 to 99.");
  assert.equal(fields["prop-run"].disabled, false);
  assert.equal(fields["prop-run"].textContent, "Run simulator");
  assert.equal(fields["prop-result"].children.length, 0);
});

test("network failure and non-JSON error also re-enable the button", async () => {
  const { fields } = harness(async () => { throw new Error("Failed to fetch"); });
  fill(fields);
  submit(fields);
  await settle();
  assert.equal(fields["prop-message"].textContent, "Failed to fetch");
  assert.equal(fields["prop-run"].disabled, false);
});

test("routing guard: an answer that is not routing=false is rejected", async () => {
  const { fields } = harness(async () => ok(answer({ routing: true })));
  fill(fields);
  submit(fields);
  await settle();
  assert.equal(fields["prop-message"].textContent, "Unexpected answer from the app.");
  assert.equal(fields["prop-result"].children.length, 0);
  assert.equal(fields["prop-run"].disabled, false);
});
