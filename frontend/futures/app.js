(() => {
  "use strict";

  const markets = [...document.querySelectorAll(".market-card")];
  const runButton = document.getElementById("run-replay");
  const message = document.getElementById("message");
  const canvas = document.getElementById("balance-chart");
  const chartWrap = canvas.parentElement;
  const state = { market: "MNQ", payload: null };
  const money = (cents) =>
    new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: "USD",
    }).format(cents / 100);
  const shortMoney = (cents) => {
    const amount = cents / 100;
    return `${amount < 0 ? "−" : ""}$${Math.abs(amount).toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 0 })}`;
  };
  const timeLabel = (value) =>
    new Intl.DateTimeFormat("en-US", {
      timeZone: "UTC",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).format(new Date(value));

  function showMessage(text) {
    message.textContent = text;
    message.hidden = !text;
  }

  function validMarket(item) {
    return (
      item &&
      item.synthetic === true &&
      item.symbol?.startsWith(item.root) &&
      item.ending_cents === item.starting_cents + item.net_cents &&
      [
        item.control_cents,
        item.stressed_cents,
        item.baseline_cents,
        item.drawdown_cents,
        item.costs?.fee_cents,
        item.costs?.spread_ticks,
        item.costs?.slippage_ticks,
      ].every(Number.isInteger) &&
      typeof item.root === "string" &&
      typeof item.name === "string" &&
      typeof item.symbol === "string" &&
      Number.isInteger(item.tick_cents) &&
      Number.isInteger(item.starting_cents) &&
      Number.isInteger(item.ending_cents) &&
      Number.isInteger(item.net_cents) &&
      Array.isArray(item.fills) &&
      Array.isArray(item.bars) &&
      item.fills.every(
        (fill) =>
          fill &&
          typeof fill.at === "string" &&
          Number.isFinite(Date.parse(fill.at)) &&
          fill.symbol === item.symbol &&
          Number.isInteger(fill.quantity) &&
          Number.isInteger(fill.price_ticks) &&
          Number.isInteger(fill.fee_cents) &&
          Number.isInteger(fill.balance_cents),
      )
    );
  }

  function setMarket(root) {
    state.market = root;
    state.payload = null;
    const button = markets.find((item) => item.dataset.market === root);
    markets.forEach((item) => {
      const selected = item === button;
      item.classList.toggle("selected", selected);
      item.setAttribute("aria-pressed", String(selected));
    });
    const name = root === "MNQ" ? "Nasdaq-100" : "Micro Gold";
    document.getElementById("selected-market-title").textContent =
      `${root} · ${name}`;
    document.getElementById("contract-symbol").textContent = "Awaiting replay";
    document.getElementById("contract-label").textContent =
      "No contract loaded";
    clearSummary();
    clearLedger();
    showMessage("");
    drawChart();
  }

  function clearSummary() {
    document.getElementById("checks").hidden = true;
    document.getElementById("cost-model").textContent =
      "Simulated fees and spread";
    document.getElementById("ending-balance").textContent = "—";
    document.getElementById("starting-balance").textContent = "—";
    document.getElementById("net-result").textContent = "—";
    document.getElementById("fee-total").textContent = "Fees —";
    document.getElementById("fill-count").textContent = "—";
    document.getElementById("balance-tag").textContent = "NO REPLAY";
  }

  function clearLedger() {
    document.getElementById("fills-body").replaceChildren();
    const row = document.createElement("tr");
    row.className = "empty-row";
    const cell = document.createElement("td");
    cell.colSpan = 6;
    cell.textContent =
      "No replay fills to display. Run the synthetic replay to load its ledger.";
    row.append(cell);
    document.getElementById("fills-body").append(row);
    document.getElementById("fill-caption").textContent =
      "0 fills · synthetic source";
    document.getElementById("chart-range").textContent =
      "Waiting for replay data";
    chartWrap.classList.remove("ready");
  }

  function appendCell(row, value, className) {
    const cell = document.createElement("td");
    cell.textContent = value;
    if (className) cell.className = className;
    row.append(cell);
  }

  function render(item) {
    document.getElementById("cost-model").textContent =
      money(item.costs.fee_cents) +
      " + " +
      Math.ceil(item.costs.spread_ticks / 2) +
      " tick spread + " +
      item.costs.slippage_ticks +
      " tick slip";
    document.getElementById("control").textContent = money(item.control_cents);
    document.getElementById("baseline").textContent = money(
      item.baseline_cents,
    );
    document.getElementById("stress").textContent = money(item.stressed_cents);
    document.getElementById("drawdown").textContent = money(
      item.drawdown_cents,
    );
    document.getElementById("checks").hidden = false;
    const title = item.root === "MNQ" ? "Nasdaq-100" : "Micro Gold";
    document.getElementById("selected-market-title").textContent =
      `${item.root} · ${title}`;
    document.getElementById("contract-symbol").textContent = item.symbol;
    document.getElementById("contract-label").textContent = item.symbol;
    document.getElementById("ending-balance").textContent = money(
      item.ending_cents,
    );
    document.getElementById("starting-balance").textContent = money(
      item.starting_cents,
    );
    const net = document.getElementById("net-result");
    net.textContent = `${item.net_cents > 0 ? "+" : item.net_cents < 0 ? "−" : ""}${money(Math.abs(item.net_cents))}`;
    net.className =
      item.net_cents > 0
        ? "balance-positive"
        : item.net_cents < 0
          ? "balance-negative"
          : "";
    document.getElementById("balance-tag").textContent = "SYNTHETIC";
    document.getElementById("fill-count").textContent = String(
      item.fills.length,
    );
    const fees = item.fills.reduce((sum, fill) => sum + fill.fee_cents, 0);
    document.getElementById("fee-total").textContent = `Fees ${money(fees)}`;
    document.getElementById("fill-caption").textContent =
      `${item.fills.length} ${item.fills.length === 1 ? "fill" : "fills"} · synthetic source`;

    const body = document.getElementById("fills-body");
    body.replaceChildren();
    if (item.fills.length === 0) {
      const row = document.createElement("tr");
      row.className = "empty-row";
      const cell = document.createElement("td");
      cell.colSpan = 6;
      cell.textContent = "This replay returned no fills.";
      row.append(cell);
      body.append(row);
    } else {
      for (const fill of item.fills) {
        const row = document.createElement("tr");
        const qtyClass =
          fill.quantity > 0
            ? "qty-positive"
            : fill.quantity < 0
              ? "qty-negative"
              : "";
        appendCell(row, timeLabel(fill.at), "fill-time");
        appendCell(row, fill.symbol, "fill-symbol");
        appendCell(
          row,
          `${fill.quantity > 0 ? "+" : ""}${fill.quantity}`,
          qtyClass,
        );
        appendCell(row, String(fill.price_ticks));
        appendCell(row, money(fill.fee_cents), "fill-fee");
        appendCell(
          row,
          money(fill.balance_cents),
          fill.balance_cents >= item.starting_cents
            ? "balance-positive"
            : "balance-negative",
        );
        body.append(row);
      }
    }
    if (item.fills.length) {
      const first = item.fills[0].at;
      const last = item.fills[item.fills.length - 1].at;
      document.getElementById("chart-range").textContent =
        `${timeLabel(first)} — ${timeLabel(last)} UTC`;
    } else {
      document.getElementById("chart-range").textContent =
        "No fills · starting balance only";
    }
    chartWrap.classList.add("ready");
    state.payload = item;
    drawChart();
  }

  function drawChart() {
    const item = state.payload;
    if (!item) {
      chartWrap.classList.remove("ready");
      return;
    }
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const scale = window.devicePixelRatio || 1;
    canvas.width = Math.round(rect.width * scale);
    canvas.height = Math.round(rect.height * scale);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    const width = rect.width;
    const height = rect.height;
    const left = 71;
    const right = width - 19;
    const top = 13;
    const bottom = height - 27;
    const points = [
      item.starting_cents,
      ...item.fills.map((fill) => fill.balance_cents),
    ];
    const minimum = Math.min(...points);
    const maximum = Math.max(...points);
    const span = maximum - minimum;
    const padding = span
      ? span * 0.22
      : Math.max(Math.abs(maximum) * 0.002, 100);
    const low = minimum - padding;
    const high = maximum + padding;
    const yAt = (value) =>
      bottom - ((value - low) / (high - low)) * (bottom - top);
    const xAt = (index) =>
      points.length === 1
        ? (left + right) / 2
        : left + (index / (points.length - 1)) * (right - left);

    ctx.clearRect(0, 0, width, height);
    ctx.font = "10px 'Plex Mono', monospace";
    ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    for (let i = 0; i <= 4; i += 1) {
      const y = top + (i / 4) * (bottom - top);
      const value = high - (i / 4) * (high - low);
      ctx.strokeStyle = "#252d33";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(left, Math.round(y) + 0.5);
      ctx.lineTo(right, Math.round(y) + 0.5);
      ctx.stroke();
      ctx.fillStyle = "#74808a";
      ctx.fillText(shortMoney(value), left - 10, y);
    }
    const startY = yAt(item.starting_cents);
    ctx.setLineDash([4, 5]);
    ctx.strokeStyle = "#53615d";
    ctx.beginPath();
    ctx.moveTo(left, startY);
    ctx.lineTo(right, startY);
    ctx.stroke();
    ctx.setLineDash([]);
    const lastValue = points[points.length - 1];
    const color = lastValue >= item.starting_cents ? "#83c4a3" : "#d78c7f";
    ctx.beginPath();
    points.forEach((value, index) => {
      const x = xAt(index);
      const y = yAt(value);
      if (index === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    ctx.stroke();
    points.forEach((value, index) => {
      const x = xAt(index);
      const y = yAt(value);
      ctx.beginPath();
      ctx.arc(x, y, index === points.length - 1 ? 3.3 : 2, 0, Math.PI * 2);
      ctx.fillStyle = index === points.length - 1 ? color : "#a9c5b4";
      ctx.fill();
    });
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.fillStyle = "#75818a";
    if (item.fills.length) {
      ctx.fillText("START", left, bottom + 9);
      const lastTime = timeLabel(item.fills[item.fills.length - 1].at);
      ctx.textAlign = "right";
      ctx.fillText(lastTime, right, bottom + 9);
    } else {
      ctx.fillText("START", left, bottom + 9);
    }
  }

  markets.forEach((button) =>
    button.addEventListener("click", () => setMarket(button.dataset.market)),
  );
  runButton.addEventListener("click", async () => {
    runButton.disabled = true;
    runButton.innerHTML = '<span class="run-icon">◌</span> Loading replay';
    showMessage("");
    try {
      const response = await fetch("/api/futures", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: "{}",
        credentials: "same-origin",
      });
      if (!response.ok)
        throw new Error(`Replay request failed (${response.status}).`);
      const result = await response.json();
      if (
        result?.synthetic !== true ||
        result.routing !== false ||
        !Array.isArray(result.markets)
      )
        throw new Error("Expected an offline synthetic replay.");
      const item = result.markets.find(
        (market) => market?.root === state.market,
      );
      if (!item || !validMarket(item))
        throw new Error(`Replay response has no valid ${state.market} ledger.`);
      render(item);
    } catch (error) {
      setMarket(state.market);
      showMessage(
        error instanceof TypeError
          ? "The local futures replay endpoint is unavailable."
          : error.message || "Replay could not be loaded.",
      );
    } finally {
      runButton.disabled = false;
      runButton.innerHTML =
        '<span class="run-icon">▶</span> Run synthetic replay';
    }
  });
  window.addEventListener("resize", drawChart);
  if ("ResizeObserver" in window)
    new ResizeObserver(drawChart).observe(chartWrap);
})();
