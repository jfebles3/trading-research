(() => {
  "use strict";
  const field = id => document.getElementById(id);
  async function request(action) {
    const response = await fetch("/api/connections/" + action, {
      method: "POST", headers: {"Content-Type":"application/json"}, body:"{}",
    });
    if (!response.ok) throw new Error("Local connection check unavailable");
    const value = await response.json();
    if (value.routing !== false) throw new Error("Unexpected route state");
    return value;
  }
  function showSearch(rows) {
    const names = {MNQ: "Nasdaq (MNQ)", MGC: "Gold (MGC)"};
    const states = {searching: "Searching", limit: "Paused: idea limit reached. Decide whether to continue.",
      "big search": "Paused while the big search is in use",
      passed: "Paused: an idea passed. It still needs the final exam."};
    field("idea-search").replaceChildren(...rows.map(row => {
      const box = document.createElement("div");
      const add = (tag, text) => { const el = document.createElement(tag); el.textContent = text; box.append(el); };
      add("h3", names[row.root]);
      add("p", (states[row.state] || "Paused") + " · " + row.added + " of " + row.limit + " new ideas used");
      if (row.problem) add("p", "Problem on " + row.problem.day + ": " + row.problem.text);
      if (!row.day) add("p", "No ideas yet.");
      else if (row.result) {
        add("p", "Last run " + row.day + ": " + row.result.verdict);
        row.result.ideas.forEach(idea => add("p", idea.label + ": " + idea.outcome + ". " + idea.rationale));
      } else add("p", "Last run " + row.day + ": no finished test. " + row.dropped + " unusable ideas dropped.");
      return box;
    }));
  }
  request("status").then(result => {
    showSearch(result.loop);
    field("provider-state").textContent = !result.databento_installed ? "Optional SDK missing" :
      result.key_present ? "Key present · access unverified" : "SDK installed · API key missing";
    field("paper-state").textContent = !result.broker_installed ? "IBKR SDK missing" :
      result.broker_configured ? "IBKR paper configured · connection unverified" : "IBKR paper account not configured";
    field("history-state").textContent = result.archive.map(row =>
      row.root + " " + row.ready + "/" + row.total + " years" + (row.pending ? " · " + row.pending + " pending" : "")
    ).join(" / ") || result.development.map(row =>
      row.root + " " + row.ready + "/" + row.planned + " sessions · " + row.pending + " pending" +
      (row.studied ? " · study saved" : "")
    ).join(" / ") || "No registered history";
    field("connection-state").textContent = "Databento " + (result.key_present ? "key present" : "key missing") + " · orders disabled";
  }).catch(() => { field("connection-state").textContent = "Local status unavailable"; });
  const button = field("test-execution");
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      const result = await request("rehearsal");
      if (result.synthetic !== true || result.halted || result.fills !== 4 || result.open_positions !== 0 ||
          result.unknown !== 0 || result.unprotected !== 0) throw new Error("Review required");
      field("execution-result").textContent = "Four local fills reconciled. Both markets flat. No broker contacted.";
    } catch {
      field("execution-result").textContent = "Execution check incomplete. Review the local journal.";
    } finally {
      button.disabled = false;
    }
  });
})();
