// Run with Node against the generated synthetic report. No browser or network.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {runInNewContext} from "node:vm";

const html = readFileSync(process.argv[2], "utf8");
assert.match(html, /SYNTHETIC DEMO/);
const elements = {};
let options = 0;
const ctx = {};
for (const name of ["beginPath", "moveTo", "lineTo", "stroke", "fillRect", "arc",
                    "clearRect", "setLineDash", "fillText", "fill", "scale"]) {
    ctx[name] = (...args) => {
        for (const v of args) if (typeof v === "number") assert.ok(Number.isFinite(v));
    };
}
const document = {
    getElementById(id) {
        return elements[id] ??= {
            selectedIndex: 0, clientWidth: 1000, style: {},
            getContext: () => ctx, add: () => options++
        };
    }
};
runInNewContext(html.split("<script>")[1].split("</script>")[0],
                {window: {}, document, Option: class {}});
assert.equal(options, 24);
for (let i = 0; i < options; i++) {
    elements.run.selectedIndex = i;
    elements.run.onchange();
    elements.curve.onpointermove({offsetX: 200});
    assert.match(elements.balance.textContent, /USD/);
    if (elements.price.style.display !== "none") {
        elements.price.onpointermove({offsetX: 200});
        assert.match(elements.quote.textContent, /UTC/);
    }
}
console.log("All 24 synthetic report selections and hover handlers passed.");
