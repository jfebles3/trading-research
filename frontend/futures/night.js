(() => {
  "use strict";
  const {css, money, usd, clamp, paint} = Charts;
  const $ = id => document.getElementById(id);
  const all = (selector, from = document) => [...from.querySelectorAll(selector)];
  const count = n => n.toLocaleString("en-US");
  const pct = v => Math.round(v * 100) + "%";
  const FAMILY = {continuation: "Continuation", ict: "ICT setups", session: "Session setups", retest: "Second chance"};
  const data = {};
  let screen = "", moving = 0;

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
  const row = (cells, tag = "td") => el("tr", {}, ...cells.map(c => {
    const [text, cls] = Array.isArray(c) ? c : [c];
    return el(tag, cls ? {class: cls} : {}, text);
  }));
  const table = (node, head, rows) => node.replaceChildren(el("thead", {}, row(head, "th")), el("tbody", {}, ...rows));
  const tone = v => (v < 0 ? "bad" : v > 0 ? "good" : "");
  const pressed = (group, key, value) => all("button", group).forEach(b => b.setAttribute("aria-pressed", String(b.dataset[key] === String(value))));
  const clock = minute => {
    const m = 570 + minute, hour = Math.floor(m / 60);
    return `${hour > 12 ? hour - 12 : hour}:${String(m % 60).padStart(2, "0")}`;
  };

  async function call(path, body = {}) {
    const response = await fetch("/api/" + path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
    const value = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(value.error || "The app did not answer.");
    if (value.routing !== false) throw new Error("Unexpected answer from the app.");
    return value;
  }
  function warn(text = "") {
    $("alert").textContent = text;
    $("alert").hidden = !text;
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

  // Overview

  function overview(fresh) {
    const {search, lab, desk} = data;
    const markets = search?.ready ? Object.values(search.markets) : [];
    const sum = pick => markets.reduce((n, m) => n + pick(m), 0);
    const done = lab?.state === "finished" ? lab.ideas : [], waiting = done.length ? [] : lab?.ideas ?? [];
    const passed = sum(m => m.passed) + done.filter(i => i.passed).length;
    const stages = [["Tested", sum(m => m.nets.filter(v => v != null).length)], ["Made money", sum(m => m.won)], ["Higher costs", sum(m => m.solid)],
      ["Best few", sum(m => m.finalists.length)], ["Final check", sum(m => m.passed)]];
    tally($("ov-passed"), passed);
    $("ov-line").textContent = stages[0][1] ? `of ${count(stages[0][1] + done.length)} ideas have passed every test` : "ideas tested so far";
    $("ov-sub").textContent = passed ? "Next comes paper trading on live prices." : waiting.length ? `${waiting.length} new ideas are at the start line.` : "Most ideas fail. That is the tests doing their job.";
    $("ov-counts").replaceChildren(...stages.map(([label, n]) => el("li", {}, el("b", {}, count(n)), label)));
    if (stages[0][1]) paint($("race"), Charts.race(stages, waiting.map(i => css("--" + i.family))), fresh ? 2600 : 0);
    const go = $("ov-go");
    const next = {
      waiting: ["Read the test plan. Nothing runs until you approve it.", "Read the test plan", "#tests"],
      running: [`Tests are running: ${lab?.done} of ${lab?.total} ideas done.`, "Watch the tests", "#tests"],
      stopped: ["The tests stopped early. You can carry on where they left off.", "Go to the tests", "#tests"],
      finished: [passed ? "At least one idea passed. Read its report." : "Every new idea failed. The reports show why.", "Open the reports", "#report"],
    }[lab?.state] ?? ["Price history is missing on this PC, so new tests cannot run.", "Open the practice desk", "#live"];
    $("ov-next").textContent = next[0];
    go.textContent = next[1];
    go.href = next[2];
    if (desk) {
      $("ov-balance").textContent = money(desk.balance / 100);
      $("ov-balance").className = "big " + tone(desk.balance);
      paint($("ov-equity"), Charts.curve(desk.equity.length > 1 ? desk.equity.map(v => v / 100) : [0, 0], {plain: true}), fresh ? 1200 : 0);
      $("ov-desk").textContent = `Day ${desk.day}, ${count(desk.trade_count)} trades. Made-up prices, so this proves nothing yet.`;
    }
  }

  // Tests

  let testsView = "new", market = "MNQ";
  const spin = {turn: .62, pick: null};
  let land = null;

  function plan() {
    const lab = data.lab, box = $("plan");
    if (!lab?.ready) return box.replaceChildren(el("h2", {}, "No price history on this PC"), el("p", {}, "The tests need the saved Nasdaq history."));
    if (lab.state === "waiting" || lab.state === "stopped") {
      const facts = [[count(lab.total), "ideas, all listed below"], [usd(lab.risk / 100), "most a trade may lose"],
        [String(lab.checks.length), "tests, and an idea must pass all"], [count(lab.prior + lab.total), "tries counted, so luck has to be beaten"]];
      const again = lab.state === "stopped";
      box.replaceChildren(el("h2", {}, again ? `Stopped at ${lab.done} of ${lab.total}` : "The test plan"),
        el("p", {}, again ? lab.error || "Finished ideas are saved. Carrying on starts with the next one." :
          "It uses 2017 to 2024 prices that earlier tests already looked at, so a pass here only earns a place in paper trading. The last two years stay locked. The list and rules cannot change after you approve them."),
        el("ul", {}, ...facts.map(([big, small]) => el("li", {}, el("b", {}, big), small))),
        el("p", {class: "dim"}, "The tests: " + lab.checks.join(", ") + "."),
        el("div", {class: "row"}, el("button", {type: "button", class: "button primary", on: {click: approve}}, again ? "Carry on" : "Approve and start the tests"),
          el("span", {class: "dim"}, "Plan " + lab.id.slice(0, 8))));
    } else if (lab.state === "running") {
      box.replaceChildren(el("h2", {}, `Testing: ${lab.done} of ${lab.total} done`), el("div", {class: "meter", vars: {"--v": lab.done / lab.total * 100 + "%"}}, el("i")),
        el("p", {}, "You can close the app. Passes and fails appear once every idea is done, because the luck test needs all of them."),
        el("button", {type: "button", class: "button", on: {click: () => attempt(async () => { data.lab = await call("lab/stop"); tests(); })}}, "Stop"));
    } else {
      const good = lab.ideas.filter(i => i.passed).length;
      box.replaceChildren(el("h2", {}, "Finished"), el("p", {}, good ? `${good} passed all ${lab.checks.length} tests. Next is paper trading on live prices.` :
        `None passed all ${lab.checks.length} tests. Pick one below to see where it broke.`));
    }
  }
  function approve(event) {
    event.target.disabled = true;
    attempt(async () => {
      data.lab = await call("lab/approve", {plan: data.lab.id});
      watch();
    }).then(tests);
  }
  let watching = 0;
  function watch() {
    clearTimeout(watching);
    if (data.lab?.state !== "running") return;
    watching = setTimeout(async () => {
      data.lab = await call("lab/status").catch(() => data.lab);
      if (screen === "tests") tests();
      if (screen === "overview") overview(false);
      watch();
    }, 5000);
  }

  function ideas() {
    const groups = {};
    for (const idea of data.lab?.ideas ?? []) ((groups[idea.family] ??= {})[idea.name] ??= []).push(idea);
    $("lab-list").replaceChildren(...Object.entries(groups).map(([family, names]) => el("article", {class: "panel", vars: {"--f": `var(--${family})`}},
      el("h2", {}, FAMILY[family]), ...Object.entries(names).map(([name, tries]) => el("div", {class: "idea"}, el("b", {}, name), el("p", {}, tries[0].rule),
        el("ul", {}, ...tries.map(t => {
          const label = `Target ${t.reward}x risk`;
          if (!t.checks) return el("li", {class: "try"}, label, el("span", {class: "dim"}, t.trades == null ? "Not run" : `${t.trades} trades`));
          const ok = t.checks.filter(Boolean).length;
          return el("li", {}, el("button", {type: "button", class: "try", "aria-label": `${name}, ${label}: passed ${ok} of ${t.checks.length}`, on: {click: () => openReport(t.key)}},
            label, el("span", {class: "pips"}, ...t.checks.map(c => el("i", c ? {class: "ok"} : {}))), el("span", {class: tone(t.net)}, money(t.net / 100))));
        })))))));
  }

  function bigSearch(fresh) {
    const search = data.search;
    if (!search?.ready) return void ($("terrain-tip").textContent = "The Big Search has not run on this PC.");
    const m = search.markets[market] ?? Object.values(search.markets)[0], total = m.nets.filter(v => v != null).length;
    $("market").replaceChildren(...Object.keys(search.markets).map(key => el("button", {type: "button", "data-market": key}, {MNQ: "Nasdaq", MGC: "Gold"}[key])));
    pressed($("market"), "market", market);
    land = Charts.terrain(m.nets, spin);
    paint($("terrain"), land, fresh ? 1400 : 0);
    describe();
    const steps = [[total, "Tested"], [m.won, "Made money after costs"], [m.solid, "Still did with higher costs"], [m.finalists.length, "Best few"], [m.passed, "Passed the check years"]];
    $("funnel").replaceChildren(...steps.map(([n, label]) => el("li", {}, el("b", {}, count(n)), el("span", {vars: {"--v": Math.sqrt(n / total) * 100 + "%"}}, label))));
    table($("heat"), ["", "Any time", "Morning", "Midday", "Late"], m.heat.map(([family, minutes, values]) =>
      el("tr", {}, el("td", {}, `${family[0].toUpperCase() + family.slice(1)} ${minutes}m`), ...values.map(v => {
        const share = clamp(v / .5, 0, 1);
        return el("td", {class: share > .7 ? "hot" : "", vars: {"--v": share * 90 + "%"}}, pct(v));
      }))));
    const untested = m.finalists.filter(f => !f.trades).length;
    $("final-note").textContent = !m.finalists.length ? "No idea in this market was good enough to check." : untested ?
      `${untested} of ${m.finalists.length} never traded in the check years because their stops broke the old $50 limit. They get a second chance in the new test plan.` : "Checked once on later years.";
    table($("finals"), m.finalists.length ? ["Idea", ["Search years", "n"], ["Check years", "n"], ["Sure it is not luck", "n"], ["Result", "n"]] : [], m.finalists.map(f => row([f.text,
      [money(f.search), "n " + tone(f.search)], [f.trades ? `${money(f.check)} from ${f.trades} trades` : "No trades", "n"], [f.trades ? `${pct(f.sure)}, needs 99%` : "", "n"],
      [f.passed ? "Passed" : f.trades ? "Failed" : "Not tested", "n " + (f.passed ? "good" : f.trades ? "bad" : "")]])));
  }
  function describe() {
    const m = data.search.markets[market];
    if (!spin.pick) return void ($("terrain-tip").textContent = "Click a point to see which idea it is.");
    const [rule, filter] = spin.pick;
    $("terrain-tip").textContent = `${data.search.rules[rule]}, ${data.search.filters[filter]}: ${money(m.nets[rule * 40 + filter] ?? 0)}`;
  }

  function tests(fresh) {
    const lab = data.lab, finished = lab?.state === "finished", old = testsView === "old", found = data.search?.markets?.[market];
    pressed($("tests-view"), "view", testsView);
    $("view-new").hidden = old;
    $("view-old").hidden = !old;
    if (old) {
      tally($("lab-count"), found?.passed ?? 0);
      $("lab-line").textContent = `of ${count(found?.nets.filter(v => v != null).length ?? 0)} ${market === "MNQ" ? "Nasdaq" : "gold"} ideas passed`;
      $("lab-sub").textContent = "Real results from the finished Big Search.";
      return bigSearch(fresh);
    }
    tally($("lab-count"), finished ? lab.ideas.filter(i => i.passed).length : lab?.total ?? 0);
    $("lab-line").textContent = finished ? `of ${lab.total} new ideas passed` : "new ideas, ready to test";
    $("lab-sub").textContent = finished ? "Each bar is one test. Green passed." : "Every idea counts against us, so trying more makes passing harder.";
    plan();
    ideas();
  }
  $("tests-view").onclick = event => {
    if (!event.target.dataset.view) return;
    testsView = event.target.dataset.view;
    tests(true);
  };
  $("market").onclick = event => {
    if (!event.target.dataset.market) return;
    market = event.target.dataset.market;
    spin.pick = null;
    tests(true);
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
      color: css("--" + card.family), fade: open ? 1 : 0}), ms);
  }
  function showCard(c, open) {
    card = c;
    card.result = open ? outcome(c) : null;
    $("rv-title").textContent = c.title;
    $("rv-rule").textContent = c.rule + (c.side < 0 ? " Flipped for a short." : "") + (open ? ` ${new Date(c.opened).toLocaleDateString("en-US", {dateStyle: "long", timeZone: "America/New_York"})}.` : " The date and the rest of the day are hidden.");
    const n = c.counts, marked = n.correct + n.wrong + n.unsure;
    $("rv-counts").textContent = marked ? `${c.name}: ${n.correct} correct, ${n.wrong} wrong, ${n.unsure} unsure` : `${c.name}: none marked yet`;
    all("[data-mark]").forEach(b => (b.disabled = open));
    const verdict = $("rv-verdict");
    if (!open) verdict.textContent = "Did the bot spot this setup correctly?";
    else verdict.replaceChildren(el("b", {class: tone(card.result.r)}, `${card.result.r > 0 ? "+" : "−"}${Math.abs(card.result.r).toFixed(1)}R`), card.result.text + " Before costs.");
    drawCard(open ? 1700 : 900);
  }
  async function nextCard() {
    if (busy) return;
    busy = true;
    if (!card) $("rv-title").textContent = "Loading price history";
    const c = await attempt(() => call("review/next", {setup: $("rv-setup").value}));
    busy = false;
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
    if (screen !== "review" || event.ctrlKey || event.metaKey || event.altKey || event.target.matches("select, input")) return;
    const kind = {1: "correct", 2: "wrong", 3: "unsure"}[event.key];
    if (kind) mark(kind);
    else if (event.key.toLowerCase() === "n") nextCard();
  });

  // Report

  const reports = {};
  let picked = "weekly";
  const openReport = key => {
    picked = key;
    location.hash = "report";
  };
  async function report() {
    const pick = $("rp-pick"), done = data.lab?.state === "finished" ? data.lab.ideas : [];
    pick.replaceChildren(el("option", {value: "weekly"}, "Best weekly idea"), ...done.map(i => el("option", {value: i.key}, `${i.name}, ${i.reward}x`)));
    pick.value = picked;
    const wanted = picked;
    const r = reports[wanted] ??= await attempt(() => (wanted === "weekly" ? call("evidence/weekly") : call("lab/report", {key: wanted})));
    if (wanted !== picked || screen !== "report") return;
    if (!r) {
      $("rp-score").textContent = "";
      $("rp-line").textContent = "No finished report yet";
      return;
    }
    const ok = r.checks.filter(c => c.passed).length;
    $("rp-score").textContent = `${ok} of ${r.checks.length}`;
    $("rp-line").textContent = ok === r.checks.length ? "tests passed" : "tests passed. It needs all of them";
    $("rp-rule").textContent = `${r.name}. ${r.rule}`;
    paint($("rp-curve"), Charts.curve(r.curve, {split: r.split, labels: [r.years[0]?.[0] ?? "", r.years.at(-1)?.[0] ?? ""]}), 1500);
    const cards = r.checks.map(c => {
      const canvas = el("canvas", {"data-h": 158, role: "img", "aria-label": `${c.name}. ${c.detail}`});
      return [c, canvas, el("article", {class: "panel check"}, el("h2", {}, c.name, el("span", {class: c.passed ? "good" : "bad"}, c.passed ? "Pass" : "Fail")), el("p", {}, c.detail), canvas)];
    });
    $("rp-cards").replaceChildren(...cards.map(c => c[2]));
    cards.forEach(([c, canvas], i) => paint(canvas, Charts.pictures[c.name](r), 1100 + i * 90));
    if (r.calibration?.length) {
      $("rp-cards").append(el("article", {class: "panel check"}, el("h2", {}, "Does the model know its odds?"), el("p", {}, "What it predicted, and what happened. The closer the two, the better."),
        el("table", {}, el("thead", {}, row(["Predicted", ["Happened", "n"], ["Trades", "n"]], "th")), el("tbody", {}, ...r.calibration.map(([said, was, n]) => row([pct(said), [pct(was), "n"], [n, "n"]]))))));
    }
  }
  $("rp-pick").onchange = event => {
    picked = event.target.value;
    report();
  };

  // Prop

  let firm = null, simulating = 0;
  const knobs = {win: v => v + "%", reward: v => (+v).toFixed(1) + "x", stop: v => v, micros: v => v};
  function firms() {
    $("firms").replaceChildren(...data.firms.firms.map(f => el("button", {type: "button", class: "panel firm", "data-firm": f.key, "aria-pressed": String(f === firm), on: {click: () => choose(f)}},
      f.paths.includes(data.firms.first) ? el("em", {}, "Your first choice") : null, el("b", {}, f.name), el("small", {}, f.plan),
      el("dl", {}, ...f.facts.flatMap(([a, b]) => [el("dt", {}, a), el("dd", {}, b)])), el("small", {}, "Not confirmed or worth knowing: " + f.unsure.join(". ") + "."))));
  }
  function choose(f) {
    firm = f;
    pressed($("firms"), "firm", f.key);
    $("p-path").replaceChildren(...f.paths.map(p => el("option", {value: p}, {standard: "Winning days", consistency: "Steady profit"}[p] ?? "Standard")));
    $("pr-pathbox").hidden = f.paths.length < 2;
    simulate();
  }
  async function simulate() {
    const id = ++simulating;
    for (const [key, format] of Object.entries(knobs)) $("o-" + key).textContent = format($("p-" + key).value);
    $("pr-verdict").textContent = "Simulating 500 years";
    const value = await attempt(() => call("prop/run", {win: +$("p-win").value, reward: +$("p-reward").value, stop: +$("p-stop").value, micros: +$("p-micros").value, path: $("p-path").value, daily: false}));
    if (id !== simulating) return;
    if (!value) return void ($("pr-verdict").textContent = "");
    const {result: r, control: c} = value;
    tally($("pr-pass"), Math.round(r.pass_rate * 100), v => v + "%");
    paint($("fan"), Charts.fan(value.fan, value.limits), 1500);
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

  let playing = false, speed = 1, waiting = false;
  const botName = key => data.desk.bots.find(b => b.key === key)?.name ?? key;
  const botColor = key => `var(--${data.desk.bots.find(b => b.key === key)?.family})`;

  function live(fresh) {
    const d = data.desk;
    if (!d) return;
    $("lv-balance").textContent = money(d.balance / 100);
    $("lv-balance").className = tone(d.balance);
    const ended = {passed: "This practice account reached its target", failed: "This practice account hit its loss limit"}[d.status];
    $("lv-line").textContent = ended ?? `Day ${d.day}, ${d.minute < 0 ? "before the open" : clock(d.minute)}. ${d.stopped ? "Everything is stopped" : d.day_stopped ? "Daily loss limit reached" : money(d.today / 100) + " today"}`;
    $("lv-play").textContent = ended ? "New account" : playing ? "Pause" : "Play";
    $("lv-stop").textContent = d.stopped ? "Allow trading again" : "Stop everything";
    $("lv-stop").classList.toggle("halt", !d.stopped);
    pressed($("speed"), "speed", speed);
    const p = d.position, from = Math.max(0, d.bars.length - 150), order = d.order;
    if (d.bars.length) paint($("tape"), Charts.candles({bars: d.bars, from, to: Math.max(d.bars.length + 6, from + 90), side: p?.side ?? 1, marks: (p ?? order)?.marks ?? [], levels: d.levels,
      lines: p ? [{price: p.target_at, label: "Target", color: "--good", start: p.opened}, {price: p.stop_at, label: "Stop", color: "--bad", start: p.opened}, {price: p.entry, label: "Entry", color: "--ink", start: p.opened}] : [],
      color: p || order ? css("--" + d.bots.find(b => b.key === (p ?? order).bot).family) : null}), fresh ? 900 : 0);
    else paint($("tape"), (g, w, h) => {
      g.fillStyle = css("--dim");
      g.textAlign = "center";
      g.font = '15px "Plex Sans", sans-serif';
      g.fillText("Press Play to open the practice market.", w / 2, h / 2);
    });
    $("lv-firm").textContent = d.firm;
    paint($("gauge"), Charts.gauge(d), fresh ? 900 : 0);
    const facts = [["Room before it fails", usd((d.balance - d.floor) / 100)], ["Room left today", usd(Math.max(0, d.daily_loss + d.today) / 100)], ["Trades", count(d.trade_count)], ["Won", d.trade_count ? pct(d.wins / d.trade_count) : "None yet"]];
    $("lv-facts").replaceChildren(...facts.map(([a, b]) => el("div", {}, el("dt", {}, a), el("dd", {}, b))));
    $("lv-position").replaceChildren(p ? el("div", {class: "open"}, el("b", {class: tone(p.open_net)}, money(p.open_net / 100)),
      el("p", {class: "dim"}, `${p.side > 0 ? "Long" : "Short"} ${p.size} ${p.size === 1 ? "micro" : "micros"} from ${clock(p.opened)}, by ${botName(p.bot)}`)) :
      el("p", {class: "dim"}, order ? `${botName(order.bot)} enters at the next minute.` : "None. Only one trade can be open at a time."));
    const on = d.bots.filter(b => b.on);
    $("lv-bots").replaceChildren(...(on.length ? on.map(b => el("li", {class: b.busy ? "busy" : "", vars: {"--f": `var(--${b.family})`}}, el("i"), b.name, el("span", {class: tone(b.net)}, b.busy ? "In a trade" : b.trades ? money(b.net / 100) : "Watching"))) :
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
    if (d) data.desk = d;
    if (data.desk.status !== "trading" || data.desk.stopped) playing = false;
    if (screen === "live") live();
  }
  function play() {
    clearInterval(moving);
    if (playing) moving = setInterval(() => (playing ? tick(speed) : clearInterval(moving)), 600);
    live();
  }
  const deskCall = (path, body) => attempt(async () => {
    data.desk = await call("desk/" + path, body);
  });
  $("lv-play").onclick = async () => {
    if (data.desk.status !== "trading") {
      await deskCall("reset");
      return live(true);
    }
    if (data.desk.stopped) await deskCall("resume");
    playing = !playing;
    play();
  };
  $("speed").onclick = event => {
    if (!event.target.dataset.speed) return;
    speed = +event.target.dataset.speed;
    pressed($("speed"), "speed", speed);
  };
  $("lv-stop").onclick = async () => {
    playing = false;
    clearInterval(moving);
    await deskCall(data.desk.stopped ? "resume" : "stop");
    live();
  };

  let only = "", spot = null, shown = [];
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
    $("tr-line").textContent = list.length ? `from ${count(list.length)} trades, ${pct(wins / list.length)} won` : "No trades yet. Press Play on the Live screen";
    spot = null;
    paint($("bars"), Charts.results(shown.map(t => t.net)), fresh ? 900 : 0);
    $("bars-tip").textContent = list.length ? "Point at a bar to see the trade." : "";
    const price = v => (v / 4).toLocaleString("en-US", {minimumFractionDigits: 2});
    const name = key => el("span", {}, el("i", {class: "dot", vars: {"--f": botColor(key)}}), botName(key));
    table($("tr-table"), list.length ? ["Opened", "Bot", "Side", ["Size", "n"], ["In", "n"], ["Out", "n"], "Closed by", ["Result", "n"]] : [], list.map(t => row([`Day ${t.day}, ${clock(t.opened)}`, name(t.bot), t.side > 0 ? "Long" : "Short", [t.size, "n"], [price(t.entry), "n"], [price(t.exit), "n"], t.reason, [money(t.net / 100), "n " + tone(t.net)]])));
    table($("tr-blocked"), d.blocked.length ? ["When", "Bot", "Why"] : [], d.blocked.map(b => row([`Day ${b.day}, ${clock(b.minute)}`, name(b.bot), b.reason])));
    if (!d.blocked.length) $("tr-blocked").replaceChildren(el("caption", {class: "dim"}, "None so far."));
  }
  $("tr-filter").onclick = event => {
    if (event.target.dataset.bot == null) return;
    only = event.target.dataset.bot;
    trades(true);
  };
  $("bars").onpointermove = event => {
    if (!shown.length) return;
    const box = $("bars").getBoundingClientRect(), i = Math.floor((event.clientX - box.left) / Math.min(48, box.width / shown.length)), t = shown[i];
    if (!t || i === spot) return;
    spot = i;
    paint($("bars"), Charts.results(shown.map(q => q.net), i));
    $("bars-tip").textContent = `Day ${t.day}, ${clock(t.opened)} to ${clock(t.closed)}. ${botName(t.bot)}, ${t.side > 0 ? "long" : "short"} ${t.size} micros. ${t.reason}. ${money(t.net / 100)}`;
  };

  function bots(fresh) {
    const d = data.desk;
    if (!d) return;
    const on = d.bots.filter(b => b.on).length, tested = data.lab?.state === "finished";
    $("bt-on").textContent = on;
    $("bt-line").textContent = `of ${d.bots.length} bots are on`;
    $("bt-sub").textContent = tested ? "Turning one on here only affects the practice account." : "None has passed its tests yet, so this is only a rehearsal.";
    $("bt-list").replaceChildren(...d.bots.map(b => {
      const canvas = el("canvas", {"data-h": 84, role: "img", "aria-label": `${b.name}: ${money(b.net / 100)} from ${b.trades} trades`});
      const flip = el("button", {type: "button", class: "switch", role: "switch", "aria-checked": String(b.on), "aria-label": b.name, id: "bot-" + b.key, on: {click: async () => {
        await deskCall("bot", {bot: b.key, on: !b.on});
        bots();
        $("bot-" + b.key).focus();
      }}});
      const best = data.lab?.ideas?.filter(i => i.name === b.name && i.checks).map(i => i.checks.filter(Boolean).length) ?? [];
      const box = el("article", {class: "panel bot" + (b.on ? "" : " off"), vars: {"--f": `var(--${b.family})`}}, el("header", {}, el("h2", {}, b.name), flip), el("p", {}, b.rule), canvas,
        el("dl", {}, ...[["Practice", b.trades ? money(b.net / 100) : "None yet"], ["Won", b.trades ? `${b.wins} of ${b.trades}` : "0"], ["Tests", best.length ? `${Math.max(...best)} of ${data.lab.checks.length}` : "Not run"]].map(([a, v]) => el("div", {}, el("dt", {}, a), el("dd", {}, v)))));
      queueMicrotask(() => paint(canvas, b.curve.length > 1 ? Charts.curve(b.curve.map(v => v / 100), {plain: true}) : (g, w, h) => {
        g.fillStyle = "#ffffff1c";
        g.fillRect(0, h / 2, w, 1);
      }, fresh ? 900 : 0));
      return box;
    }));
  }
  $("bt-reset").onclick = async () => {
    if (!confirm("Start a new practice account? The current one ends here. Its trades stay saved but leave this screen.")) return;
    playing = false;
    await deskCall("reset");
    bots(true);
  };

  // Screens, color and start

  const screens = {
    overview: () => overview(true), tests: () => tests(true), report, live: () => live(true), trades: () => trades(true), bots: () => bots(true),
    review: () => (card ? drawCard(0) : nextCard()),
    prop: () => {
      if (!data.firms) return;
      firm ??= data.firms.firms.find(f => f.paths.includes(data.firms.first));
      firms();
      choose(firm);
    },
  };
  function show() {
    const wanted = location.hash.slice(1);
    screen = screens[wanted] ? wanted : "overview";
    all("main > section").forEach(s => (s.hidden = s.id !== screen));
    all(".tabs a").forEach(a => (a.hash === "#" + screen ? (a.setAttribute("aria-current", "page"), a.scrollIntoView({block: "nearest", inline: "center"})) : a.removeAttribute("aria-current")));
    warn();
    scrollTo(0, 0);
    screens[screen]();
  }

  const COLORS = {Amber: "#f5b84b", Ice: "#7cc0ff", Violet: "#ab9cff", Coral: "#ff9478", Mint: "#74dfc0", Pink: "#f590c4"};
  function tint(color) {
    const [r, g, b] = [1, 3, 5].map(i => parseInt(color.slice(i, i + 2), 16));
    document.documentElement.style.setProperty("--accent", color);
    document.documentElement.style.setProperty("--on", r * .3 + g * .59 + b * .11 > 120 ? "#14110a" : "#ffffff");
    all("#tint button").forEach(q => q.setAttribute("aria-pressed", String(q.dataset.color === color)));
    try {
      localStorage.setItem("accent", color);
    } catch { /* private window: the color just resets next time */ }
    Charts.repaint();
  }
  $("tint").append(...Object.entries(COLORS).map(([name, c]) => el("button", {type: "button", "data-color": c, "aria-label": name, title: name, vars: {"--c": c}, on: {click: () => tint(c)}})),
    el("input", {type: "color", value: "#f5b84b", "aria-label": "Any color", title: "Any color", on: {input: event => tint(event.target.value)}}));
  let saved = null;
  try {
    saved = localStorage.getItem("accent");
  } catch { /* same as above */ }
  tint(/^#[0-9a-f]{6}$/i.test(saved ?? "") ? saved : COLORS.Amber);

  let wide = innerWidth, resize = 0;
  addEventListener("resize", () => {
    if (innerWidth === wide) return;
    wide = innerWidth;
    clearTimeout(resize);
    resize = setTimeout(Charts.repaint, 80);
  });
  document.fonts.ready.then(Charts.repaint);
  addEventListener("hashchange", show);

  const load = (key, path) => call(path).then(value => (data[key] = value)).catch(error => warn(error.message));
  Promise.all([load("search", "evidence/search"), load("lab", "lab/status"), load("firms", "firms"), load("desk", "desk/state")]).then(() => {
    $("rv-setup").append(el("option", {value: ""}, "Any setup"), ...(data.desk?.bots ?? []).map(b => el("option", {value: b.key}, b.name)));
    show();
    watch();
  });
})();
