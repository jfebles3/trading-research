(() => {
  "use strict";
  const {css, money, usd, clamp, paint} = Charts;
  const $ = id => document.getElementById(id);
  const all = (selector, from = document) => [...from.querySelectorAll(selector)];
  const count = n => n.toLocaleString("en-US");
  const pct = v => Math.round(v * 100) + "%";
  const FAMILY = {continuation: "Continuation", ict: "ICT setups", session: "Session setups", retest: "Second chance"};
  // Plain meanings for trading words. Any label or column with one of these names gets a dotted line and shows it when pointed at.
  const WORDS = {
    "micro contracts": "The small Nasdaq futures contract, MNQ. Each point the price moves is worth $2 per contract.",
    size: "How many micro contracts were traded. Each point the price moves is worth $2 per contract.",
    risked: "About what the trade would lose if it hit its stop.",
    "worst drop": "The biggest fall from the highest point the total had reached.",
    "tries counted": "Every idea tested so far, failures included. The more tries, the better one has to do before luck is ruled out.",
    "wilson ranges": "The range the true rate probably falls in. Few trades make it wide, many make it narrow.",
    "brier score": "Grades forecasts from 0 to 1. Lower is better: 0 is perfect, and always saying 50% scores 0.25.",
    sharpe: "Average profit compared with how much it swings from day to day. Higher is steadier.",
    "walk-forward": "Train on one period, test on the next, then move both forward and repeat.",
    slippage: "Getting a slightly worse price than the one you expected.",
    "positive at higher costs": "Still made money when trading costs were set higher than usual.",
    "target first": "Share of trades that reached the profit target before the stop or the close.",
    "avg. net": "Average profit or loss per trade, after costs.",
    "vs. all": "How much better or worse than this idea's average trade.",
    "search years": "The years used to look for ideas.",
    "check years": "Later years kept back to check the best few.",
    "loss limit": "How far the account can fall before the firm closes it. It follows the account up as it grows.",
    evaluations: "The paid trial a firm makes you pass before it gives you a funded account.",
    "no skill": "The same trading with no edge, to show what luck alone would do.",
    heartbeat: "A time stamp that a running test keeps saving. When it goes stale, the run has stopped.",
    r: "R is what the trade risked. +2R made twice that. −1R lost all of it.",
  };
  const data = {};
  let screen = "", moving = 0, ready = false;
  const places = {};  // how far down each screen was, so coming back lands on the same spot
  const title = name => ({playback: "Replay"}[name] ?? name[0].toUpperCase() + name.slice(1));

  // Small helpers. Styles go through the style object because the page allows no inline styles.
  function el(tag, options = {}, ...kids) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(options)) {
      if (key === "vars") for (const [name, v] of Object.entries(value)) node.style.setProperty(name, v);
      else if (key === "class") node.className = value;
      else if (key === "on") for (const [type, run] of Object.entries(value)) node.addEventListener(type, run);
      else node.setAttribute(key, value);
    }
    node.append(...kids.filter(k => k != null));
    return node;
  }
  const word = text => (WORDS[String(text).toLowerCase()] ? el("dfn", {tabindex: "0", "data-tip": WORDS[text.toLowerCase()]}, text) : text);
  // A cell is its text, or [text, class, what to sort by when the text would sort wrong]
  const row = (cells, tag = "td") => el("tr", {}, ...cells.map(c => {
    const [text, cls, sort] = Array.isArray(c) ? c : [c];
    return el(tag, {...(cls && {class: cls}), ...(sort != null && {"data-sort": sort})}, tag === "th" ? word(text) : text);
  }));
  const table = (node, head, rows) => node.replaceChildren(el("thead", {}, row(head, "th")), el("tbody", {}, ...rows));
  // A table that sorts when a column name is pressed: numbers from the top first, words from A first, the other way round, then as it was.
  // The choice stays when new rows come in. Cells without a number in a number column go last.
  const sorts = new Map(), letters = new Intl.Collator("en", {numeric: true});
  function rank(cell) {
    if (cell.dataset.sort) return +cell.dataset.sort;
    const [, minus, digits] = cell.textContent.match(/^([+−-]?)\$?(\d[\d,]*\.?\d*)/) ?? [];
    return digits ? digits.replaceAll(",", "") * (/[−-]/.test(minus) ? -1 : 1) : cell.textContent;
  }
  function sortable(node, head, rows, most = rows.length) {
    const held = all(".sort", node).indexOf(document.activeElement);
    const fill = () => {
      const {at, way} = sorts.get(node) ?? {}, list = way ? rows.map(r => [rank(r.cells[at]), r]).sort(([a], [b]) =>
        typeof a !== typeof b ? (typeof a === "number" ? -1 : 1) : way * (typeof a === "number" ? a - b : letters.compare(a, b))).map(([, r]) => r) : rows;
      node.tBodies[0].replaceChildren(...list.slice(0, most));
      all("th", node).forEach((th, i) => (way && i === at ? th.setAttribute("aria-sort", way > 0 ? "ascending" : "descending") : th.removeAttribute("aria-sort")));
    };
    table(node, head.map((name, i) => {
      const [text, cls] = Array.isArray(name) ? name : [name], tip = WORDS[text.toLowerCase()];
      return [el("button", {type: "button", class: "sort", ...(tip && {"data-tip": tip}), on: {click: () => {
        const now = sorts.get(node), first = cls ? -1 : 1;
        sorts.set(node, now?.at !== i || !now.way ? {at: i, way: first} : {at: i, way: now.way === first ? -first : 0});
        fill();
      }}}, text), cls];
    }), []);
    fill();
    if (held >= 0) all(".sort", node)[held]?.focus();
  }
  const tone = v => (v < 0 ? "bad" : v > 0 ? "good" : "");
  const pressed = (group, key, value) => all("button", group).forEach(b => b.setAttribute("aria-pressed", String(b.dataset[key] === String(value))));
  const clock = minute => {
    const m = 570 + minute, hour = Math.floor(m / 60);
    return `${hour > 12 ? hour - 12 : hour}:${String(m % 60).padStart(2, "0")}`;
  };

  async function call(path, body = {}) {
    const response = await fetch("/api/" + path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)})
      .catch(() => { throw new Error("The app stopped answering. If trying again does not help, close this window and open it again."); });
    const value = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(value.error || "The app did not answer.");
    if (value.routing !== false) throw new Error("Unexpected answer from the app.");
    return value;
  }
  function warn(text = "", retry = false) {
    $("alert-text").textContent = text;
    $("alert").hidden = !text;
    $("retry").hidden = !retry;
  }
  $("retry").onclick = () => location.reload();
  // A question in the app's own window. Escape and Cancel both mean no.
  function sure(title, text, yes) {
    $("ask-title").textContent = title;
    $("ask-text").textContent = text;
    $("ask-yes").textContent = yes;
    $("ask").returnValue = "";
    $("ask").showModal();
    return new Promise(done => ($("ask").onclose = () => done($("ask").returnValue === "yes")));
  }
  // While a screen loads, the style sheet draws gray blocks over every part that is still empty
  function loading(id, on) {
    $(id).classList.toggle("loading", on);
    $(id).setAttribute("aria-busy", String(on));
    $("busy").textContent = on ? "Loading" : "";
    if (on) all("canvas", $(id)).forEach(c => (c.style.height ||= c.dataset.h + "px"));
  }
  const attempt = async work => {
    try {
      warn();
      return await work();
    } catch (error) {
      warn(error.message || "Something went wrong.");
      return null;
    }
  };

  function tally(node, value, format = count) {
    const from = node.dataset.at ? +node.dataset.at : 0;
    node.dataset.at = value;
    if (Charts.still || from === value) return void (node.textContent = format(value));
    const begin = performance.now();
    const step = now => {
      if (+node.dataset.at !== value) return;
      const k = clamp((now - begin) / 700, 0, 1);
      node.textContent = format(k < 1 ? Math.round(from + (value - from) * (1 - (1 - k) ** 3)) : value);
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  const take = (...parts) => el("p", {class: "take"}, ...parts);
  const bold = text => el("b", {}, text);
  const pairs = (node, list) => node.replaceChildren(...list.map(([label, value, cls]) => el("div", {}, el("dt", {}, word(label)), el("dd", cls ? {class: cls} : {}, value))));
  // Follow the mouse along a line chart. draw(i) gives the chart with point i marked, tell(i) says what it is.
  function probe(canvas, count, draw, tell, shift = 0) {
    let at = null;
    const go = i => {
      if (i === at) return;
      at = i;
      paint(canvas, draw(i));
      tell(i);
    };
    canvas.onpointermove = event => {
      const box = canvas.getBoundingClientRect();
      go(clamp(Math.round((event.clientX - box.left) / (box.width - 70) * (count - 1) + shift), 0, count - 1));
    };
    canvas.onpointerleave = () => go(null);
  }
  // Where the practice account sits between failing and passing.
  function room(d) {
    const share = v => clamp((v - d.floor) / (d.target - d.floor), 0, 1) * 100 + "%";
    return el("div", {class: "room"}, el("div", {class: "track", vars: {"--v": share(d.balance), "--z": share(0)}}, el("i"), el("u")),
      el("div", {class: "ends"}, el("span", {}, "Fails at " + usd(d.floor / 100)), el("span", {}, "Passes at " + money(d.target / 100))));
  }

  // Overview

  // How far every idea got, and the one thing to do next. Start and Overview both show these.
  function summary() {
    const {search, lab} = data;
    const markets = search?.ready ? Object.values(search.markets) : [];
    const sum = pick => markets.reduce((n, m) => n + pick(m), 0);
    const done = lab?.state === "finished" ? lab.ideas : [], waiting = done.length ? [] : lab?.ideas ?? [];
    const passed = sum(m => m.passed) + done.filter(i => i.passed).length;
    const stages = [["Tested", sum(m => m.nets.filter(v => v != null).length)], ["Made money", sum(m => m.won)], ["Higher costs", sum(m => m.solid)],
      ["Best few", sum(m => m.finalists.length)], ["Final check", sum(m => m.passed)]];
    const stopped = ["Lost money", "Lost once costs were higher", "Good, but not among the best", "Did not pass the final check"].map((label, i) => [label, stages[i][1] - stages[i + 1][1]]);
    if (done.length) stopped.push(["Failed the latest tests", done.filter(i => !i.passed).length]);
    const colors = Charts.steps(stopped.length), groups = [...stopped.map((s, i) => [...s, colors[i]]), ["Passed", passed, "var(--good)"], ...(waiting.length ? [["Waiting to be tested", waiting.length, "var(--ink)"]] : [])];
    const next = {
      waiting: ["Read the test plan. Nothing runs until you approve it.", "Read the test plan", "#tests"],
      running: [`Tests are running: ${lab?.done} of ${lab?.total} ideas done.`, "Watch the tests", "#tests"],
      stopped: ["The tests stopped early. You can carry on where they left off.", "Go to the tests", "#tests"],
      finished: [passed ? "At least one idea passed. Read its report. A separate locked examination still requires approval." : "No idea qualified. See which checks failed.", "Review the run", "#insights"],
    }[lab?.state] ?? ["Price history is missing on this PC, so new tests cannot run.", "Open the practice desk", "#live"];
    return {passed, tried: stages[0][1] + done.length, groups, next};
  }
  function start(fresh) {
    const {tried, groups, next: [line, label, href]} = summary();
    $("st-line").textContent = line;
    $("st-go").textContent = label;
    $("st-go").href = href;
    if (tried) paint($("st-ideas"), Charts.squares(groups.map(g => g[1]), groups.findIndex(g => g[0] === "Passed")), fresh ? 2600 : 0);
    $("st-ideas").hidden = !tried;
  }
  // Ideas that made money, the most tests passed first
  const score = i => i.checks.filter(Boolean).length;
  const closest = ideas => ideas.filter(i => i.net > 0).sort((a, b) => score(b) - score(a));
  const meter = (name, value, share, left, right, hit) => el("div", {class: hit ? "rule hit" : "rule"}, el("p", {}, name, bold(value)),
    el("div", {class: "seg", vars: {"--v": clamp(share, 0, 1) * 100 + "%"}}, el("i")), el("div", {class: "ends"}, el("span", {}, left), el("span", {}, right)));
  function overview(fresh) {
    const {passed, tried, groups} = summary(), desk = data.desk, lab = data.lab;
    $("ov-line").textContent = tried ? `${count(passed)} of ${count(tried)} ideas have passed every test` : "No ideas tested yet";
    $("ov-counts").replaceChildren(...groups.map(([label, n, color]) => el("li", {}, el("i", {vars: {"--c": color}}), bold(count(n)), el("span", {}, label))));
    if (tried) paint($("race"), Charts.squares(groups.map(g => g[1]), groups.findIndex(g => g[0] === "Passed")), fresh ? 2600 : 0);
    if (desk) {
      const room = desk.balance - desk.floor, lost = Math.max(0, -desk.today), full = Math.max(0, ...desk.equity) - desk.floor, values = desk.equity.map(v => v / 100);
      const rest = desk.trade_count ? `${money(desk.today / 100)} today, ${desk.wins} of ${desk.trade_count} trades won. Prices are made up` : "No trades yet. Prices are made up";
      const draw = pick => Charts.account(values, desk.target / 100, desk.floor / 100, pick);
      $("ov-balance").textContent = money(desk.balance / 100);
      $("ov-firm").textContent = desk.firm.split(", ").at(-1);
      $("ov-desk").textContent = rest;
      paint($("ov-chart"), draw(), fresh ? 900 : 0);
      probe($("ov-chart"), values.length, draw, i => {
        const t = i ? desk.trades[values.length - 1 - i] : null;
        $("ov-desk").textContent = i == null ? rest : t ? `${money(values[i])} after ${botName(t.bot)}, ${money(t.net / 100)}` : i ? money(values[i]) : "Start";
      });
      $("ov-room").replaceChildren(
        meter("Profit target", usd(desk.target / 100), desk.balance / desk.target, desk.balance > 0 ? usd(desk.balance / 100) + " made" : desk.balance ? "Below the start" : "Nothing made yet", usd((desk.target - desk.balance) / 100) + " to go"),
        meter("Room before failing", usd(room / 100), room / full, "Fails at " + usd(desk.floor / 100), "Full room is " + usd(full / 100)),
        meter("Daily loss used", `${usd(lost / 100)} of ${usd(desk.daily_loss / 100)}`, lost / desk.daily_loss, lost >= desk.daily_loss ? "Limit reached" : usd((desk.daily_loss - lost) / 100) + " left", lost >= desk.daily_loss ? "Bots are done" : "", lost >= desk.daily_loss));
      $("ov-trades").replaceChildren(...desk.trades.slice(0, 7).map(t => el("li", {}, bold(botName(t.bot)), el("b", {class: tone(t.net)}, money(t.net / 100)),
        el("span", {}, `${t.side > 0 ? "Long" : "Short"} ${t.size}, day ${t.day}`), el("span", {}, t.reason))));
      if (!desk.trades.length) $("ov-trades").replaceChildren(el("li", {}, "None yet"));
    }
    const best = lab?.state === "finished" ? closest(lab.ideas).slice(0, 3) : [];
    $("ov-close").hidden = !best.length;
    if (!best.length || !fresh) return;
    const minis = best.map(() => el("canvas", {"data-h": 64, "aria-hidden": "true"}));
    $("ov-best").replaceChildren(...best.map((i, n) => el("button", {type: "button", class: "cell card", on: {click: () => openReport(i.key)}},
      el("span", {}, i.name), el("b", {class: "big"}, money(i.net / 100)), minis[n],
      el("span", {class: "seg ten", vars: {"--v": score(i) / i.checks.length * 100 + "%"}}, el("i")), el("small", {}, `Passed ${score(i)} of ${i.checks.length} tests. ${i.rule}`))));
    best.forEach(async (i, n) => {
      const r = reports["/" + i.key] ??= await call("lab/report", {key: i.key}).catch(() => undefined);
      if (r) paint(minis[n], Charts.curve(r.curve, {plain: true}), 900);
    });
  }

  // Tests

  let wanted = "all";

  function plan() {
    const lab = data.lab, box = el("div", {class: "cell"}), facts = el("dl", {class: "numbers"});
    $("plan").hidden = lab?.ready && lab.state === "finished";
    if ($("plan").hidden) return;
    $("plan").replaceChildren(box);
    if (!lab?.ready) return box.replaceChildren(el("h2", {}, "No price history on this PC"), el("p", {}, "The tests need the saved Nasdaq history."));
    if (lab.state === "waiting" || lab.state === "stopped") {
      pairs(facts, [["Ideas, all listed below", count(lab.total)], ["Most a trade may lose", usd(lab.risk / 100)],
        ["Tests, and an idea must pass all", String(lab.checks.length)], ["Tries counted, so luck has to be beaten", count(lab.prior + lab.total)]]);
      $("plan").append(facts);
      const again = lab.state === "stopped";
      box.replaceChildren(el("h2", {}, again ? `Stopped at ${lab.done} of ${lab.total}` : "The test plan"),
        el("p", {}, again ? lab.error || "Finished ideas are saved. Carrying on starts with the next one." :
          "It uses 2017 to 2024 prices that earlier tests already looked at, so a pass here only qualifies for separately approved final validation. The last two years stay locked. The list and rules cannot change after you approve them."),
        el("p", {class: "dim"}, "The tests: " + lab.checks.join(", ") + "."),
        el("div", {class: "row"}, el("button", {type: "button", class: "button primary", on: {click: approve}}, again ? "Carry on" : "Approve and start the tests"),
          el("span", {class: "dim"}, "Plan " + lab.id.slice(0, 8))));
    } else if (lab.state === "running") {
      box.replaceChildren(el("h2", {}, `Testing: ${lab.done} of ${lab.total} done`), el("div", {class: "meter", vars: {"--v": lab.done / lab.total * 100 + "%"}}, el("i")),
        el("p", {}, "You can close the app. The PC has to stay awake. Passes and fails appear once every idea is done, because the luck test needs all of them."),
        el("button", {type: "button", class: "button", on: {click: () => attempt(async () => { data.lab = await call("lab/stop"); tests(); })}}, "Stop"));
      if (lab.error) box.append(el("p", {class: "bad"}, lab.error + "."));
    }
  }
  function approve(event) {
    event.target.disabled = true;
    attempt(async () => {
      data.lab = await call(data.lab.state === "stopped" ? "lab/resume" : "lab/approve", {plan: data.lab.id});
      watch();
    }).then(tests);
  }
  // Running work shows in the sidebar on every screen
  function doing() {
    const testing = data.lab?.state === "running";
    $("doing").hidden = !testing && !playing;
    $("doing").href = testing ? "#tests" : "#live";
    $("doing").textContent = testing ? `Testing, ${data.lab.done} of ${data.lab.total} done` : "Practice is running";
  }
  let watching = 0;
  function watch() {
    clearTimeout(watching);
    doing();
    if (data.lab?.state !== "running") return;
    watching = setTimeout(async () => {
      data.lab = await call("lab/status").catch(() => data.lab);
      if (screen === "tests") tests();
      if (screen === "insights") insights();
      if (screen === "review" && data.lab?.state !== "running") autoReview();
      if (screen === "system") queueSummary();
      if (screen === "playback" && data.lab?.state === "finished") Historical.show(data.lab, call);
      if (screen === "overview") overview(false);
      if (screen === "start") start(false);
      watch();
    }, 5000);
  }

  function tests() {
    const lab = data.lab, finished = lab?.state === "finished", groups = {};
    tally($("lab-count"), finished ? lab.ideas.filter(i => i.passed).length : lab?.total ?? 0);
    $("lab-line").textContent = finished ? `of ${lab.total} new ideas passed` : "new ideas, ready to test";
    const good = finished ? lab.ideas.filter(i => i.passed).length : 0;
    $("lab-sub").textContent = finished ? `${good ? `${good} passed all ${lab.checks.length} tests. Final validation still requires separate approval.` : `None passed all ${lab.checks.length} tests.`} Solid green boxes passed, hollow red ones failed. Click a try to see why.` : "Every idea counts against us, so trying more makes passing harder.";
    $("lab-filter").hidden = $("lab-insights").hidden = !finished;
    pressed($("lab-filter"), "show", wanted);
    plan();
    const shown = (lab?.ideas ?? []).filter(i => !finished || wanted === "all" || i.passed === (wanted === "passed"));
    for (const idea of shown) ((groups[idea.family] ??= {})[idea.name] ??= []).push(idea);
    $("lab-list").replaceChildren(...Object.entries(groups).flatMap(([family, names]) => [
      el("h2", {}, FAMILY[family]),
      el("div", {class: "fam"}, ...Object.entries(names).map(([name, tries]) => el("div", {class: "idea"}, el("div", {}, bold(name), el("p", {}, tries[0].rule)),
        el("ul", {}, ...tries.map(t => {
          const label = `Target ${t.reward}x risk`;
          if (!t.checks) return el("li", {class: "try"}, label, el("span", {class: "dim"}, t.trades == null ? "Not run" : `${t.trades} trades`));
          const ok = t.checks.filter(Boolean).length, score = `${ok} of ${t.checks.length}`;
          return el("li", {}, el("button", {type: "button", class: "try", "aria-label": `${name}, ${label}: passed ${score}, ${money(t.net / 100)}`, on: {click: () => openReport(t.key)}},
            label, el("b", {}, score), el("span", {class: "pips"}, ...t.checks.map(c => el("i", c ? {class: "ok"} : {}))), el("span", {class: tone(t.net)}, money(t.net / 100))));
        }))))),
    ]));
    if (finished && !shown.length) $("lab-list").replaceChildren(el("p", {class: "empty"}, wanted === "passed" ? "None passed all the tests." : "None failed."));
  }
  $("lab-filter").onclick = event => {
    if (!event.target.dataset.show) return;
    wanted = event.target.dataset.show;
    tests();
  };

  // Ideas: the finished Big Search

  let market = "MNQ", land = null, kind = "all", most = 15;
  const spin = {turn: .62, pick: null};
  function ideas(fresh) {
    const search = data.search;
    if (!search?.ready) return void ($("id-line").textContent = "The Big Search has not run on this PC.");
    const m = search.markets[market] ?? Object.values(search.markets)[0], total = m.nets.filter(v => v != null).length;
    tally($("id-passed"), m.passed);
    $("id-line").textContent = `of ${count(total)} ${market === "MNQ" ? "Nasdaq" : "gold"} ideas passed`;
    $("market").replaceChildren(...Object.keys(search.markets).map(key => el("button", {type: "button", "data-market": key}, {MNQ: "Nasdaq", MGC: "Gold"}[key])));
    pressed($("market"), "market", market);
    land = Charts.terrain(m.nets, spin);
    paint($("terrain"), land, fresh ? 1200 : 0);
    describe();
    const steps = [[total, "Tested"], [m.won, "Made money after costs"], [m.solid, "Still did with higher costs"], [m.finalists.length, "Best few"], [m.passed, "Passed the check years"]];
    $("funnel").replaceChildren(...steps.map(([n, label]) => el("li", {}, bold(count(n)), el("span", {vars: {"--v": Math.sqrt(n / total) * 100 + "%"}}, label))));
    table($("heat"), ["", "Any time", "Morning", "Midday", "Late"], m.heat.map(([family, minutes, values]) =>
      el("tr", {}, el("td", {}, `${family[0].toUpperCase() + family.slice(1)} ${minutes}m`), ...values.map(v => {
        const share = clamp(v / .5, 0, 1);
        return el("td", {class: share > .7 ? "hot best" : share > .35 ? "hot" : "", vars: {"--v": (share > .35 ? 55 + share * 45 : share * 60) + "%"}}, pct(v));
      }))));
    const untested = m.finalists.filter(f => !f.trades).length;
    $("final-note").textContent = !m.finalists.length ? "No idea in this market was good enough to check." : untested ?
      `${untested} of ${m.finalists.length} never traded in the check years because their stops broke the old $50 limit. They get a second chance in the new test plan.` : "Checked once on later years.";
    sortable($("finals"), m.finalists.length ? ["Idea", ["Search years", "n"], ["Check years", "n"], ["Sure it is not luck", "n"], ["Result", "n"]] : [], m.finalists.map(f => row([f.text,
      [money(f.search), "n " + tone(f.search)], [f.trades ? `${money(f.check)} from ${f.trades} trades` : "No trades", "n"], [f.trades ? `${pct(f.sure)}, needs 99%` : "", "n"],
      [f.passed ? "Passed" : f.trades ? "Failed" : "Not tested", "n " + (f.passed ? "good" : f.trades ? "bad" : "")]])));
    lookup();
  }
  function lookup() {
    const {markets, rules, filters} = data.search, m = markets[market], words = $("id-search").value.toLowerCase().split(/\s+/).filter(Boolean);
    const ended = i => {
      const final = m.finalists.find(f => f.at === i);
      if (final) return final.passed ? "Passed" : final.trades ? "Failed check years" : "No check trades";
      return m.nets[i] <= 0 ? "Lost money" : m.good[i] === "1" ? "Not in the best few" : "Weak with higher costs";
    };
    const found = m.nets.map((net, i) => [i, net, rules[Math.floor(i / 40)], filters[i % 40]])
      .filter(([, net, rule, filter]) => net != null && (kind === "all" || net > 0 === (kind === "won")) && words.every(w => `${rule} ${filter}`.toLowerCase().includes(w))).sort((a, b) => b[1] - a[1]);
    pressed($("id-filter"), "show", kind);
    $("id-found").textContent = found.length ? `${count(found.length)} ideas. Profit is from the search years only.` : "No idea matches that.";
    sortable($("id-table"), found.length ? ["Idea", "Only when", ["Profit", "n"], "Why it stopped"] : [], found.map(([i, net, rule, filter]) => row([rule, filter === "no filter" ? "Always" : filter[0].toUpperCase() + filter.slice(1), [money(net), "n " + tone(net)], ended(i)])), most);
    $("id-more").hidden = found.length <= most;
  }
  function describe() {
    const m = data.search.markets[market];
    if (!spin.pick) return void ($("terrain-tip").textContent = "Click a point to see which idea it is.");
    const [rule, filter] = spin.pick;
    $("terrain-tip").textContent = `${data.search.rules[rule]}, ${data.search.filters[filter]}: ${money(m.nets[rule * 40 + filter] ?? 0)}`;
  }
  $("market").onclick = event => {
    if (!event.target.dataset.market) return;
    market = event.target.dataset.market;
    spin.pick = null;
    most = 15;
    ideas(true);
  };
  $("id-search").oninput = () => {
    most = 15;
    if (data.search?.ready) lookup();
  };
  $("id-filter").onclick = event => {
    if (!event.target.dataset.show || !data.search?.ready) return;
    kind = event.target.dataset.show;
    most = 15;
    lookup();
  };
  $("id-more").onclick = () => {
    most += 50;
    lookup();
  };
  const terrain = $("terrain");
  let drag = null;
  terrain.onpointerdown = event => {
    drag = {x: event.clientX, turn: spin.turn, moved: false};
    terrain.setPointerCapture(event.pointerId);
  };
  terrain.onpointermove = event => {
    if (!drag || !land) return;
    if (Math.abs(event.clientX - drag.x) > 4) drag.moved = true;
    spin.turn = drag.turn + (event.clientX - drag.x) / 260;
    paint(terrain, land);
  };
  terrain.onpointerup = event => {
    if (drag && !drag.moved && land) {
      const box = terrain.getBoundingClientRect(), hit = land.near(event.clientX - box.left, event.clientY - box.top);
      spin.pick = hit && [hit.rule, hit.filter];
      paint(terrain, land);
      describe();
    }
    drag = null;
  };
  terrain.onpointercancel = () => (drag = null);
  terrain.onkeydown = event => {
    const turn = {ArrowLeft: -.12, ArrowRight: .12}[event.key];
    if (!turn || !land) return;
    event.preventDefault();
    spin.turn += turn;
    paint(terrain, land);
  };

  // Review

  let card = null, busy = false;
  function outcome(c) {
    // Entry is the next open. The stop counts first when one candle touches both, as in the tests.
    const first = c.at + 1, entry = c.bars[first][0], risk = Math.abs(c.entry - c.stop), stop = entry - c.side * risk, target = entry + c.side * 2 * risk;
    for (let i = first; i < c.bars.length; i++) {
      const [open, high, low] = c.bars[i];
      if (i === c.bars.length - 1) return {entry, stop, target, end: i, r: (open - entry) * c.side / risk, text: "Still open at the close."};
      if (c.side > 0 ? low <= stop : high >= stop) return {entry, stop, target, end: i, r: -1, text: "It hit the stop."};
      if (c.side > 0 ? high >= target : low <= target) return {entry, stop, target, end: i, r: 2, text: "It reached the target."};
    }
  }
  function drawCard(ms) {
    if (!card) return;
    const open = card.result, near = card.marks.map(m => m[2]).filter(i => i > card.at - 120);
    const from = Math.max(0, Math.min(card.at - 75, ...near.map(i => i - 6))), to = open ? Math.min(card.bars.length, open.end + 14) : card.at + 32;
    const lines = [{price: open?.target ?? card.target, label: "Target", color: "--good", start: card.at}, {price: open?.stop ?? card.stop, label: "Stop", color: "--bad", start: card.at},
      {price: open?.entry ?? card.entry, label: "Entry", color: "--ink", start: card.at}];
    const named = card.marks.map(m => m[1]);
    paint($("chart"), Charts.candles({bars: card.bars, from, to, at: card.at, side: card.side, marks: card.marks, levels: card.levels.filter(l => !named.includes(l[0])), lines,
      fade: open ? 1 : 0}), ms);
  }
  function showCard(c, open) {
    card = c;
    card.result = open ? outcome(c) : null;
    $("rv-title").textContent = c.title;
    $("rv-rule").textContent = c.rule + (c.side < 0 ? " Flipped for a short." : "") + (open ? ` ${new Date(c.opened).toLocaleDateString("en-US", {dateStyle: "long", timeZone: "America/New_York"})}.` : " The date and the rest of the day are hidden.");
    const n = c.counts, marked = n.correct + n.wrong + n.unsure;
    $("rv-name").textContent = marked ? `${c.name}: ${pct(n.correct / marked)} spotted correctly` : `${c.name}: none marked yet`;
    pairs($("rv-counts"), [["Correct", n.correct], ["Wrong", n.wrong], ["Not sure", n.unsure]]);
    all("[data-mark]").forEach(b => (b.disabled = open));
    const verdict = $("rv-verdict");
    if (!open) verdict.textContent = "Did the bot spot this setup correctly?";
    else verdict.replaceChildren(el("b", {class: tone(card.result.r), tabindex: "0", "data-tip": WORDS.r}, `${card.result.r > 0 ? "+" : "−"}${Math.abs(card.result.r).toFixed(1)}R`), card.result.text + " That is before costs.");
    drawCard(open ? 1700 : 900);
  }
  let reviewRequest = 0;
  async function autoReview() {
    const request = ++reviewRequest;
    const status = $("rv-status"), issues = $("rv-issues"), note = $("rv-note");
    status.textContent = "Checking saved signals…";
    issues.hidden = true;
    note.textContent = "";
    $("rv-stats").replaceChildren();
    if (!$("rv-manual").hidden && card) drawCard(0);
    const result = await attempt(() => call("review/auto"));
    if (request !== reviewRequest) return;
    if (!result || result.state !== "finished" || result.run !== data.lab?.id) {
      status.textContent = !result ? "Review unavailable" : result.state === "finished"
        ? "Research run changed. Reload to review." : "Waiting for a completed research run";
      return;
    }
    const groups = result.issues.length;
    status.textContent = groups ? `${groups} finding${groups === 1 ? "" : "s"} in saved signals`
      : result.checked ? "No signal mismatches found" : "No saved signals to check";
    pairs($("rv-stats"), [["Ideas", result.ideas], ["Saved trades", count(result.trades)],
      ["Unique signals", count(result.checked)], ["Flagged", count(result.flagged), groups ? "bad" : ""]]);
    issues.hidden = !groups;
    sortable(issues, ["Setup", "Finding", ["Signals", "n"], "Example"], result.issues.map(i =>
      row([i.name, i.reason, [count(i.count), "n"], el("button", {type: "button", class: "button",
        on: {click: () => replayIdea(i.key, i.index)}}, "Replay")])));
    note.textContent = `Checks signal timing, direction, positive stop distance and available chart marks. Shared signals count once. Ideas without trades: ${result.empty}. Odds signals checked without original probabilities: ${result.partial}. Grades and personal ratings stay unchanged.`;
  }
  $("rv-toggle").onclick = () => {
    const manual = $("rv-manual");
    manual.hidden = !manual.hidden;
    $("rv-toggle").setAttribute("aria-expanded", String(!manual.hidden));
    $("rv-toggle").textContent = manual.hidden ? "Manual spot check" : "Hide manual review";
    if (!manual.hidden) card ? drawCard(0) : nextCard();
  };
  async function nextCard() {
    if (busy) return;
    busy = true;
    if (!card) {
      $("rv-title").textContent = "";
      loading("review", true);
    }
    const c = await attempt(() => call("review/next", {setup: $("rv-setup").value}));
    busy = false;
    loading("review", false);
    if (c) showCard(c, false);
    else if (!card) $("rv-title").textContent = "No chart to review";
  }
  async function mark(kind) {
    if (busy || !card || card.result) return;
    busy = true;
    const c = await attempt(() => call("review/mark", {id: card.id, mark: kind}));
    busy = false;
    if (c) showCard(c, true);
  }
  $("rv-actions").onclick = event => {
    const button = event.target.closest("button");
    if (button?.dataset.mark) mark(button.dataset.mark);
    else if (button) nextCard();
  };
  $("rv-setup").onchange = nextCard;
  addEventListener("keydown", event => {
    if (screen !== "review" || $("rv-manual").hidden || event.ctrlKey || event.metaKey || event.altKey || event.target.matches("select, input")) return;
    const kind = {1: "correct", 2: "wrong", 3: "unsure"}[event.key];
    if (kind) mark(kind);
    else if (event.key.toLowerCase() === "n") nextCard();
  });

  // Report

  // What each idea hopes is true. These are theories, and the tests exist to break them.
  const THEORY = {
    odds: "Strong moves sometimes keep going. A model trained only on earlier days guesses when the odds cover the costs.",
    pullback: "Traders who missed a strong move join on the first dip, which pushes it further.",
    structure: "Once price beats the last lower high, sellers who relied on the downtrend have to buy back.",
    sweep_gap: "Stops below an obvious low get hit, large buyers fill there, and the gap shows how hard they pushed back.",
    sweep: "Stops below an obvious low get hit, then price returns because nobody new wants to sell.",
    gap: "A fast bar skips prices. Unfilled orders wait in that gap and hold price when it comes back.",
    block: "The last down candle before a big push marks where large buyers started. They may defend it.",
    opening: "The first 15 minutes set the day's fight. A close outside means one side won.",
    failed: "Traders who bought the breakout are trapped when it fails, and their exits push price the other way.",
    night_break: "Overnight highs and lows are watched by everyone. A close beyond one can start a new move.",
    night_reject: "A poke past the overnight level that fails shows the breakout had no real buyers behind it.",
    gap_fill: "A jump at the open is often too much, so price drifts back to yesterday's close.",
    gap_go: "A jump at the open that holds shows real news, and slower traders are still getting in.",
  };
  const REASONS = {
    "Enough trades": "A handful of trades can look great by chance.",
    "Profit after costs": "Fees and slippage eat most small edges.",
    "Profit with higher costs": "Real fills are often worse than planned.",
    "Nearby settings work": "If only one exact setting works, it was fitted to the past.",
    "Holds up in later years": "An edge that is fading is already gone.",
    "Keeps its strength": "It should still work on days it was not picked on.",
    "More than luck": "Try enough ideas and one looks good by luck. This counts every try.",
    "Beats random entries": "If random entries do as well, the setup adds nothing.",
    "Survives bad order": "The same trades in an unlucky order can still sink an account.",
    "Survives remixed history": "The future will not repeat the past in order.",
    "Pays after firm fees": "Profit on paper is worth nothing if the firm's rules and fees take it.",
  };
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const reports = {};
  let picked = "weekly";
  let archiveRun = "", archiveList = [], reportRequest = 0;
  const openReport = key => {
    archiveRun = "";
    picked = key;
    places.report = 0;
    $("rp-back").textContent = "Back to " + title(screen);
    $("rp-back").dataset.to = screen;
    location.hash = "report";
  };

  function boxes(r) {
    const i = r.idea, list = i ? [["Setup", r.rule], ["Entry", "The next minute's open after the signal"], ["Stop", `${pct(i.stop)} of a normal day's range`],
      ["Target", i.mode === "trailing" ? "None. The stop follows price" : `${i.reward_r}x the risk, after costs`], ["Exit", "Flat by the close"]] :
      [["Setup", r.rule], ["Entry", "The next minute's open, once a day at most"], ["Stop", "Just past the price that proves the setup wrong"],
        ["Target", `${r.reward}x the risk, after costs`], ["Exit", "Flat by the close"]];
    $("rp-boxes").replaceChildren(...list.map(([a, b]) => el("li", {}, el("small", {}, a), b)));
    const theory = i?.rationale ?? THEORY[r.key.replace(/-[^-]*$/, "")];
    $("rp-why").textContent = theory ? "Why it might work: " + theory : "";
  }

  // Bars either side of zero, for sums by weekday, hour or side.
  function parts(title, rows) {
    const top = Math.max(...rows.map(r => Math.abs(r[1])), 1);
    return el("article", {class: "cell"}, el("h2", {}, title), el("ul", {class: "parts"}, ...rows.map(([label, v, n]) =>
      el("li", {}, el("span", {}, label), el("i", {class: v < 0 ? "minus" : "", title: `${n} trades`, vars: {"--v": Math.abs(v) / top * 50 + "%"}}), el("b", {class: v < 0 ? "bad" : ""}, money(v / 100))))));
  }
  const group = (log, label, order) => {
    const sums = new Map(order.map(k => [k, [0, 0]]));
    for (const t of log) {
      const cell = sums.get(label(t));
      if (cell) [cell[0], cell[1]] = [cell[0] + t[4], cell[1] + 1];
    }
    return [...sums].filter(([, [, n]]) => n).map(([k, [v, n]]) => [k, v, n]);
  };
  function months(log) {
    const cells = {};
    for (const t of log) cells[t[0].slice(0, 7)] = (cells[t[0].slice(0, 7)] ?? 0) + t[4];
    const years = [...new Set(log.map(t => t[0].slice(0, 4)))], top = Math.max(...Object.values(cells).map(Math.abs), 1);
    const shade = (v, most) => (v == null ? el("td", {class: "none"}) : el("td", {vars: {"--h": `var(--${v < 0 ? "bad" : "good"})`, "--v": (Math.abs(v) / most) ** 1.5 * 42 + "%"}, class: Math.abs(v) > most * .5 ? "big" : ""}, usd(v / 100)));
    const grid = el("table", {class: "heat"});
    table(grid, ["", ...MONTHS, "Year"], years.map(y => {
      const list = MONTHS.map((_, i) => cells[`${y}-${String(i + 1).padStart(2, "0")}`]), sum = list.reduce((a, v) => a + (v ?? 0), 0);
      return el("tr", {}, el("td", {}, y), ...list.map(v => shade(v, top)), el("td", {class: "none " + tone(sum)}, usd(sum / 100)));
    }));
    const [best, value] = Object.entries(cells).reduce((a, b) => (b[1] > a[1] ? b : a));
    return [el("article", {class: "cell"}, el("h2", {}, "Month by month"), el("div", {class: "scroll"}, grid)), `${MONTHS[+best.slice(5) - 1]} ${best.slice(0, 4)}`, value];
  }

  function ask(question, answer, ...sheets) {
    return el("div", {}, el("header", {class: "ask"}, el("h2", {}, question), el("p", {}, ...answer)), ...sheets.filter(Boolean));
  }
  function story(r) {
    const log = r.log, total = [0], drop = [0], ticks = [], check = name => r.checks.find(c => c.name === name);
    let best = 0;
    log.forEach((t, i) => {
      total.push(total[i] + t[4]);
      best = Math.max(best, total[i + 1]);
      drop.push(total[i + 1] - best);
      if (t[0].slice(0, 4) !== log[i - 1]?.[0].slice(0, 4)) ticks.push([i + 1, t[0].slice(0, 4)]);
    });
    const dollars = list => list.map(v => v / 100), worst = -Math.min(...drop), wins = log.filter(t => t[4] > 0).length, paints = [];
    const canvas = (label, high, draw, ms = 900) => {
      const node = el("canvas", {"data-h": high, role: "img", "aria-label": label});
      paints.push(() => paint(node, draw, ms));
      return node;
    };
    const card = name => {
      const c = check(name);
      return c && el("article", {class: "cell check"}, el("h2", {}, c.name, el("span", {class: c.passed ? "good" : "bad"}, c.passed ? "Pass" : "Fail")), el("p", {}, c.detail),
        el("p", {class: "why"}, REASONS[name]), canvas(`${c.name}. ${c.detail}`, 140, Charts.pictures[name](r)));
    };
    const cards = (...names) => el("div", {class: "sheet cards"}, ...names.map(card).filter(Boolean));

    const each = log.length ? r.net / log.length : 0;
    pairs($("rp-numbers"), [["Profit after costs", money(r.net / 100), r.net < 0 ? "bad" : ""], ["Trades", count(r.trades)], ["Won", log.length ? pct(wins / log.length) : "None"],
      ["Average trade", money(each / 100), each < 0 ? "bad" : ""], ["Worst drop", usd(-worst / 100)], ["Tries counted", count(r.attempted)]]);

    const split = r.later ? log.findIndex(t => t[0] >= r.later) + 1 || null : null, limits = [[r.limit / 100, "Our limit"]];
    if (r.firm_limit) limits.push([r.firm_limit / 100, "The firm closes the account"]);
    const curve = pick => Charts.curve(dollars(total), {split, ticks, pick}), under = pick => Charts.under(dollars(drop), limits, {ticks, pick});
    const money1 = canvas("Running profit after each trade", 300, curve(null), 1300), money2 = canvas("Drop from the best point after each trade", 170, under(null), 1300), tip = el("p", {class: "tip"}, "Point at the line to see a trade.");
    const point = pick => {
      paint(money1, curve(pick));
      paint(money2, under(pick));
      tip.textContent = pick ? `${log[pick - 1][0]}: ${money(log[pick - 1][4] / 100)}. Total ${money(total[pick] / 100)}, ${usd(-drop[pick] / 100)} below the best point.` : "Point at the line to see a trade.";
    };
    for (const node of [money1, money2]) probe(node, total.length, node === money1 ? curve : under, point);

    const out = [ask("Did it make money?", [r.net > 0 ? "It made " : "It lost ", bold(usd(Math.abs(r.net) / 100)), ` after costs, about ${money(each / 100)} a trade. At its worst it sat `, bold(usd(worst / 100)), " below its best point.",
      worst > r.limit ? ` That is past our ${usd(r.limit / 100)} limit.` : "", r.key === "weekly" ? " It traded whichever idea led at the time, so the winner alone looks different." : ""],
      log.length ? el("div", {class: "sheet"}, el("article", {class: "cell"}, el("h2", {}, "Profit after each trade"), money1, tip), el("article", {class: "cell"}, el("h2", {}, "Drop from the best point"), money2)) : null,
      cards("Enough trades", "Profit with higher costs"))];
    const lucky = check("More than luck");
    out.push(ask("Could it be luck?", [lucky.passed ? "Probably not. " : "Yes. ", bold(count(r.attempted)), " ideas have been tried, and the best of that many ", lucky.passed ? "lucky guesses would score worse than this." : "lucky guesses would score about this well or better."], cards("More than luck", "Beats random entries")));
    if (log.length) {
      const [grid, name, value] = months(log), day = t => ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][new Date(t[0] + "T12:00Z").getUTCDay()];
      const sides = [parts("By weekday", group(log, day, ["Mon", "Tue", "Wed", "Thu", "Fri"]))];
      if (log[0][1] != null) sides.push(parts("By time of entry", group(log, t => clock(Math.floor(t[2] / 60) * 60), [0, 60, 120, 180, 240, 300, 360].map(clock))),
        parts("Long or short", group(log, t => (t[1] > 0 ? "Long" : "Short"), ["Long", "Short"])), parts("How trades ended", group(log, t => ({stop: "Stop", target: "Target"}[t[5]] ?? "Close"), ["Target", "Stop", "Close"])));
      out.push(ask("Where does the profit come from?", [`${name} was the best month. Without it the total would be `, bold(money((r.net - value) / 100)), "."], el("div", {class: "sheet"}, grid), el("div", {class: "sheet cards"}, ...sides)));
    }
    const hard = ["Nearby settings work", "Holds up in later years", "Keeps its strength", "Survives bad order", "Survives remixed history"].filter(check), held = hard.filter(n => check(n).passed).length;
    const fragile = cards(...hard);
    if (r.calibration?.length) {
      const odds = el("table");
      table(odds, ["Predicted", ["Happened", "n"], ["Trades", "n"]], r.calibration.map(([said, was, n]) => row([pct(said), [pct(was), "n"], [n, "n"]])));
      fragile.append(el("article", {class: "cell"}, el("h2", {}, "Does the model know its odds?"), el("p", {class: "dim"}, "What it predicted, and what happened. The closer the two, the better."), odds));
    }
    out.push(ask("How easily does it break?", ["It held up in ", bold(`${held} of ${hard.length}`), " attempts to break it."], fragile));
    if (r.firms) {
      const done = r.evals.filter(e => e[0] !== "open"), days = done.filter(e => e[0] === "passed").map(e => e[1]).sort((a, b) => a - b), half = days[Math.floor((days.length - 1) / 2)];
      const firms = cards("Pays after firm fees");
      if (days.length > 4) firms.append(el("article", {class: "cell check"}, el("h2", {}, "Trading days needed to pass"), el("p", {}, `Half of the passes took ${half} days or fewer`), el("p", {class: "why"}, "Longer evaluations cost more in fees and patience."),
        canvas(`Days needed to pass. Half took ${half} or fewer.`, 140, Charts.histogram(days, {mark: half, label: `Half by day ${half}`, even: true, format: v => "Day " + Math.round(v)}))));
      out.push(ask("Would it pass a prop firm?", done.length ? ["Started on ", bold(count(done.length)), " different days of its own record, it passed ", bold(pct(days.length / done.length)), " of the evaluations that finished."] : ["No evaluation finished either way."], firms));
    }
    $("rp-sections").replaceChildren(...out);
    paints.forEach(run => run());
  }
  async function report() {
    const request = ++reportRequest;
    const inventory = await attempt(() => call("archive/list"));
    if (request !== reportRequest || screen !== "report") return;
    archiveList = inventory?.runs ?? [];
    const run = archiveList.find(r => r.run_id === archiveRun && r.available);
    $("rp-run").replaceChildren(el("option", {value: ""}, "Current reports"), ...archiveList.map(r =>
      el("option", {value: r.run_id, ...(!r.available ? {disabled: ""} : {})},
        r.run_id.slice(0, 8) + (r.available ? " · " + r.reports + " saved reports" : " · grades unavailable"))));
    $("rp-run").value = archiveRun = run?.run_id ?? "";
    $("rp-source").textContent = run ? "Archived grades · Engine " + (run.engine.lab?.slice(0, 8) ?? "unknown") + " · Read only" : "";
    const pick = $("rp-pick"), done = run ? run.grades : data.lab?.state === "finished" ? data.lab.ideas : [];
    pick.replaceChildren(...(run ? [] : [el("option", {value: "weekly"}, "Best weekly idea")]), ...done.map(i => el("option", {value: i.key}, `${i.name}, ${i.reward}x`)));
    if (!done.some(i => i.key === picked)) picked = run ? done[0].key : "weekly";
    pick.value = picked;
    $("rp-links").hidden = true;
    const wanted = picked, cacheKey = archiveRun + "/" + picked, fresh = !reports[cacheKey];
    if (fresh) {
      $("rp-body").hidden = false;
      for (const id of ["word", "line", "rule", "strip", "numbers", "boxes", "why", "sections"]) $("rp-" + id).replaceChildren();
    }
    loading("report", fresh);
    const r = reports[cacheKey] ??= await attempt(() => run ? call("archive/report", {run: run.run_id, key: wanted}) :
      wanted === "weekly" ? call("evidence/weekly") : call("lab/report", {key: wanted}));
    if (request !== reportRequest || screen !== "report") return;
    loading("report", false);
    $("rp-body").hidden = !r;
    if (!r) return void ($("rp-line").textContent = "No finished report yet");
    const failed = r.checks.filter(c => !c.passed), few = failed.some(c => c.name === "Enough trades");
    $("rp-word").textContent = !failed.length ? "Development pass" : few ? "Not enough trades" : "Failed";
    $("rp-word").className = "word " + (failed.length ? few ? "" : "bad" : "good");
    $("rp-line").textContent = !failed.length ? `It passed all ${r.checks.length} tests. Final validation and real-time paper trading are still required.` : `It failed ${failed.length} of ${r.checks.length} tests. It needs all of them.`;
    $("rp-rule").textContent = r.name;
    $("rp-strip").replaceChildren(...[...failed, ...r.checks.filter(c => c.passed)].map(c => el("li", c.passed ? {} : {class: "no"}, el("span", {class: c.passed ? "good" : "bad"}, c.passed ? "Pass" : "Fail"), el("div", {}, el("b", {}, c.name), el("small", {}, c.detail)))));
    $("rp-links").hidden = wanted === "weekly" || !!run;
    $("rp-replay").disabled = !r.trades;
    boxes(r);
    story(r);
  }
  $("rp-back").onclick = () => (location.hash = $("rp-back").dataset.to);
  $("rp-run").onchange = event => {
    archiveRun = event.target.value;
    report();
  };
  $("rp-pick").onchange = event => {
    picked = event.target.value;
    report();
  };

  // Prop

  let firm = null, simulating = 0;
  const knobs = {win: v => v + "%", reward: v => (+v).toFixed(1) + "x", stop: v => v, micros: v => v};
  function firms() {
    $("firms").replaceChildren(...data.firms.firms.map(f => el("button", {type: "button", class: "firm", "data-firm": f.key, "aria-pressed": String(f === firm), on: {click: () => choose(f)}},
      el("b", {}, f.name), el("small", {}, f.plan), el("small", {}, f.facts.find(([a]) => a === "Price")?.[1]),
      f.paths.includes(data.firms.first) ? el("em", {}, "Your first choice") : null)));
  }
  function choose(f) {
    firm = f;
    pressed($("firms"), "firm", f.key);
    $("pr-name").textContent = `${f.name}, ${f.plan}`;
    pairs($("pr-facts"), f.facts);
    $("pr-unsure").replaceChildren(...f.unsure.map(t => el("li", {}, t + ".")));
    $("p-path").replaceChildren(...f.paths.map(p => el("option", {value: p}, {standard: "Winning days", consistency: "Steady profit"}[p] ?? "Standard")));
    $("pr-pathbox").hidden = f.paths.length < 2;
    simulate();
  }
  async function simulate() {
    const id = ++simulating;
    for (const [key, format] of Object.entries(knobs)) $("o-" + key).textContent = format($("p-" + key).value);
    $("pr-verdict").textContent = "Simulating 500 years";
    loading("prop", !$("pr-table").hasChildNodes());
    const value = await attempt(() => call("prop/run", {win: +$("p-win").value, reward: +$("p-reward").value, stop: +$("p-stop").value, micros: +$("p-micros").value, path: $("p-path").value, daily: false}));
    if (id !== simulating) return;
    loading("prop", false);
    if (!value) return void ($("pr-verdict").textContent = "");
    const {result: r, control: c} = value;
    tally($("pr-pass"), Math.round(r.pass_rate * 100), v => v + "%");
    paint($("fan"), Charts.fan(value.fan, value.limits), 1500);
    const quick = value.fan.filter(f => f.end === "passed").map(f => f.path.length - 1).sort((a, b) => a - b);
    $("pr-days").replaceChildren(...(quick.length ? ["Half of the accounts that passed here did it within ", bold(quick[Math.floor((quick.length - 1) / 2)] + " trading days"), "."] : ["None of these accounts passed within 60 days."]));
    const lines = [["Average year", v => [money(v.mean_net_cents / 100), "n " + tone(v.mean_net_cents)]], ["Bad year, 1 in 20", v => [money(v.p5_net_cents / 100), "n"]],
      ["Years that end ahead", v => [pct(v.profit_chance), "n"]], ["Years with a payout", v => [pct(v.payout_chance), "n"]], ["Fees in a year", v => [usd(v.mean_fees_cents / 100), "n"]]];
    table($("pr-table"), ["", ["This record", "n"], ["No skill", "n"]], lines.map(([label, show]) => row([label, show(r), show(c)])));
    $("pr-verdict").textContent = value.verdict;
  }
  let settle = 0;
  $("pr-form").oninput = event => {
    if (knobs[event.target.id.slice(2)]) $("o-" + event.target.id.slice(2)).textContent = knobs[event.target.id.slice(2)](event.target.value);
    clearTimeout(settle);
    settle = setTimeout(simulate, 350);
  };
  $("pr-form").onsubmit = event => event.preventDefault();

  // Practice desk: Live, Trades and Bots read the same state

  const PACE = 600, SPAN = 72, tape = {}, days = {};
  let look = null;  // where the chart is looking when it is not following the newest price: {day, from, trade}
  let playing = false, speed = 1, waiting = false;
  const botName = key => data.desk.bots.find(b => b.key === key)?.name ?? key;

  const same = (a, b) => a?.session === b?.session && a?.opened === b?.opened;
  const dayKey = day => `${data.desk.account}/${day}/${data.desk.trades.filter(t => t.day === day).length}`;
  // The trade before (1) or after (-1) the picked one, or the part of the chart in view. The list is newest first.
  function beside(by) {
    const list = data.desk.trades, at = list.findIndex(t => same(t, look?.trade));
    if (at >= 0) return list[at + by];
    if (!look) return by > 0 ? list[0] : undefined;
    const gone = t => t.day < look.day || (t.day === look.day && t.opened < look.from + SPAN);
    return by > 0 ? list.find(gone) : list.findLast(t => !gone(t));
  }
  function drawTape(fresh, ms = fresh ? 900 : PACE) {
    const d = data.desk, day = look?.day ?? d.day, today = day === d.day, old = days[dayKey(day)], bars = today ? d.bars : old?.bars ?? [];
    const list = d.trades, picked = look?.trade;
    if (look) look.from = clamp(look.from, 0, Math.max(0, bars.length - SPAN));
    const from = look ? look.from : Math.max(0, bars.length - SPAN), to = from + SPAN + 8;
    if (fresh || tape.day !== day) tape.now = null;
    tape.day = day;
    $("lv-see").textContent = picked ? `Day ${picked.day}, ${clock(picked.opened)}. ${botName(picked.bot)} went ${picked.side > 0 ? "long" : "short"} with ${picked.size} ${picked.size === 1 ? "micro" : "micros"}. ` +
      `${{Stop: "It hit its stop", Target: "It hit its target", "End of day": "It closed at the end of the day"}[picked.reason] ?? "You stopped it"} at ${clock(picked.closed)}, ${money(picked.net / 100)}.` :
      look ? `Looking back at day ${day}.` : "Drag the chart to look back.";
    $("lv-older").disabled = !beside(1);
    $("lv-newer").disabled = !beside(-1);
    $("lv-now").hidden = !look;
    if (!bars.length) return paint($("tape"), (g, w, h) => {
      g.fillStyle = css("--dim");
      g.textAlign = "center";
      g.font = '15px Geist, sans-serif';
      g.fillText(d.status === "trading" && d.day > 1 ? `Press Play to start day ${d.day}.` : "Press Play to open the practice market.", w / 2, h / 2);
    });
    // A trade that closed since then changes what this day holds
    if (look && !old && !turning) {
      turning = true;
      fetchDay(day).then(got => {
        turning = false;
        if (got && look) drawTape(false, 0);
      });
    }
    // Looking back shows what the bot saw for the picked trade, or for every trade in sight. Following shows the open trade.
    const p = d.position, saw = picked ? old?.setups.filter(s => s.opened === picked.opened) ?? [] : look ? old?.setups ?? [] : [], open = today && !picked ? p : null;
    const marks = [...saw.flatMap(s => s.marks), ...(today && !picked && (p ?? d.order)?.marks || [])].filter(m => m[3] >= from && m[2] <= to);
    const lines = open ? [[open.target_at, "Target", "--good"], [open.stop_at, "Stop", "--bad"], [open.entry, "Entry", "--ink"]] : picked && saw.length ? [[saw[0].target_at, "Target", "--good"], [saw[0].stop_at, "Stop", "--bad"]] : [];
    paint($("tape"), Charts.candles({bars, from, to, side: picked?.side ?? p?.side ?? 1, marks, levels: today ? d.levels : old.levels, last: today && bars.length <= to, view: tape,
      trades: picked ? [{...picked, label: picked.side > 0 ? "Long" : "Short"}] : list.filter(t => t.day === day).map(t => ({...t, label: `${botName(t.bot)} ${t.side > 0 ? "long" : "short"}`})),
      lines: lines.map(([price, label, color]) => ({price, label, color, start: (open ?? picked).opened}))}), ms, fresh ? undefined : k => k);
  }
  const fetchDay = async day => days[dayKey(day)] ??= await attempt(() => call("desk/day", {day}));
  async function lookAt(trade) {
    if (!await fetchDay(trade.day)) return;
    look = {day: trade.day, from: (trade.opened + trade.closed) / 2 - SPAN / 2 - 4, trade};
    if (screen === "live") drawTape(false, 250);
    else location.hash = "live";
  }
  // Pan by a number of minutes, on into the day before or after. Reaching the newest price goes back to following it.
  let turning = false;
  async function pan(minutes, ms = 0) {
    const d = data.desk, day = look?.day ?? d.day, end = Math.max(0, (day === d.day ? d.bars : days[dayKey(day)].bars).length - SPAN), from = (look?.from ?? end) + minutes;
    if (turning || !minutes || (!look && (minutes > 0 || (day === 1 && !end)))) return;
    const next = from < 0 && day > 1 ? day - 1 : from > end && day < d.day ? day + 1 : day;
    if (next !== day || !look) {
      turning = true;
      const got = await fetchDay(next);
      turning = false;
      if (!got) return;
    }
    look = next === day ? {day, from, trade: look?.trade} : {day: next, from: next < day ? Infinity : 0};
    if (minutes > 0 && look.day === d.day && look.from >= Math.max(0, d.bars.length - SPAN)) look = null;
    drawTape(false, ms);
  }
  $("lv-older").onclick = () => lookAt(beside(1));
  $("lv-newer").onclick = () => lookAt(beside(-1));
  $("lv-now").onclick = () => {
    look = null;
    drawTape(false, 250);
    $("tape").focus({focusVisible: false});
  };
  const slot = () => ($("tape").clientWidth - 78) / (SPAN + 8);
  $("tape").onpointerdown = event => {
    if (event.button) return;
    let x = event.clientX;
    $("tape").setPointerCapture(event.pointerId);
    $("tape").onpointermove = e => {
      pan((x - e.clientX) / slot());
      x = e.clientX;
    };
  };
  $("tape").onpointerup = $("tape").onpointercancel = () => ($("tape").onpointermove = null);
  $("tape").onkeydown = event => {
    const by = {ArrowLeft: -10, ArrowRight: 10}[event.key];
    if (!by) return;
    event.preventDefault();
    pan(by, 150);
  };
  // The wheel moves the chart sideways, unless the page itself needs it to scroll
  $("tape").addEventListener("wheel", event => {
    const side = Math.abs(event.deltaX) > Math.abs(event.deltaY) || event.shiftKey;
    if (!side && document.documentElement.scrollHeight > innerHeight + 1) return;
    event.preventDefault();
    pan((event.deltaX || event.deltaY) / slot());
  }, {passive: false});

  function live(fresh) {
    const d = data.desk;
    if (!d) return;
    $("lv-balance").textContent = money(d.balance / 100);
    $("lv-balance").className = tone(d.balance);
    const ended = {passed: "This practice account reached its target", failed: "This practice account hit its loss limit"}[d.status];
    $("lv-line").textContent = ended ?? `Day ${d.day}, ${d.minute < 0 ? "before the open" : clock(d.minute)}. ${d.stopped ? "Everything is stopped" : d.day_stopped ? "Daily loss limit reached" : money(d.today / 100) + " today"}`;
    $("lv-play").replaceChildren(el("kbd", {}, "Space"), ended ? "New account" : playing ? "Pause" : "Play");
    $("lv-stop").textContent = d.stopped ? "Allow trading again" : "Stop everything";
    $("lv-stop").classList.toggle("halt", !d.stopped);
    pressed($("speed"), "speed", speed);
    const p = d.position, order = d.order;
    drawTape(fresh);
    $("lv-firm").textContent = d.firm;
    $("lv-room").replaceChildren(room(d));
    const facts = [["Room before it fails", usd((d.balance - d.floor) / 100)], ["Room left today", usd(Math.max(0, d.daily_loss + d.today) / 100)]];
    pairs($("lv-facts"), facts);
    $("lv-count").textContent = d.trade_count ? `${count(d.trade_count)} ${d.trade_count === 1 ? "trade" : "trades"}, ${pct(d.wins / d.trade_count)} won` : "No trades yet";
    $("lv-position").replaceChildren(p ? el("div", {class: "open"}, el("b", {class: tone(p.open_net)}, money(p.open_net / 100)),
      el("p", {class: "dim"}, `${p.side > 0 ? "Long" : "Short"} ${p.size} ${p.size === 1 ? "micro" : "micros"} from ${clock(p.opened)}, by ${botName(p.bot)}`)) :
      el("p", {class: "dim"}, order ? `${botName(order.bot)} enters at the next minute.` : "None. Only one trade can be open at a time."));
    const on = d.bots.filter(b => b.on);
    $("lv-bots").replaceChildren(...(on.length ? on.map(b => el("li", {class: b.busy ? "busy" : ""}, b.name, el("span", {class: b.busy ? "" : b.trades ? tone(b.net) : "idle"}, b.busy ? "In a trade" : b.trades ? money(b.net / 100) : "Watching"))) :
      [el("li", {}, "Every bot is off. Turn some on in Bots.")]));
  }
  async function tick(minutes) {
    if (waiting) return;
    waiting = true;
    const d = await call("desk/step", {count: minutes}).catch(error => {
      warn(error.message);
      playing = false;
    });
    waiting = false;
    const before = data.desk.trade_count;
    if (d) data.desk = d;
    if (data.desk.status !== "trading" || data.desk.stopped) playing = false;
    if (!playing) doing();
    if (screen === "live") live();
    else if (data.desk.trade_count !== before && ["overview", "trades"].includes(screen)) ({overview, trades})[screen](false);
  }
  function play() {
    clearInterval(moving);
    if (playing) moving = setInterval(() => (playing ? tick(speed) : clearInterval(moving)), PACE);
    doing();
    live();
  }
  const deskCall = (path, body) => attempt(async () => {
    data.desk = await call("desk/" + path, body);
  });
  $("lv-play").onclick = async () => {
    if (data.desk.status !== "trading") {
      await deskCall("reset");
      look = null;
      return live(true);
    }
    if (data.desk.stopped) await deskCall("resume");
    playing = !playing;
    play();
  };
  addEventListener("keydown", event => {
    if (event.key !== " " || event.repeat || screen !== "live" || !ready || $("ask").open || event.target.closest("button, a, input, select")) return;
    event.preventDefault();
    $("lv-play").click();
  });
  $("speed").onclick = event => {
    if (!event.target.dataset.speed) return;
    speed = +event.target.dataset.speed;
    pressed($("speed"), "speed", speed);
  };
  $("lv-stop").onclick = async () => {
    playing = false;
    clearInterval(moving);
    doing();
    await deskCall(data.desk.stopped ? "resume" : "stop");
    live();
  };

  let only = "", shown = [];
  function trades(fresh) {
    const d = data.desk;
    if (!d) return;
    const used = d.bots.filter(b => b.trades);
    if (only && !used.some(b => b.key === only)) only = "";
    $("tr-filter").hidden = used.length < 2;
    $("tr-filter").replaceChildren(el("button", {type: "button", "data-bot": ""}, "All"), ...used.map(b => el("button", {type: "button", "data-bot": b.key}, b.name)));
    pressed($("tr-filter"), "bot", only);
    const list = d.trades.filter(t => !only || t.bot === only), net = list.reduce((n, t) => n + t.net, 0);
    shown = [...list].reverse();
    $("tr-net").textContent = money(net / 100);
    $("tr-net").className = tone(net);
    const wins = list.filter(t => t.net > 0).length;
    $("tr-empty").hidden = list.length + d.blocked.length > 0;
    $("tr-refused").hidden = !d.blocked.length;
    $("tr-body").hidden = !$("tr-empty").hidden;
    $("tr-line").textContent = list.length ? `from ${count(list.length)} trades, ${pct(wins / list.length)} won` : "No trades yet";
    const total = [0], drop = [0], ticks = [];
    let best = 0;
    shown.forEach((t, i) => {
      total.push(total[i] + t.net / 100);
      best = Math.max(best, total[i + 1]);
      drop.push(total[i + 1] - best);
      if (t.day !== shown[i - 1]?.day) ticks.push([i + 1, "Day " + t.day]);
    });
    const lost = list.length - wins, side = up => list.filter(t => t.net > 0 === up).reduce((n, t) => n + t.net, 0) / 100;
    pairs($("tr-numbers"), [["Average win", wins ? money(side(true) / wins) : "None"], ["Average loss", lost ? usd(side(false) / lost) : "None"], ["Average trade", list.length ? money(net / 100 / list.length) : "None", net < 0 ? "bad" : ""],
      ["Worst drop", usd(Math.min(...drop))], ["Orders refused", count(d.blocked_count)]]);
    const curve = pick => Charts.curve(total, {pick}), under = pick => Charts.under(drop, [], {ticks, pick}), each = pick => Charts.results(shown.map(t => t.net), pick == null ? null : pick - 1);
    const point = pick => {
      const t = shown[pick - 1];
      paint($("tr-curve"), curve(pick), fresh ? 900 : 0);
      paint($("tr-under"), under(pick), fresh ? 900 : 0);
      paint($("bars"), each(pick), fresh ? 900 : 0);
      $("bars-tip").textContent = t ? `Day ${t.day}, ${clock(t.opened)} to ${clock(t.closed)}. ${botName(t.bot)}, ${t.side > 0 ? "long" : "short"} ${t.size} micros. ${t.reason}. ${money(t.net / 100)}, ${money(total[pick])} in total.` : list.length ? "Point at a chart to see a trade." : "";
    };
    point(null);
    fresh = false;
    for (const [node, draw] of [[$("tr-curve"), curve], [$("tr-under"), under], [$("bars"), each]]) probe(node, total.length, draw, point, node.id === "bars" ? .5 : 0);  // a bar covers the space before its point
    const price = v => (v / 4).toLocaleString("en-US", {minimumFractionDigits: 2});
    sortable($("tr-table"), list.length ? ["Opened", "Bot", "Side", ["Size", "n"], ["In", "n"], ["Out", "n"], "Closed by", ["Risked", "n"], ["Result", "n"]] : [], list.map(t => row([[el("button", {type: "button", class: "link", on: {click: () => lookAt(t)}}, `Day ${t.day}, ${clock(t.opened)}`), "", t.day * 1000 + t.opened], botName(t.bot), t.side > 0 ? "Long" : "Short", [t.size, "n"], [price(t.entry), "n"], [price(t.exit), "n"], t.reason, [usd(t.risk / 100), "n"], [money(t.net / 100), "n " + tone(t.net)]])));
    if (!list.length) $("tr-table").replaceChildren(el("caption", {class: "dim"}, "None so far."));
    sortable($("tr-blocked"), d.blocked.length ? ["When", "Bot", "Why"] : [], d.blocked.map(b => row([[`Day ${b.day}, ${clock(b.minute)}`, "", b.day * 1000 + b.minute], botName(b.bot), b.reason])));
  }
  $("tr-filter").onclick = event => {
    if (event.target.dataset.bot == null) return;
    only = event.target.dataset.bot;
    trades(true);
  };

  let lit = null;
  function bots(fresh) {
    const d = data.desk;
    if (!d) return;
    const on = d.bots.filter(b => b.on).length, used = d.bots.filter(b => b.trades);
    $("bt-on").textContent = on;
    $("bt-line").textContent = `of ${d.bots.length} bots are on`;
    $("bt-sub").textContent = data.lab?.state === "finished" ? "Turning one on here only affects the practice account." : "None has passed its tests yet, so this is only a rehearsal.";
    if (!used.some(b => b.key === lit)) lit = used.reduce((a, b) => (!a || b.net > a.net ? b : a), null)?.key;
    $("bt-note").textContent = used.length ? "Practice profit on made-up prices, after costs. Point at a bot below to light its line." : "Lines appear once the practice market has run on the Live screen.";
    $("bt-chart").hidden = !used.length;
    const draw = ms => paint($("bt-chart"), Charts.compare(used.map(b => ({key: b.key, name: b.name, values: b.curve.map(v => v / 100)})), lit), ms);
    if (used.length) draw(fresh ? 900 : 0);
    const minis = [];
    const rows = [...d.bots].sort((a, b) => b.on - a.on).map(b => {
      const flip = el("button", {type: "button", class: "switch", role: "switch", "aria-checked": String(b.on), "aria-label": b.name, id: "bot-" + b.key, on: {click: async () => {
        await deskCall("bot", {bot: b.key, on: !b.on});
        bots();
        $("bot-" + b.key).focus();
      }}});
      const best = data.lab?.ideas?.filter(i => i.name === b.name && i.checks).map(i => i.checks.filter(Boolean).length) ?? [], mini = b.trades ? el("canvas", {"data-h": 30, "aria-hidden": "true"}) : null;
      if (mini) minis.push([mini, b]);
      const light = () => {
        if (!b.trades || lit === b.key) return;
        lit = b.key;
        draw(0);
      };
      const line = row([[flip, "", b.on ? 0 : 1], el("div", {}, b.name, el("small", {}, b.rule)), [b.trades ? `${b.wins} of ${b.trades}` : "No trades", "n", b.trades ? b.wins / b.trades : null],
        [best.length ? `${Math.max(...best)} of ${data.lab.checks.length}` : "Not run", "n"], [b.trades ? el("div", {class: "gain"}, mini, el("span", {}, money(b.net / 100))) : "", "n " + tone(b.net), b.trades ? b.net : null]]);
      line.className = b.on ? "on" : "off";
      line.addEventListener("pointerenter", light);
      line.addEventListener("focusin", light);
      return line;
    });
    sortable($("bt-list"), ["On", "Bot", ["Won", "n"], ["Tests passed", "n"], ["Practice", "n"]], rows);
    for (const [mini, b] of minis) paint(mini, Charts.curve(b.curve.map(v => v / 100), {plain: true}));
  }
  $("bt-reset").onclick = async () => {
    if (!await sure("Start a new practice account?", "The current one ends here. Its trades stay saved but leave this screen.", "Start a new one")) return;
    playing = false;
    doing();
    await deskCall("reset");
    look = null;
    bots(true);
  };

  // System

  // A small drawn mark so Ready and Check never rest on color alone
  function mark(ok) {
    const ns = document.querySelector("svg").namespaceURI, svg = document.createElementNS(ns, "svg"), shape = document.createElementNS(ns, ok === false ? "path" : "circle"), inner = document.createElementNS(ns, "path");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    if (ok === false) shape.setAttribute("d", "M12 3l10 18H2z");
    else for (const [k, v] of Object.entries({cx: 12, cy: 12, r: 9.5})) shape.setAttribute(k, v);
    inner.setAttribute("d", ok === false ? "M12 9.5v5M12 17.5v.5" : ok ? "M7.5 12.5l3 3 6-6.5" : "M8 12h8");
    svg.append(shape, inner);
    return svg;
  }

  async function queueSummary() {
    const s = await attempt(() => call("overnight/summary"));
    if (screen !== "system") return;
    $("sy-opt").hidden = !s?.ready || !["running", "stopped"].includes(s.state);
    $("sy-results").hidden = s?.state !== "finished";
    $("sy-recover").checked = !!s?.recovery_enabled;
    $("sy-summary").textContent = !s?.ready ? "Queue unavailable." :
      `Plan ${s.plan.slice(0, 8)} · ${s.state} · ${s.completed} of ${s.total} complete` +
      (s.state === "finished" ? ` · ${s.failed.length} failed · ${s.total - s.failed.length} passed` : "") +
      (s.worker_error ? " · " + s.worker_error : "");
  }
  $("sy-recover").onchange = async event => {
    const input = event.target;
    input.disabled = true;
    await attempt(() => call("overnight/recovery", {plan: data.lab.id, enabled: input.checked}));
    input.disabled = false;
    await queueSummary();
  };
  async function system() {
    queueSummary();
    loading("system", !data.system);
    data.system = await attempt(() => call("system/status")) ?? data.system;
    loading("system", false);
    if (!data.system) $("sy-line").textContent = "This PC did not answer";
    const s = data.system, lab = data.lab, when = t => (t ? new Date(t).toLocaleString("en-US", {weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit"}) : "Never");
    if (!s || screen !== "system") return;
    const running = lab?.state === "running", list = [
      [s.plugged, s.plugged === false ? "It is on battery" : s.plugged ? "It is plugged in" : "Power", s.plugged === false ? `${s.battery ?? "?"}% left. Plug it in, or it will die or sleep before morning.` : "Leave the charger in all night."],
      [s.sleep == null ? null : s.sleep === 0, s.sleep === 0 ? "It never sleeps by itself while plugged in" : s.sleep ? `It sleeps after ${Math.round(s.sleep / 60)} minutes` : "Sleep timer", s.sleep ? "Set Sleep to Never in Settings, System, Power." : "The screen can still turn off. That is fine."],
      [s.lid == null ? null : s.lid === 0, s.lid === 0 ? "Closing the lid is safe" : s.lid ? "Closing the lid puts it to sleep" : "Lid", s.lid ? "Leave the lid open tonight. You can change it in Control Panel, Power Options, Choose what closing the lid does." : "The PC stays awake with the lid shut."],
      [running || lab?.state === "finished", {running: "Approved tests are running", finished: "The tests are finished", stopped: "The tests stopped early", waiting: "No tests are running"}[lab?.state] ?? "Price history is missing",
        {running: `${lab?.done} of ${lab?.total} ideas done. Each one is saved as it finishes.`, finished: "There is nothing left to run overnight.", stopped: "Press Carry on in Tests. Finished ideas are kept.", waiting: "Nothing will happen overnight until you approve the plan in Tests."}[lab?.state] ?? "Tests cannot run without it."],
    ];
    const bad = list.filter(i => i[0] === false).length;
    $("sy-line").textContent = running ? "Tests are running" : "Nothing is running right now";
    $("sy-sub").textContent = bad ? `${bad} ${bad === 1 ? "thing" : "things"} to check before an overnight run: ${list.filter(i => i[0] === false).map(i => i[1]).join(". ")}.` : "This PC is ready for an overnight run.";
    $("sy-ready").replaceChildren(...list.map(([ok, title, text]) => el("li", {}, el("span", {class: ok ? "ok" : ok === false ? "bad" : "dim"}, mark(ok), ok ? "Ready" : ok === false ? "Check" : "Unknown"), el("div", {}, bold(title), el("p", {}, text)))));
    table($("sy-work"), ["What", "Window closed", "PC asleep", "PC restarted"], [
      ["Approved tests", "Keep going", "Pause, then go on", "Stop. Press Carry on in Tests. Finished ideas are kept"],
      ["Practice market", "Stops and keeps its place", "Pauses", "Stops and keeps its place"],
      ["Paper trading on live prices", "Not built yet", "", ""]].map(cells => row(cells)));
    sortable($("sy-jobs"), s.jobs?.length ? ["Job", "What it does", "Last run", "Next run", "State"] : [], [...s.jobs ?? []].sort((a, b) => !!a.retired - !!b.retired).map(j => Object.assign(row([j.name, j.does, [j.last ? when(j.last) + (j.ok ? "" : ", failed") : "Never", "", j.last ? Date.parse(j.last) : null], [j.on ? when(j.next) : "Off", "", j.on && j.next ? Date.parse(j.next) : null], j.retired ? "Safe to delete" : j.on ? "On" : "Off"]), j.retired ? {className: "old"} : {})));
    if (!s.jobs?.length) $("sy-jobs").replaceChildren(el("caption", {class: "dim"}, s.jobs ? "None saved." : "Windows did not answer."));
  }

  // Only completed development logs feed the diagnostics. No setup is selected here.
  let replayKey, replayIndex, insightKey, insightRun;
  const replayIdea = (key, index = 0) => { replayKey = key; replayIndex = index; location.hash = "playback"; };
  $("rp-replay").onclick = () => replayIdea(picked);
  $("rp-insights").onclick = () => { insightKey = picked; location.hash = "insights"; };
  $("in-pick").onchange = event => { insightKey = event.target.value; showRates(); };
  $("in-replay").onclick = () => replayIdea(insightKey);
  $("in-report").onclick = () => openReport(insightKey);

  async function insights() {
    const lab = data.lab, status = $("in-status");
    $("in-body").hidden = true;
    if (lab?.state !== "finished") {
      status.textContent = lab ? "Insights appear when the current test plan finishes." : "Test status unavailable. Reopen the app to retry.";
      return;
    }
    status.textContent = "Reading completed tests…";
    if (insightRun?.run_id !== lab.id) insightRun = await attempt(() => call("lab/insights"));
    if (screen !== "insights") return;
    const run = insightRun;
    if (!run?.ready || run.state !== "finished" || run.run_id !== lab.id) {
      status.textContent = "Could not match the saved reports to this plan. Reopen the app to refresh.";
      return;
    }
    status.textContent = "Plan " + lab.id.slice(0, 8) + " · Development history only. These diagnostics do not change the grades.";
    const ideas = lab.ideas;
    pairs($("in-counts"), [["Tested", count(ideas.length)], ["Positive net", count(ideas.filter(i => i.net > 0).length)],
      ["Positive at higher costs", count(ideas.filter(i => i.checks[2]).length)], ["Passed all checks", count(ideas.filter(i => i.passed).length)]]);
    $("in-findings").replaceChildren(...run.findings.filter(f => f.text).map(f => take(f.text)));
    const survivors = ideas.filter(i => i.net > 0 && !i.passed);
    if (survivors.length) {
      $("in-findings").append(el("h2", {}, "Profitable ideas that fell short"),
        el("ul", {class: "last"}, ...survivors.map(i => el("li", {}, el("div", {}, el("button", {type: "button", class: "link", on: {click: () => openReport(i.key)}}, `${i.name}, ${i.reward}x`)),
          bold(`${score(i)} of ${i.checks.length} passed`), el("span", {}, "Failed: " + lab.checks.filter((_, j) => !i.checks[j]).join(", "))))));
    }
    $("in-checks").replaceChildren(...[...run.failure_tallies].sort((a,b) => b.count - a.count).map(f =>
      el("div", {}, el("span", {}, f.reason), bold(count(f.count)),
        el("div", {class: "meter", vars: {"--v": pct(f.count / ideas.length)}}, el("i")))));
    const pick = $("in-pick");
    pick.replaceChildren(...ideas.map(i => el("option", {value: i.key}, `${i.name}, ${i.reward}x`)));
    if (!ideas.some(i => i.key === insightKey)) insightKey = (closest(ideas)[0] ?? ideas[0])?.key;
    pick.value = insightKey;
    $("in-body").hidden = false;
    showRates();
    const audit = await attempt(() => call("lab/audit"));
    if (!audit) return;
    const spread = sample => sample.spread == null ? "unavailable" : sample.spread.toFixed(4) + " across " + sample.usable + " scores";
    $("in-audit").replaceChildren(
      take("Daily ", word("Sharpe"), " dispersion was " + spread(audit.lab) + " for this plan and " + spread(audit.sweep) +
        " for Big Search. The luck test counts earlier attempts but uses this plan’s dispersion. The windows differ."),
      take("This plan compares two halves of reused history. A separate ", word("walk-forward"), " study still needs 504 training sessions, a one-session gap and 63-session test windows."),
      take("MNQ fees per side are $" + (audit.fee_cents / 100).toFixed(2) + " in the model and $" +
        (audit.official_fee_cents / 100).toFixed(2) + " in Lucid’s commission table as checked on " + audit.checked + ". Spread and ", word("slippage"), " are separate."),
      ...audit.unresolved.map(text => take(text)));
  }

  function showRates() {
    const rates = insightRun.conditional_rates.filter(r => r.idea_key === insightKey);
    const periods = {morning: "9:30 to 11:30", midday: "11:31 to 1:30", afternoon: "1:31 to close"}, order = Object.keys(periods);
    rates.sort((a,b) => order.indexOf(a.time_of_day) - order.indexOf(b.time_of_day) || a.side.localeCompare(b.side));
    const base = rates[0], cash = cents => (cents / 100).toLocaleString("en-US", {style: "currency", currency: "USD"});
    $("in-replay").disabled = !base;
    $("in-baseline").textContent = base ? "All trades · " + pct(base.baseline_rate) + " profitable · " +
      cash(base.baseline_expectancy_cents) + " average net per trade. Compare each group with this baseline." : "No filled trades in this test.";
    const range = (v, lo, hi) => el("span", {}, bold(pct(v)), el("small", {}, pct(lo) + "–" + pct(hi)));
    sortable($("in-rates"), base ? ["Entry ET", "Side", ...["Trades", "Target first", "Stop", "Other", "Profitable", "Avg. net", "vs. all"].map(name => [name, "n"])] : [],
      rates.map(r => row([[periods[r.time_of_day], "", order.indexOf(r.time_of_day)], r.side, ...[[count(r.n)], [range(r.target_rate, r.target_low, r.target_high), "", r.target_rate],
        [pct(r.stops / r.n)], [pct(r.other / r.n)], [range(r.rate, r.wilson_low, r.wilson_high), "", r.rate],
        [cash(r.expectancy_cents), tone(r.expectancy_cents)], [cash(r.expectancy_cents - r.baseline_expectancy_cents)]].map(([text, cls = "", sort]) => [text, "n " + cls, sort])])));
    const s = insightRun.scores[insightKey];
    $("in-score").replaceChildren(...s?.n ? ["Did time and direction improve target forecasts? On " + count(s.n) +
      " trades after a 20-trade warmup, the ", word("Brier score"), " was " + s.conditional.toFixed(4) + " versus " + s.baseline.toFixed(4) +
      " using all prior trades. Lower is better. Each estimate uses only earlier trades, with small groups pulled toward the baseline. This is exploratory."] :
      ["More than 20 trades are needed to compare forecasts."]);
    const bins = insightRun.calibration.find(c => c.idea_key === insightKey)?.bins;
    const box = $("in-calibration");
    box.replaceChildren();
    if (bins?.length) {
      const grid = el("table");
      table(grid, ["Predicted profit chance", "Observed profitable", "Trades"], bins.map(b => row([pct(b.predicted), pct(b.observed), count(b.n)])));
      box.append(el("h2", {}, "Saved odds model · profit calibration"), el("div", {class: "scroll"}, grid));
    }
  }

  // Meanings of words. Pointing at one, tapping it or reaching it with Tab shows the note, and Escape or moving on hides it.
  const note = $("note"), quiet = () => note.togglePopover(false);
  function explain({target}) {
    const at = target.closest?.("[data-tip]");
    if (!at) return quiet();
    note.textContent = at.dataset.tip;
    at.setAttribute("aria-describedby", "note");
    note.togglePopover(true);
    const box = at.getBoundingClientRect(), below = box.bottom + 8 + note.offsetHeight < innerHeight;
    note.style.left = clamp(box.left, 8, innerWidth - note.offsetWidth - 8) + "px";
    note.style.top = (below ? box.bottom + 8 : box.top - note.offsetHeight - 8) + "px";
  }
  for (const type of ["pointerover", "focusin"]) document.addEventListener(type, explain);
  document.addEventListener("focusout", quiet);
  document.documentElement.addEventListener("pointerleave", quiet);
  addEventListener("scroll", quiet, true);
  addEventListener("keydown", event => event.key === "Escape" && quiet());
  all("dfn").forEach(d => d.replaceWith(word(d.textContent)));

  // Screens and start

  const screens = {
    scout: () => Scout.show(call),
    start: () => { start(true); Scout.launchSummary(call); }, overview: () => overview(true), ideas: () => ideas(true), tests, report, system, live: () => live(true), trades: () => trades(true), bots: () => bots(true),
    insights,
    playback: () => {
      Historical.show(data.lab, call, replayKey, replayIndex);
      replayKey = replayIndex = undefined;
    },
    review: autoReview,
    prop: () => {
      if (!data.firms) return;
      firm ??= data.firms.firms.find(f => f.paths.includes(data.firms.first));
      firms();
      choose(firm);
    },
  };
  function show() {
    const name = location.hash.slice(1) || "start";
    places[screen] = scrollY;
    if (screen === "playback") Historical.hide();
    screen = screens[name] ? name : "overview";
    document.body.classList.toggle("starting", screen === "start");
    all("main")[0].inert = !ready && screen !== "start";
    all("main > section").forEach(s => (s.hidden = s.id !== screen));
    all(".tabs a").forEach(a => (a.hash === "#" + screen ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
    $("rp-back").hidden = !$("rp-back").dataset.to;
    document.title = (screen === "start" ? "" : title(screen) + ", ") + "Trading Research";
    if (ready) screens[screen]();
    else loading(screen, true);
    scrollTo(0, places[screen] ?? 0);
  }

  const menu = open => {
    all(".rail")[0].classList.toggle("shown", open);
    $("menu").setAttribute("aria-expanded", String(open));
  };
  $("menu").onclick = () => menu($("menu").getAttribute("aria-expanded") === "false");
  $("tabs").onclick = event => {
    if (!event.target.hash) return;
    menu(false);
    delete $("rp-back").dataset.to;
  };

  let resize = 0;
  addEventListener("resize", () => {
    clearTimeout(resize);
    resize = setTimeout(Charts.repaint, 80);
  });
  document.fonts.ready.then(Charts.repaint);
  addEventListener("hashchange", () => {
    if ($("retry").hidden) warn();
    show();
  });

  const load = (key, path) => call(path).then(value => (data[key] = value)).catch(error => warn(error.message, true));
  show();
  if (screen === "start") $("st-open").focus({focusVisible: false});
  Promise.all([load("search", "evidence/search"), load("lab", "lab/status"), load("firms", "firms"), load("desk", "desk/state")]).then(() => {
    $("rv-setup").append(el("option", {value: ""}, "Any setup"), ...(data.desk?.bots ?? []).map(b => el("option", {value: b.key}, b.name)));
    ready = true;
    all(".loading").forEach(s => loading(s.id, false));
    show();
    watch();
  });
})();
