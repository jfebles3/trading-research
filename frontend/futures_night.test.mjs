import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";

const read = name => readFileSync(new URL("./futures/" + name, import.meta.url), "utf8");
const [html, js, charts] = ["night.html", "night.js", "charts.js"].map(read);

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

test("money reads the same everywhere", () => {
  const Charts = new Function("matchMedia", "document", "getComputedStyle", charts + "\nreturn Charts;")(() => ({matches: true}), {}, () => ({}));
  assert.deepEqual([1234, -50, 0].map(Charts.money), ["+$1,234", "−$50", "$0"]);
});
