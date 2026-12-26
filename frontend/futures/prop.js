(() => {
  "use strict";
  const field = id => document.getElementById(id);
  const el = (tag, text = "") => {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  };
  const money = cents => (cents < 0 ? "-$" : "+$") + Math.abs(Math.round(cents / 100)).toLocaleString("en-US");
  const usd = cents => (cents < 0 ? "-$" : "$") + Math.abs(Math.round(cents / 100)).toLocaleString("en-US");
  const pct = share => Math.round(share * 100) + "%";
  const button = field("prop-run");
  const rows = [
    ["Average net per year", r => money(r.mean_net_cents)],
    ["Middle year", r => money(r.median_net_cents)],
    ["Bad year (1 in 20)", r => money(r.p5_net_cents)],
    ["Chance of a profitable year", r => pct(r.profit_chance)],
    ["Chance of any payout", r => pct(r.payout_chance)],
    ["Evaluations passed", r => pct(r.pass_rate)],
    ["Funded accounts lost per year", r => r.closed_per_path.toFixed(2)],
    ["Average fees", r => usd(r.mean_fees_cents)],
    ["Average received", r => usd(r.mean_received_cents)],
    ["Typical first payout", r => (r.median_first_payout == null ? "None" : r.median_first_payout + " sessions")],
  ];

  function row(cells, tag = "td") {
    const tr = el("tr");
    cells.forEach(text => tr.append(el(tag, text)));
    return tr;
  }

  function show(value) {
    if (value.routing !== false || !value.result || !value.control) throw new Error("Unexpected answer from the app.");
    const body = el("tbody");
    rows.forEach(([label, format]) => body.append(row([label, format(value.result), format(value.control)])));
    const head = el("thead");
    head.append(row(["Measure", "This record", "Same record, no edge"], "th"));
    const table = el("table");
    table.append(head, body);
    const wrap = el("div");
    wrap.className = "table-wrap";
    wrap.append(table);
    const note = el("p", "Rules: " + value.rules.name + ", read on " + value.rules.checked +
      ". The firm can change them. One trade per session, 252 sessions per year.");
    field("prop-result").replaceChildren(el("h3", value.verdict), wrap, note);
  }

  function setMessage(text) {
    const box = field("prop-message");
    if (box.textContent !== text) box.textContent = text;
  }

  async function run() {
    if (button.disabled) return;
    button.disabled = true;
    button.textContent = "Simulating…";
    setMessage("Simulating…");
    field("prop-result").replaceChildren();
    try {
      const payload = {
        win: Number(field("prop-win").value),
        reward: Number(field("prop-reward").value),
        stop: Number(field("prop-stop").value),
        micros: Number(field("prop-micros").value),
        path: field("prop-path").value,
        daily: field("prop-daily").checked,
      };
      const response = await fetch("/api/prop/run", {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload),
      });
      const value = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(value.error || "The app did not answer.");
      show(value);
      setMessage("");
    } catch (error) {
      setMessage(error.message || "The simulator did not run.");
    } finally {
      button.disabled = false;
      button.textContent = "Run simulator";
    }
  }

  field("prop-form").addEventListener("submit", event => {
    event.preventDefault();
    run();
  });
})();
