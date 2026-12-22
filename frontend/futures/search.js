(() => {
  "use strict";
  const field = id => document.getElementById(id);
  const names = {MNQ: "Nasdaq (MNQ)", MGC: "Gold (MGC)"};
  const money = cents => (cents < 0 ? "-$" : "+$") + Math.abs(Math.round(cents / 100)).toLocaleString("en-US");
  const count = value => value.toLocaleString("en-US");
  let timer, busy = false, queued = null, drawn = "";

  function headline(m) {
    if (m.state === "ready") return "Not started. " + count(m.total) + " rules to test.";
    if (m.state === "finished") {
      const passed = m.results.filter(r => r.passed).length;
      if (passed) return "Finished. " + passed + " passed the check. The final exam comes next and is not built yet.";
      return m.results.length ? "Finished. None survived the check on later years." :
        "Finished. No rule was good enough to check on later years.";
    }
    const progress = m.stage === "check" ? "Picking and checking the best rules" :
      count(m.done) + " of " + count(m.total) + " rules tested";
    if (m.state === "stopped") return (m.error ? "Stopped by a problem: " + m.error.replace(/[.\s]*$/, "") + "." : "Stopped.") + " " + progress + ". Progress is saved.";
    return progress + (m.stage === "search" && m.minutes_left ? " · about " + m.minutes_left + " min left" : "");
  }

  function market(m) {
    const box = document.createElement("div");
    const add = (tag, text, parent = box) => {
      const el = document.createElement(tag);
      el.textContent = text;
      parent.append(el);
      return el;
    };
    add("h3", names[m.root]);
    add("p", headline(m));
    if (m.state === "running" || m.state === "stopped") {
      const bar = add("progress", "");
      bar.max = m.total;
      bar.value = m.done;
      bar.setAttribute("aria-label", names[m.root] + " rules tested");
    }
    if (m.done) {
      add("p", "Search years: " + count(m.outcomes["made money after costs"] || 0) + " made money after costs, " +
        count(m.outcomes["made money before costs only"] || 0) + " only before costs, " +
        count(m.outcomes["lost money before costs"] || 0) + " lost anyway, " +
        count(m.outcomes["too few trades"] || 0) + " traded too rarely.");
    }
    if (m.results.length) {
      const list = add("ol", "");
      m.results.forEach(r => {
        const item = add("li", "", list);
        add("strong", (r.passed ? "Passed: " : "Failed: ") + r.text, item);
        add("p", "Search years " + money(r.search) + " (" + r.search_trades + " trades). Later years " +
          money(r.check) + " (" + r.check_trades + " trades)." +
          (r.reasons.length ? " Why it failed: " + r.reasons.join(", ") + "." : ""), item);
        item.title = r.label;
      });
    }
    return box;
  }

  function show(value) {
    if (value.routing !== false || !Array.isArray(value.markets)) throw new Error("Unexpected answer from the app.");
    const running = value.markets.some(m => m.state === "running");
    const open = value.markets.some(m => m.state === "ready" || m.state === "stopped");
    const start = field("search-start"), stop = field("search-stop");
    // Re-draw only when something changed, so a screen reader is not interrupted every 3 s.
    const shape = JSON.stringify(value.markets);
    if (shape !== drawn) {
      drawn = shape;
      field("search-markets").replaceChildren(...value.markets.map(market));
    }
    start.disabled = !open;
    start.textContent = value.markets.some(m => m.state === "stopped") ? "Continue big search" :
      running ? "Searching…" : open ? "Start big search" : "Big search finished";
    stop.hidden = !running;
    // A button that just went away must not leave keyboard focus on nothing.
    const now = document.activeElement;
    if ((now === stop && stop.hidden) || (now === start && start.disabled)) field("search-markets").focus();
    setMessage("");
    clearTimeout(timer);
    if (running) timer = setTimeout(() => request("status"), 3000);
  }

  function setMessage(text) {
    const box = field("search-message");
    if (box.textContent !== text) box.textContent = text;
  }

  async function request(action) {
    // A click during a poll waits its turn (latest click wins). Polls never queue.
    if (busy) { if (action !== "status") queued = action; return; }
    busy = true;
    clearTimeout(timer);
    try {
      const response = await fetch("/api/search/" + action, {
        method: "POST", headers: {"Content-Type": "application/json"}, body: "{}",
      });
      const value = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(value.error || "The app did not answer.");
      show(value);
    } catch (error) {
      setMessage("Search unavailable. " + (error.message || "") + " Trying again soon.");
      timer = setTimeout(() => request("status"), 10000);
    } finally {
      busy = false;
      const next = queued;
      queued = null;
      if (next) request(next);
    }
  }

  field("search-start").addEventListener("click", () => request("start"));
  field("search-stop").addEventListener("click", () => request("stop"));
  request("status");
})();
