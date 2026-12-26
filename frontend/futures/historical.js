(() => {
  "use strict";

  const root = document.getElementById("playback");
  if (!root) return;
  const state = {lab: null, call: null, items: [], key: "", result: null, tradeIndex: 0, cursor: 0, part: 0, view: {}, timer: 0, speed: 1, request: 0};
  const PACE = 500, SPAN = 60;  // milliseconds a bar takes at 1x, and bars in sight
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
      timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit",
    }).format(date) + " ET";
  };
  const tradeCount = (idea) => number(idea.trades ?? idea.trade_count);

  function build() {
    root.replaceChildren(
      el("div", {class: "hist-head"},
        el("div", {}, el("h1", {}, "Replay"),
          el("p", {}, "Replay finished ideas on historical NQ bars. Fills use simulated MNQ sizing.")),
        el("span", {class: "hist-badge"}, "NQ historical · MNQ simulated")),
      el("div", {class: "hist-toolbar"},
        el("label", {}, "Finished idea", el("select", {id: "hist-idea", "aria-label": "Choose a finished idea"})),
        el("div", {class: "hist-trade-nav", role: "group", "aria-label": "Trade navigation"},
          el("button", {id: "hist-prev", type: "button", "aria-label": "Previous trade"}, "←"),
          el("span", {id: "hist-trade-label", "aria-live": "polite"}, "Choose an idea"),
          el("button", {id: "hist-next", type: "button", "aria-label": "Next trade"}, "→")),
        el("label", {}, "Speed", el("select", {id: "hist-speed", "aria-label": "Playback speed"},
          el("option", {value: "0.5"}, "0.5x"), el("option", {value: "1", selected: "selected"}, "1x"),
          el("option", {value: "2"}, "2x"), el("option", {value: "4"}, "4x")))),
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
    $("hist-speed").addEventListener("change", (event) => { state.speed = number(event.target.value) || 1; });
    $("hist-scrub").addEventListener("input", (event) => { pause(); state.cursor = number(event.target.value); state.part = 0; render(); });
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
      state.part = 0;
      state.view = {};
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
    if (state.timer) cancelAnimationFrame(state.timer);
    state.timer = 0;
    const button = $("hist-play");
    if (button) button.textContent = "Play";
  }
  function play() {
    const bars = state.result?.bars ?? [];
    if (!bars.length) return;
    if (state.cursor >= bars.length - 1) {
      state.cursor = Math.max(0, state.result.trade.opened - 1);
      state.part = 0;
      state.view = {};
    }
    pause();
    $("hist-play").textContent = "Pause";
    let before = performance.now();
    const step = now => {
      const gone = Math.min(100, Math.max(0, now - before)), at = state.cursor, forming = state.part > 0;
      before = now;
      state.part += gone / PACE * state.speed;
      if (state.part >= 1) {
        state.cursor += 1;
        state.part = Charts.still ? 0 : state.part - 1;
      }
      if (state.cursor >= bars.length - 1) {
        state.part = 0;
        pause();
        return render();
      }
      state.timer = requestAnimationFrame(step);
      if (state.cursor !== at || state.part > 0 !== forming) render(gone);
      else if (!Charts.still) draw(gone);
    };
    state.timer = requestAnimationFrame(step);
  }
  // cursor is the last finished bar, and part is how much of the next one has formed. Fills happen at a bar's open,
  // while the signal and the result wait until their bar has finished.
  const stage = () => {
    const {trade: t} = state.result, i = state.cursor, now = i + (state.part > 0 && !Charts.still ? 1 : 0);
    return {t, i, now, signaled: i >= t.opened - 1, entered: now >= t.opened, closed: i >= t.closed};
  };
  function render(gone) {
    const {bars} = state.result, {t, now, signaled, entered, closed} = stage();
    $("hist-scrub").max = String(bars.length - 1);
    $("hist-scrub").value = String(now);
    $("hist-progress").textContent = dateText(bars[now].at);
    const facts = [
      ["Session", t.date], ["Signal", signaled ? (t.side > 0 ? "Long" : "Short") : "Pending"],
      ["Entry", entered ? price(t.entry.price_ticks) : "Pending"],
      ["Exit", closed ? price(t.exit.price_ticks) + " · " + t.reason : "Pending"],
      ["Size", entered ? t.quantity + " MNQ" : "Pending"],
      ["Net simulated", closed ? money(t.net_cents / 100) : "Pending"],
      ["Worst mark", closed ? money(t.marked_low_cents / 100) : "Pending", "The lowest this trade was worth while it was open."],
      ["With exit costs", closed ? money(t.liquidation_low_cents / 100) : "Pending", "The worst mark after also paying to get out at that moment."],
    ];
    $("hist-facts").replaceChildren(...facts.map(([label, value, tip]) => el("div", {}, el("dt", {}, tip ? el("dfn", {tabindex: "0", "data-tip": tip}, label) : label), el("dd", {}, value))));
    draw(gone);
  }
  // gone is the time since the last frame. The price scale glides after the candles instead of jumping.
  function draw(gone = Infinity) {
    const {bars, indicators} = state.result, {t, i, now, signaled, entered, closed} = stage(), part = now > i ? state.part : 0;
    const from = Math.max(0, i + part - SPAN + 1);
    const marks = signaled ? indicators.filter(m => m.end >= from && m.start <= now)
      .map(m => [m.kind, m.label, m.start, Math.min(now, m.end), m.low_ticks, m.high_ticks]) : [];
    const lines = entered && now <= t.closed ? [
      {label: "Entry", price: t.entry.price_ticks, color: "--accent", start: t.opened},
      {label: "Stop", price: t.stop_price_ticks, color: "--bad", start: t.opened},
      {label: "Target", price: t.target_price_ticks, color: "--good", start: t.opened},
    ] : [];
    const trades = closed && t.closed >= from ? [{opened: t.opened, closed: t.closed, side: t.side,
      entry: t.entry.price_ticks, exit: t.exit.price_ticks, net: t.net_cents, label: t.side > 0 ? "Long" : "Short"}] : [];
    const shown = bars.slice(0, now + 1).map(b => [b.open_ticks, b.high_ticks, b.low_ticks, b.close_ticks]);
    if (part) shown[now] = Charts.forming(shown[now], part);
    Charts.paint($("hist-chart"), Charts.candles({
      bars: shown, from, to: from + SPAN + 8, side: t.side, marks, lines, trades,
      last: true, view: state.view, glide: 1 - Math.exp(-gone / 160),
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
    select.replaceChildren(...state.items.map(idea => el("option", {value: idea.key}, `${idea.name}, ${idea.reward}x, ${idea.trades} trades`)));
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
