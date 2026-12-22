import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { buildSync } from "esbuild";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const code = buildSync({
  entryPoints: [fileURLToPath(new URL("./books.tsx", import.meta.url))],
  platform: "node",
  bundle: true,
  format: "cjs",
  write: false,
  external: ["react", "react/jsx-runtime", "lucide-react"],
}).outputFiles[0].text;
const mod = { exports: {} };
new Function("require", "module", "exports", code)(require, mod, mod.exports);
const render = (run) =>
  renderToStaticMarkup(createElement(mod.exports.BookReport, { run }));

test("Empty books show instructions without invented values", () => {
  assert.match(render(undefined), /No saved simulation sessions/);
});

test("Cumulative book bands reconcile to equity and keep cash categories separate", () => {
  const session = {
    date: "2020-01-02",
    equity_cents: 1500,
    unallocated_cents: 200,
    fees_cents: 4,
    books: {
      A: { equity_cents: 1000, reserved_cents: 100, free_cents: 250 },
      B: { equity_cents: 300, reserved_cents: 80, free_cents: 40 },
    },
    stale: ["XYZ"],
    exposure: {
      gross_cents: 830,
      gross_limit_cents: 800,
      top_symbol: "XYZ",
      top_symbol_cents: 830,
      symbol_limit_cents: 900,
    },
  };
  const names = ["A", "B"];
  assert.deepEqual(mod.exports.series([session], names), [
    { date: session.date, stack: [2, 12, 15], Reserved: 1.8, Free: 2.9 },
  ]);
  assert.throws(
    () => mod.exports.series([{ ...session, equity_cents: 1499 }], names),
    /disagree/,
  );
  const markup = render({
    synthetic: true,
    sessions: [session],
    summary: { partial: 0, rejected: 1 },
    reconciliation: { status: "ok" },
    attribution: { strategies: [] },
    correlation: {
      names,
      observations: 1,
      matrix: [
        [null, null],
        [null, null],
      ],
    },
  });
  for (const expected of [
    "Synthetic data",
    "Above limit",
    "Stale marks",
    "Strategy return correlation",
    "Stacked equity",
  ])
    assert.ok(markup.includes(expected), expected);
});
