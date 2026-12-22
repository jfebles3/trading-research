(() => {
  "use strict";

  const marketButtons = [
    ...document.querySelectorAll("[data-research-market]"),
  ];
  const runButton = document.getElementById("run-research");
  const pauseButton = document.getElementById("toggle-monitoring");
  const daily = document.getElementById("auto-research");
  const archive = document.getElementById("research-archive");
  const canvas = document.getElementById("research-chart");
  const wrap = canvas.parentElement;
  const state = { market: "MNQ", report: null, paused: false, history: [] };
  const money = (cents) => {
    if (!Number.isFinite(cents)) return "—";
    const amount = (cents / 100).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
    return `${cents < 0 ? "−" : ""}$${amount.replace(/^-/, "")}`;
  };
  const integer = (value) => Number.isInteger(value);
  const finiteOrNull = (value) => value === null || Number.isFinite(value);
  const fmt = (value, digits = 2) =>
    Number.isFinite(value) ? value.toFixed(digits) : "—";
  const cell = (row, value, className = "") => {
    const td = document.createElement("td");
    td.textContent = String(value ?? "—");
    if (className) td.className = className;
    row.append(td);
  };

  function message(text) {
    const target = document.getElementById("automation-message");
    target.textContent = text;
    target.hidden = !text;
  }

  async function post(path, body = {}) {
    const response = await fetch(path, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(body),
      credentials: "same-origin",
    });
    const result = await response.json();
    if (!response.ok)
      throw new Error(result?.error || `Request failed (${response.status}).`);
    return result;
  }

  function validMarket(item) {
    return (
      item &&
      ["MNQ", "MGC"].includes(item.root) &&
      typeof item.winner === "string" &&
      integer(item.trials) &&
      item.trials >= 0 &&
      Array.isArray(item.folds) &&
      item.folds.every(
        (fold) =>
          fold &&
          [
            fold.train_start,
            fold.train_end,
            fold.test_start,
            fold.test_end,
          ].every(integer) &&
          fold.train_start >= 0 &&
          fold.train_end >= fold.train_start &&
          fold.test_start >= 0 &&
          fold.test_end >= fold.test_start &&
          typeof fold.chosen === "string" &&
          finiteOrNull(fold.is_sharpe) &&
          finiteOrNull(fold.oos_sharpe),
      ) &&
      finiteOrNull(item.efficiency) &&
      (item.dsr === null ||
        (Number.isFinite(item.dsr) && item.dsr >= 0 && item.dsr <= 1)) &&
      Array.isArray(item.oos) &&
      item.oos.every(integer) &&
      item.shuffle &&
      integer(item.shuffle.p95_drawdown_cents) &&
      item.bootstrap &&
      integer(item.bootstrap.p95_drawdown_cents) &&
      Array.isArray(item.sensitivity) &&
      item.sensitivity.every(
        (x) => x && typeof x.name === "string" && integer(x.net_cents),
      ) &&
      integer(item.stress_cents) &&
      (item.final_cents === null || integer(item.final_cents)) &&
      typeof item.verdict === "string" &&
      Array.isArray(item.reasons) &&
      item.reasons.every((x) => typeof x === "string") &&
      Array.isArray(item.forward) &&
      item.forward.every(
        (x) =>
          x &&
          typeof x.date === "string" &&
          integer(x.net_cents) &&
          (x.r_multiple === null || Number.isFinite(x.r_multiple)) &&
          typeof x.reason === "string",
      ) &&
      typeof item.status === "string"
    );
  }

  function safeReport(report) {
    return Boolean(
      report &&
      report.synthetic === true &&
      report.routing === false &&
      typeof report.id === "string" &&
      Array.isArray(report.markets) &&
      report.markets.length === 2 &&
      report.markets.every(validMarket) &&
      new Set(report.markets.map((market) => market.root)).size === 2 &&
      ["MNQ", "MGC"].every((root) =>
        report.markets.some((market) => market.root === root),
      ) &&
      report.portfolio &&
      integer(report.portfolio.net_cents) &&
      integer(report.portfolio.drawdown_cents) &&
      typeof report.portfolio.paused === "boolean",
    );
  }

  function setMarket(root) {
    state.market = root;
    marketButtons.forEach((button) => {
      const selected = button.dataset.researchMarket === root;
      button.setAttribute("aria-pressed", String(selected));
    });
    if (state.report) render(state.report);
  }

  function setTable(id, rows, makeRow, emptyText, columns) {
    const body = document.getElementById(id);
    body.replaceChildren();
    if (!rows.length) {
      const tr = document.createElement("tr");
      tr.className = "empty-row";
      const td = document.createElement("td");
      td.colSpan = columns;
      td.textContent = emptyText;
      tr.append(td);
      body.append(tr);
      return;
    }
    rows.forEach((item, index) => body.append(makeRow(item, index)));
  }

  function render(report) {
    state.report = report;
    const market = report.markets.find((item) => item.root === state.market);
    const results = document.getElementById("research-results");
    const empty = document.getElementById("research-empty");
    document.getElementById("research-report-id").textContent =
      `Report ${report.id} · saved synthetic run`;
    if (!market) {
      results.hidden = true;
      empty.hidden = false;
      empty.querySelector("strong").textContent =
        `No ${state.market} result in this report`;
      empty.querySelector("span").textContent =
        "Choose another saved report or run a synthetic research cycle.";
      drawChart([]);
      return;
    }
    empty.hidden = true;
    results.hidden = false;
    document.getElementById("research-winner").textContent = market.winner;
    document.getElementById("research-trials").textContent =
      `${market.trials} synthetic trials`;
    const validSharpe = market.folds
      .map((fold) => fold.oos_sharpe)
      .filter(Number.isFinite);
    document.getElementById("research-sharpe").textContent = validSharpe.length
      ? fmt(
          validSharpe.reduce((sum, value) => sum + value, 0) /
            validSharpe.length,
        )
      : "—";
    document.getElementById("research-dsr").textContent =
      market.dsr === null
        ? "Not available"
        : `${(market.dsr * 100).toFixed(1)}%`;
    document.getElementById("research-efficiency").textContent =
      market.efficiency === null
        ? "Not available"
        : `${(market.efficiency * 100).toFixed(1)}%`;
    document.getElementById("research-verdict").textContent = market.verdict;
    document.getElementById("research-status").textContent = market.status;
    document.getElementById("research-explanation").textContent =
      market.final_cents === null
        ? `${market.winner} led development. It did not qualify for the separate final test.`
        : `${market.winner} led development. Its separate synthetic final returned ${money(market.final_cents)} after costs.`;
    const reasons = document.getElementById("research-reasons");
    reasons.replaceChildren();
    if (!market.reasons.length) {
      const p = document.createElement("p");
      p.textContent = "No additional validation notes were saved.";
      reasons.append(p);
    } else {
      market.reasons.forEach((reason) => {
        const p = document.createElement("p");
        p.textContent = reason;
        reasons.append(p);
      });
    }
    setTable(
      "research-folds",
      market.folds,
      (fold, i) => {
        const row = document.createElement("tr");
        cell(row, `Fold ${i + 1}`);
        cell(row, `${fold.train_start + 1}–${fold.train_end + 1}`);
        cell(row, `${fold.test_start + 1}–${fold.test_end + 1}`);
        cell(row, fold.chosen);
        cell(row, fmt(fold.is_sharpe));
        cell(row, fmt(fold.oos_sharpe));
        return row;
      },
      "No chronological folds saved.",
      6,
    );
    setTable(
      "research-sensitivity",
      market.sensitivity,
      (entry) => {
        const row = document.createElement("tr");
        cell(row, entry.name);
        cell(
          row,
          money(entry.net_cents),
          entry.net_cents < 0 ? "balance-negative" : "balance-positive",
        );
        return row;
      },
      "No parameter sensitivity results saved.",
      2,
    );
    const ranking = Object.entries(market.trial_scores ?? {}).sort(
      (a, b) => (b[1] ?? -Infinity) - (a[1] ?? -Infinity),
    );
    setTable(
      "research-rankings",
      ranking,
      ([name, score]) => {
        const row = document.createElement("tr");
        cell(row, name);
        cell(row, fmt(score, 3));
        cell(row, money(market.series[name].reduce((a, b) => a + b, 0)));
        return row;
      },
      "No development trials.",
      3,
    );
    document.getElementById("research-stress").textContent = money(
      market.stress_cents,
    );
    document.getElementById("research-shuffle").textContent = money(
      -market.shuffle.p95_drawdown_cents,
    );
    document.getElementById("research-bootstrap").textContent = money(
      -market.bootstrap.p95_drawdown_cents,
    );
    document.getElementById("research-total").textContent =
      `Net ${money(market.net_cents)} · Drawdown ${money(market.drawdown_cents)} · Long baseline ${money(market.baseline_cents)}`;
    document.getElementById("risk-policy").textContent = report.rules
      ? `Synthetic limits · ${money(report.rules.trade_cap_cents)} per trade · ${money(report.rules.daily_cap_cents)} per day · ${money(report.rules.weekly_cap_cents)} per week. Gaps can exceed planned risk.`
      : "Synthetic ledger only.";
    setTable(
      "forward-fills",
      market.forward.flatMap((r) => r.fills ?? []),
      (f) => {
        const row = document.createElement("tr");
        for (const value of [
          f.at.slice(0, 16).replace("T", " "),
          f.symbol,
          f.quantity,
          f.price_ticks,
          money(f.fee_cents),
          money(f.balance_cents),
        ])
          cell(row, value);
        return row;
      },
      "No forward fills.",
      6,
    );
    setTable(
      "research-forward",
      market.forward,
      (entry) => {
        const row = document.createElement("tr");
        cell(row, entry.date);
        cell(
          row,
          money(entry.net_cents),
          entry.net_cents < 0 ? "balance-negative" : "balance-positive",
        );
        cell(
          row,
          entry.r_multiple === null ? "—" : `${fmt(entry.r_multiple, 1)}R`,
        );
        cell(row, entry.reason);
        return row;
      },
      "No eligible forward sessions for this market.",
      4,
    );
    document.getElementById("portfolio-net").textContent = money(
      report.portfolio.net_cents,
    );
    document.getElementById("portfolio-drawdown").textContent = money(
      -Math.abs(report.portfolio.drawdown_cents),
    );
    document.getElementById("portfolio-paused").textContent = report.portfolio
      .paused
      ? "Paused"
      : report.portfolio.ledger?.length
        ? "Finished"
        : "No trades";
    document.getElementById("monitoring-state").textContent = report.portfolio
      .paused
      ? "PAUSED"
      : "LOCAL SIMULATION";
    drawChart(market.oos);
  }

  function drawChart(daily) {
    if (!canvas || !wrap) return;
    const empty = document.getElementById("research-chart-empty");
    if (!daily.length) {
      empty.hidden = false;
      wrap.classList.remove("ready");
      return;
    }
    empty.hidden = true;
    wrap.classList.add("ready");
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const scale = window.devicePixelRatio || 1;
    canvas.width = Math.round(rect.width * scale);
    canvas.height = Math.round(rect.height * scale);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    const width = rect.width,
      height = rect.height,
      left = 67,
      right = width - 18,
      top = 14,
      bottom = height - 25;
    const values = [0];
    daily.forEach((value) => values.push(values[values.length - 1] + value));
    const min = Math.min(...values),
      max = Math.max(...values),
      pad = (max - min) * 0.18 || 100;
    const low = min - pad,
      high = max + pad;
    const y = (value) =>
      bottom - ((value - low) / (high - low)) * (bottom - top);
    const x = (index) =>
      values.length === 1
        ? (left + right) / 2
        : left + (index / (values.length - 1)) * (right - left);
    ctx.clearRect(0, 0, width, height);
    ctx.font = "9px 'Plex Mono', monospace";
    ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    for (let i = 0; i <= 4; i += 1) {
      const yy = top + (i / 4) * (bottom - top),
        value = high - (i / 4) * (high - low);
      ctx.strokeStyle = "#252d33";
      ctx.beginPath();
      ctx.moveTo(left, yy);
      ctx.lineTo(right, yy);
      ctx.stroke();
      ctx.fillStyle = "#74808a";
      ctx.fillText(money(value), left - 8, yy);
    }
    const zero = y(0);
    ctx.setLineDash([4, 5]);
    ctx.strokeStyle = "#53615d";
    ctx.beginPath();
    ctx.moveTo(left, zero);
    ctx.lineTo(right, zero);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.beginPath();
    values.forEach((value, index) =>
      index ? ctx.lineTo(x(index), y(value)) : ctx.moveTo(x(index), y(value)),
    );
    ctx.strokeStyle = values.at(-1) >= 0 ? "#83c4a3" : "#d78c7f";
    ctx.lineWidth = 2;
    ctx.lineJoin = "round";
    ctx.stroke();
    document.getElementById("research-oos-count").textContent =
      `${daily.length} daily observations`;
  }

  function syncPause(paused) {
    state.paused = paused;
    runButton.disabled = paused || !!state.busy;
    daily.disabled = paused;
    pauseButton.hidden = false;
    pauseButton.textContent = paused ? "Resume research" : "Pause research";
  }

  function updateArchive(history, selectedId) {
    if (!Array.isArray(history)) return;
    state.history = history.filter(
      (entry) =>
        entry &&
        typeof entry.id === "string" &&
        typeof entry.created === "string",
    );
    archive.replaceChildren();
    state.history.forEach((entry) => {
      const option = document.createElement("option");
      option.value = entry.id;
      option.textContent = `${entry.id} · ${entry.created}`;
      archive.append(option);
    });
    if (selectedId) archive.value = selectedId;
    if (!state.history.length) {
      const option = document.createElement("option");
      option.value = "";
      option.textContent = "No saved reports";
      archive.append(option);
    }
  }

  async function loadStatus() {
    try {
      const result = await post("/api/research/status", {});
      syncPause(result.paused === true);
      updateArchive(result.history, result.report?.id);
      if (result.report === null || result.report === undefined) return;
      if (!safeReport(result.report))
        throw new Error("Saved report failed the synthetic-only safety check.");
      render(result.report);
    } catch (error) {
      daily.disabled = true;
      document.getElementById("research-results").hidden = true;
      document.getElementById("research-empty").hidden = false;
      message(
        error instanceof TypeError
          ? "Local research status is unavailable."
          : error.message || "Could not read saved report.",
      );
    }
  }

  marketButtons.forEach((button) =>
    button.addEventListener("click", () =>
      setMarket(button.dataset.researchMarket),
    ),
  );
  archive.addEventListener("change", async () => {
    if (!archive.value) return;
    archive.disabled = true;
    try {
      const result = await post("/api/research/history", { id: archive.value });
      if (!safeReport(result.report))
        throw new Error("Saved report failed the synthetic-only safety check.");
      message("");
      render(result.report);
    } catch (error) {
      state.report = null;
      document.getElementById("research-results").hidden = true;
      document.getElementById("research-empty").hidden = false;
      message(
        error instanceof TypeError
          ? "Local report archive is unavailable."
          : error.message || "Could not open saved report.",
      );
    } finally {
      archive.disabled = false;
    }
  });
  async function runCycle() {
    if (state.paused || state.busy || archive.disabled) return;
    state.busy = true;
    archive.disabled = true;
    runButton.disabled = true;
    runButton.textContent = "Running synthetic cycle…";
    message("");
    try {
      const result = await post("/api/research/run", {});
      if (!safeReport(result.report))
        throw new Error(
          "Research response failed the synthetic-only safety check.",
        );
      if (typeof result.paused === "boolean") syncPause(result.paused);
      updateArchive(result.history, result.report.id);
      render(result.report);
    } catch (error) {
      daily.checked = false;
      message(
        error instanceof TypeError
          ? "Local synthetic research endpoint is unavailable."
          : error.message || "Research cycle could not be loaded.",
      );
    } finally {
      state.busy = false;
      archive.disabled = false;
      runButton.textContent = "▶ Run synthetic research cycle";
      runButton.disabled = state.paused;
    }
  }
  runButton.addEventListener("click", runCycle);
  function runIfDue() {
    const id = "synthetic-" + new Date().toISOString().slice(0, 10);
    if (daily.checked && !state.history.some((entry) => entry.id === id))
      return runCycle();
  }
  daily.addEventListener("change", runIfDue);
  window.setInterval?.(runIfDue, 60000);
  pauseButton.addEventListener("click", async () => {
    pauseButton.disabled = true;
    try {
      const result = await post(
        state.paused ? "/api/research/resume" : "/api/research/pause",
        {},
      );
      if (typeof result.paused !== "boolean")
        throw new Error("Monitor response did not confirm its state.");
      syncPause(result.paused);
      message("");
    } catch (error) {
      message(error.message || "Monitor state could not be changed.");
    } finally {
      pauseButton.disabled = false;
    }
  });
  window.addEventListener("resize", () => state.report && render(state.report));
  if ("ResizeObserver" in window)
    new ResizeObserver(
      () =>
        state.report &&
        drawChart(
          state.report.markets.find((item) => item.root === state.market)
            ?.oos ?? [],
        ),
    ).observe(wrap);
  loadStatus();
})();
