import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { buildSync } from "esbuild";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const bundle = buildSync({
  entryPoints: [
    fileURLToPath(new URL("models.tsx", import.meta.url)),
  ],
  bundle: true,
  write: false,
  platform: "node",
  format: "cjs",
  external: ["react", "react/jsx-runtime"],
});
const component = {};
new Function("exports", "module", "require", bundle.outputFiles[0].text)(
  component,
  component,
  require,
);
const render = (result) =>
  renderToStaticMarkup(
    React.createElement(component.exports.ModelReport, { result }),
  );

test("Model report explains empty state and rejects unlabelled evidence", () => {
  assert.match(render({}), /No saved model forecasts/);
  assert.match(render({ rows: [{}] }), /unverified model report/);
});

test("Model report renders calibration, matched curves, input release timeline and synthetic warning", () => {
  const result = process.env.MODELS_DEMO
    ? JSON.parse(readFileSync(process.env.MODELS_DEMO, "utf8"))
    : {
        synthetic: true,
        brier: { probability: 0.25, baseline: 0.25 },
        calibration: [{ bin: 5, count: 1, predicted: 0.5, actual: 1 }],
        rows: [
          {
            date: "2020-01-02",
            Model: 10000,
            Baseline: 10000,
            probability: 0.5,
            baseline: 0.5,
            actual: 1,
            decision: "2020-01-02T15:00Z",
            entry: "2020-01-02T16:00Z",
            exit: "2020-01-02T20:00Z",
            latest_label: "2020-01-02T10:00Z",
            trained_through: "2020-01-01T15:00Z",
            released: "2020-01-04T10:00Z",
            sources: {
              Related: {
                value: 1,
                observed: "2020-01-02T12:00Z",
                available: "2020-01-02T14:00Z",
              },
            },
          },
        ],
      };
  const html = render(result);
  for (const token of [
    "Synthetic data",
    "Model versus Baseline over time",
    "<circle",
    "Input availability",
    "Related",
    "training label",
  ])
    assert.ok(html.includes(token), token);
  assert.doesNotMatch(html, /NaN|Infinity/);
});
