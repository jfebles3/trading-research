import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { buildSync } from "esbuild";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const code = buildSync({
  entryPoints: [fileURLToPath(new URL("./allocation.tsx", import.meta.url))],
  platform: "node",
  bundle: true,
  format: "cjs",
  write: false,
  external: ["react", "react/jsx-runtime", "lucide-react"],
}).outputFiles[0].text;
const mod = { exports: {} };
new Function("require", "module", "exports", code)(require, mod, mod.exports);
const render = (run) =>
  renderToStaticMarkup(createElement(mod.exports.AllocationReport, { run }));

test("Allocation missing and damaged reports never imply zero performance", () => {
  assert.match(render({}), /No allocation comparison saved/);
  assert.match(render({ error: "Damaged report" }), /Damaged report/);
  assert.match(render({ synthetic: false }), /No allocation comparison saved/);
});

test("Synthetic reports render stacked weights, turnover and two comparisons", () => {
  const day = {
    date: "2020-01-01",
    cash: 10,
    equity: 1000,
    fees: 1,
    turnover: 0.5,
    weights: [0.49, 0.5],
    concentration: 0.4901,
  };
  const data = JSON.parse(
    JSON.stringify({
      synthetic: true,
      seed: 1,
      shock: "2020-01-02",
      assets: ["A", "B"],
      policy: {
        cash: 1000,
        fee_bps: 5,
        lot: 1,
        cap_bps: 6000,
        lookback: 5,
        interval: 3,
      },
      risk: [day],
      equal: [day],
    }),
  );
  const html = render(data);
  assert.match(html, /Synthetic data/);
  assert.match(html, /Stacked closing portfolio weights/);
  assert.match(html, /Daily gross turnover/);
  assert.equal(
    html.match(/Inverse volatility versus Equal budget over time/g)?.length,
    2,
  );
  assert.match(html, /49.00%/);
  assert.match(html, /Concentration/);
});
