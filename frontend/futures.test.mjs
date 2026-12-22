import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

// Exercise the desktop rendering contract without installing a browser or DOM package.
const source = (name) =>
  readFileSync(new URL("./futures/" + name, import.meta.url), "utf8");

test("switching contracts clears stale fills and an unsafe response stays hidden", async () => {
  const element = () => ({
    children: [],
    append(child) {
      this.children.push(child);
    },
    replaceChildren() {
      this.children = [];
    },
    classList: { add() {}, remove() {}, toggle() {} },
    setAttribute() {},
    addEventListener(type, handler) {
      this[type] = handler;
    },
  });
  const html = source("index.html");
  const fields = Object.fromEntries(
    [...html.matchAll(/ id="([^"]+)"/g)].map((m) => [m[1], element()]),
  );
  const cards = [...html.matchAll(/data-market="([^"]+)"/g)].map((m) => ({
    ...element(),
    dataset: { market: m[1] },
  }));
  assert.deepEqual(
    cards.map((c) => c.dataset.market),
    ["MNQ", "MGC"],
  );
  const canvas = fields["balance-chart"];
  canvas.parentElement = element();
  canvas.getBoundingClientRect = () => ({ width: 700, height: 200 });
  let drawn = 0;
  canvas.getContext = () =>
    new Proxy(
      {},
      {
        get: (_, key) => () => {
          if (key === "arc") drawn++;
        },
      },
    );
  let routing = false;
  const markets = ["MNQH27", "MGCJ27"].map((symbol) => ({
    root: symbol.slice(0, 3),
    symbol,
    name: symbol,
    synthetic: true,
    tick_cents: 50,
    starting_cents: 50000,
    ending_cents: 49900,
    net_cents: -100,
    bars: [],
    costs: { fee_cents: 50, spread_ticks: 2, slippage_ticks: 1 },
    control_cents: 0,
    baseline_cents: -100,
    stressed_cents: -200,
    drawdown_cents: 100,
    fills: [1, -1].map((quantity, i) => ({
      symbol,
      quantity,
      price_ticks: 1200,
      at: "2027-01-04T14:0" + i + ":00Z",
      fee_cents: 50,
      balance_cents: 49950 - i * 50,
    })),
  }));
  runInNewContext(source("app.js"), {
    window: element(),
    document: {
      getElementById: (id) => fields[id],
      querySelectorAll: () => cards,
      createElement: element,
    },
    fetch: async (url, options) => {
      assert.equal(url, "/api/futures");
      assert.equal(options.body, "{}");
      return {
        ok: true,
        json: async () => ({ synthetic: true, routing, markets }),
      };
    },
  });
  const run = fields["run-replay"];
  await run.click();
  assert.equal(fields["contract-symbol"].textContent, "MNQH27");
  assert.equal(fields["fills-body"].children.length, 2);
  assert.equal(drawn, 3);
  cards[1].click();
  assert.equal(fields["checks"].hidden, true);
  await run.click();
  assert.equal(fields["contract-symbol"].textContent, "MGCJ27");
  assert.equal(fields["ending-balance"].textContent, "$499.00");
  routing = true;
  await run.click();
  assert.equal(fields["checks"].hidden, true);
  assert.equal(fields["message"].hidden, false);
  assert.equal(fields["ending-balance"].textContent, "—");
});
