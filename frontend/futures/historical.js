(() => {
  "use strict";

  const root = document.getElementById("playback");
  if (!root) return;
  const state = {lab: null, call: null, items: [], key: "", result: null, tradeIndex: 0, cursor: 0, timer: 0, speed: 1, request: 0};
  const $ = (id) => root.querySelector(`#${id}`);
  const el = (tag, attrs = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (key === "on") for (const [event, fn] of Object.entries(value)) node.addEventListener(event, fn);
      else if (key === "class") node.className = value;
      else node.setAttribute(key, value);
    }
    node.append(...children.filter((child) => child != null));
    return node;
  };
  const number = (value) => Number.isFinite(+value) ? +value : 0;
  const price = (ticks) => {
    const value = number(ticks) * (number(state.result?.tick_size) || 0.25);
    return value.toLocaleString("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2});
  };
  const dateText = (value) => {
    if (value == null) return "—";
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? String(value) : new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).format(date) + " ET";
  };
  const tradeCount = (idea) => number(idea.trades ?? idea.trade_count);

  function build() {
    root.replaceChildren(
      el("div", {class: "hist-head"},
        el("div", {}, el("span", {class: "hist-eyebrow"}, "SAVED TESTS · PRICE HISTORY"), el("h1", {}, "Historical replay"),
          el("p", {}, "Replay finished ideas on historical NQ bars. Fills use simulated MNQ sizing.")),
        el("span", {class: "hist-badge"}, "NQ historical · MNQ simulated")),
      el("div", {class: "hist-toolbar"},
        el("label", {}, "Finished idea", el("select", {id: "hist-idea", "aria-label": "Choose a finished idea"})),
        el("div", {class: "hist-trade-nav", role: "group", "aria-label": "Trade navigation"},
          el("button", {id: "hist-prev", type: "button", "aria-label": "Previous trade"}, "←"),
          el("span", {id: "hist-trade-label", "aria-live": "polite"}, "Choose an idea"),
          el("button", {id: "hist-next", type: "button", "aria-label": "Next trade"}, "→")),
        el("label", {}, "Speed", el("select", {id: "hist-speed", "aria-label": "Playback speed"},
          el("option", {value: "0.5"}, "½×"), el("option", {value: "1", selected: "selected"}, "1×"),
          el("option", {value: "2"}, "2×"), el("option", {value: "4"}, "4×")))),
      el("div", {class: "hist-chart-wrap"}, el("canvas", {id: "hist-chart", "data-h": "410", role: "img", "aria-label": "Historical OHLC bars revealed through the selected replay point"}),
        el("div", {id: "hist-empty", class: "hist-empty"}, "Choose a finished idea with saved trades to begin.")),
      el("div", {class: "hist-controls"},
        el("button", {id: "hist-play", type: "button", class: "hist-play"}, "Play"),
        el("label", {class: "hist-scrub-label"}, "Bar", el("input", {id: "hist-scrub", type: "range", min: "0", max: "0", value: "0", disabled: ""})),
        el("span", {id: "hist-progress", class: "hist-progress"}, "No bars")),
      el("dl", {id: "hist-facts", class: "hist-facts"}),
      el("p", {id: "hist-rule"}),
      el("p", {class: "hist-footnote"}, "The chart reveals one bar at a time. Dates and prices are historical; orders, fills, and results are simulated."));

    $("hist-idea").addEventListener("change", () => choose($("hist-idea").value));
    $("hist-prev").addEventListener("click", () => loadTrade(state.tradeIndex - 1));
    $("hist-next").addEventListener("click", () => loadTrade(state.tradeIndex + 1));
    $("hist-play").addEventListener("click", () => state.timer ? pause() : play());
    $("hist-speed").addEventListener("change", (event) => { state.speed = number(event.target.value) || 1; if (state.timer) play(); });
    $("hist-scrub").addEventListener("input", (event) => { pause(); state.cursor = number(event.target.value); render(); });
  }

  function choose(key, index = 0) {
    state.key = key;
    $("hist-idea").value = key;
    loadTrade(index);
  }
  async function loadTrade(index) {
    pause();
    const idea = state.items.find(item => item.key === state.key);
    if (!idea) return;
    const request = ++state.request;
    state.result = null;
    state.tradeIndex = index;
    $("hist-prev").disabled = index <= 0;
    $("hist-next").disabled = index + 1 >= idea.trades;
    $("hist-play").disabled = $("hist-scrub").disabled = true;
    $("hist-chart").hidden = true;
    $("hist-empty").hidden = false;
    $("hist-empty").textContent = "Loading historical bars…";
    $("hist-trade-label").textContent = `Trade ${index + 1} of ${idea.trades}`;
    $("hist-facts").replaceChildren();
    $("hist-rule").textContent = idea.rule;
    $("hist-progress").textContent = "";
    try {
      const result = await state.call("lab/replay", {key: state.key, index});
      if (request !== state.request) return;
      if (result.routing !== false || result.key !== state.key || result.trade_index !== index)
        throw new Error("The saved trade could not be matched.");
      if (result.evidence_source !== "reconstructed_and_verified")
        throw new Error("The saved trade did not reconcile. Its execution details are unavailable.");
      const t = result.trade;
      t.opened = result.bars.findIndex(bar => bar.at === t.entry.at);
      t.closed = result.bars.findIndex(bar => bar.at === t.exit.at);
      if (t.opened < 1 || t.closed < t.opened) throw new Error("Missing fill timestamps.");
      state.result = result;
      state.cursor = t.opened - 1;
      $("hist-rule").textContent = idea.rule + (result.prediction_available ? "" : " The original model probability was not saved.");
      $("hist-play").disabled = $("hist-scrub").disabled = false;
      $("hist-chart").hidden = false;
      $("hist-empty").hidden = true;
      render();
    } catch (error) {
      if (request !== state.request) return;
      $("hist-empty").hidden = false;
      $("hist-empty").textContent = error.message || "Could not load this replay.";
    }
  }
  function pause() {
    clearInterval(state.timer);
    state.timer = 0;
    const button = $("hist-play");
    if (button) button.textContent = "Play";
  }
  function play() {
    const bars = state.result?.bars ?? [];
    if (!bars.length) return;
    if (state.cursor >= bars.length - 1) state.cursor = Math.max(0, state.result.trade.opened - 1);
    pause();
    $("hist-play").textContent = "Pause";
    state.timer = setInterval(() => {
      if (state.cursor >= bars.length - 1) return pause();
      state.cursor += 1;
      render();
    }, 500 / state.speed);
    render();
  }
  function render() {
    const {bars, trade: t, indicators} = state.result;
    const i = state.cursor, signaled = i >= t.opened - 1, entered = i >= t.opened, closed = i >= t.closed;
    $("hist-scrub").max = String(bars.length - 1);
    $("hist-scrub").value = String(i);
    $("hist-progress").textContent = dateText(bars[i].at);
    const facts = [
      ["Session", t.date], ["Signal", signaled ? (t.side > 0 ? "Long" : "Short") : "Pending"],
      ["Entry", entered ? price(t.entry.price_ticks) : "Pending"],
      ["Exit", closed ? price(t.exit.price_ticks) + " · " + t.reason : "Pending"],
      ["Size", entered ? t.quantity + " MNQ" : "Pending"],
      ["Net simulated", closed ? money(t.net_cents / 100) : "Pending"],
      ["Worst mark", closed ? money(t.marked_low_cents / 100) : "Pending"],
      ["With exit costs", closed ? money(t.liquidation_low_cents / 100) : "Pending"],
    ];
    $("hist-facts").replaceChildren(...facts.map(([label, value]) => el("div", {}, el("dt", {}, label), el("dd", {}, value))));
    const from = Math.max(0, i - 79);
    const marks = signaled ? indicators.filter(m => m.end >= from && m.start <= i)
      .map(m => [m.kind, m.label, m.start, Math.min(i, m.end), m.low_ticks, m.high_ticks]) : [];
    const lines = entered && i <= t.closed ? [
      {label: "Entry", price: t.entry.price_ticks, color: "--accent", start: t.opened},
      {label: "Stop", price: t.stop_price_ticks, color: "--bad", start: t.opened},
      {label: "Target", price: t.target_price_ticks, color: "--good", start: t.opened},
    ] : [];
    const trades = closed && t.closed >= from ? [{opened: t.opened, closed: t.closed, side: t.side,
      entry: t.entry.price_ticks, exit: t.exit.price_ticks, net: t.net_cents, label: t.side > 0 ? "Long" : "Short"}] : [];
    Charts.paint($("hist-chart"), Charts.candles({
      bars: bars.slice(0, i + 1).map(b => [b.open_ticks, b.high_ticks, b.low_ticks, b.close_ticks]),
      from, to: i + 7, side: t.side, marks, lines, trades,
    }));
  }
  function money(value) {
    return `${value < 0 ? "−" : value > 0 ? "+" : ""}$${Math.abs(value).toLocaleString("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2})}`;
  }
  function show(lab, call, key, index = 0) {
    hide();
    state.speed = 1;
    state.lab = lab || {};
    state.call = call;
    state.items = (state.lab.state === "finished" ? state.lab.ideas : []).filter((idea) => tradeCount(idea) > 0);
    state.key = "";
    state.result = null;
    state.tradeIndex = 0;
    state.cursor = 0;
    if (!$("hist-chart")) build();
    $("hist-speed").value = "1";
    const select = $("hist-idea");
    select.replaceChildren(...state.items.map(idea => el("option", {value: idea.key}, `${idea.name} · ${idea.reward}× · ${idea.trades} trades`)));
    if (!state.items.length) {
      for (const node of root.querySelectorAll("button, input, select")) node.disabled = true;
      $("hist-empty").textContent = "No finished ideas with saved trades yet.";
      return;
    }
    select.disabled = $("hist-speed").disabled = false;
    const wanted = state.items.some((idea) => idea.key === key) ? key : state.items[0].key;
    choose(wanted, wanted === key ? index : 0);
  }
  function hide() { pause(); state.request++; }

  window.Historical = {show, hide};
})();
