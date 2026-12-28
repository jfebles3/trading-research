(() => {
  "use strict";
  const $ = (tag, cls, ...children) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    node.append(...children.filter(child => child != null));
    return node;
  };
  const button = (label, action, cls = "scout-button") => {
    const node = $("button", cls, label);
    node.type = "button";
    node.addEventListener("click", action);
    return node;
  };
  const input = (label, name, opts = {}) => {
    const wrap = $("label", "scout-field");
    const caption = $("span", "", label);
    const control = opts.long ? $("textarea") : $("input");
    control.name = name;
    control.required = opts.required !== false;
    if (opts.long) control.rows = opts.rows || 3;
    else control.type = opts.type || "text";
    if (opts.min != null) control.min = String(opts.min);
    if (opts.step) control.step = opts.step;
    if (opts.maxlength) control.maxLength = opts.maxlength;
    if (opts.placeholder) control.placeholder = opts.placeholder;
    wrap.append(caption, control);
    return wrap;
  };
  const value = (form, name) => form.elements.namedItem(name).value.trim();
  function ruleText(rule) {
    if (/^touch_gap_/.test(rule.field)) return `price returns to a ${rule.timeframe} ${rule.operator === "gt" ? "bullish" : "bearish"} fair value gap`;
    const cross = /^cross_(\w+)_(\w+)$/.exec(rule.field);
    if (cross) {
      const [fast, slow] = cross.slice(1).map(name => name === "close" ? "close" : `${name.slice(3)} ${name.slice(0, 3).toUpperCase()}`);
      return `${rule.timeframe} ${fast} ${rule.operator.replaceAll("_", " ")} the ${slow}`;
    }
    const [, action, period, edge] = /^(close_vs|reject|retest)_([a-z]+\d*)_(high|low)$/.exec(rule.field) || [];
    if (!action || rule.value) return `${rule.field} ${rule.operator.replaceAll("_", " ")} ${rule.value} ${rule.unit} on ${rule.timeframe}`;
    const level = `${{previous: "yesterday's", overnight: "the overnight"}[period] || `the first ${period.slice(7)} minutes'`} ${edge}`;
    const way = rule.operator === "gt" ? "above" : "below";
    return `${rule.timeframe} candle ${{close_vs: `closes ${way}`, reject: `pushes past and closes back ${way}`, retest: `retests and closes ${way}`}[action]} ${level}`;
  }
  function sourceCard(card, onDismiss, onArchive) {
    const article = $("article", "scout-card");
    const head = $("header", "scout-card-head");
    const title = $("div", ""); title.append($("h3", "", card.source_title || "Untitled source"), $("p", "scout-meta", `${card.root} · ${card.status}${card.data_available ? " · data available" : " · data missing"}`));
    const actions = $("div", "scout-card-actions");
    const detailButton = button("Review source", () => {
      const detail = article.querySelector(".scout-detail");
      detail.hidden = !detail.hidden;
      detailButton.setAttribute("aria-expanded", String(!detail.hidden));
    });
    actions.append(detailButton);
    if (card.status === "shortlist") actions.append(button("Dismiss", async event => {
      const dismiss = event.currentTarget; dismiss.disabled = true;
      try { await onDismiss(card.id); } catch (error) { dismiss.disabled = false; article.querySelector(".scout-error").textContent = error.message; }
    }));
    actions.append(button("Archive", async event => {
      const archive = event.currentTarget; archive.disabled = true;
      try { await onArchive(card.id); } catch (error) { archive.disabled = false; article.querySelector(".scout-error").textContent = error.message; }
    }));
    head.append(title, actions);
    const detail = $("div", "scout-detail"); detail.hidden = true;
    const link = safeLink(card.source_url, card.source_url);
    const conditions = (card.entry?.conditions || []).map(ruleText).join("; ");
    const both = card.entry?.side === "both" ? " Shorts mirror it." : "";
    const extra = card.stop?.value ? `${card.stop.value} ${card.stop.unit} past` : "Past";
    const gap = /^touch_gap_/.test(card.entry?.conditions?.[0]?.field);
    const stop = {candle: `${extra} the ${gap ? "gap's first" : "signal"} candle`, range: `${extra} the far side of the ${gap ? "gap" : "range"}`, atr: `${card.stop?.value} times the ${card.stop?.unit?.slice(3)}-candle ATR`}[card.stop?.type] || `${card.stop?.value} ${card.stop?.unit}`;
    const rows = [
      ["Mechanism", card.mechanism], ["Entry", `${both ? "long" : card.entry?.side || ""}: ${conditions}.${both}`],
      ["Stop", stop], ["Exit", card.exit?.type === "session_close" ? "Session close" : card.exit?.type === "risk_multiple" ? `${card.exit.value} times the risk` : `${card.exit?.type}: ${card.exit?.value} ${card.exit?.unit}`],
      ["Data needed", card.data_requirements], ["Cost hurdle", card.cost_hurdle], ["Falsification", card.falsification], ["Closest idea", card.closest_existing_idea],
    ];
    const dl = $("dl", "scout-review");
    for (const [label, text] of rows) dl.append($("dt", "", label), $("dd", "", text || "—"));
    detail.append(link, dl);
    article.append(head, detail, $("p", "scout-error", ""));
    return article;
  }

  function safeLink(title, url) {
    const link = $("a", "scout-source", title || url || "Source");
    try {
      const parsed = new URL(url);
      if (parsed.protocol !== "https:" || parsed.username || parsed.password) throw new Error("unsafe");
      link.href = parsed.href;
      link.rel = "noopener noreferrer";
      link.target = "_blank";
    } catch { link.removeAttribute("href"); }
    return link;
  }

  function morningSummary(data, compact = false) {
    const box = $("section", compact ? "scout-morning scout-morning-compact" : "scout-morning");
    const status = data.enabled ? "Nightly review enabled" : "Nightly review paused";
    box.append($("div", "scout-morning-top", $("h2", "", compact ? "Scout overnight" : "Morning summary"), $("span", "scout-state", status)));
    const stamp = value => new Date(value).toLocaleString([], {dateStyle: "short", timeStyle: "short"});
    box.append($("p", "scout-muted", `Routing is off · ${data.state || "idle"}${data.started ? ` · started ${stamp(data.started)}` : ""}${data.finished ? ` · finished ${stamp(data.finished)}` : ""}`));
    if (compact) {
      const link = $("a", "button", "Open Scout");
      link.href = "#scout";
      const amount = (n, label) => `${n} ${label}${n === 1 ? "" : "s"}`;
      box.append($("p", "", `${data.tested} tested · ${data.promising.length} promising · ${amount(data.blockers.length, "blocker")} · ${amount(data.decisions.length, "decision")}`));
      for (const text of [data.promising[0]?.title, data.blockers[0], data.decisions[0]]) {
        if (text) box.append($("p", "scout-muted", text));
      }
      box.append(link);
      return box;
    }
    const counts = $("dl", "scout-counts");
    for (const [label, n] of [["Sources", data.sources], ["Discovered", data.discovered], ["Duplicates", data.duplicates], ["Tested", data.tested]]) {
      counts.append($("div", "", $("dt", "", label), $("dd", "", String(Number(n) || 0))));
    }
    box.append(counts, $("p", "scout-muted", data.local_model
      ? "Local AI is on. It finds rules in the text and must quote every number. Up to one in five tests is an AI variation."
      : "Source rules only. No local model configured."));
    const promising = $("div", "scout-promising");
    promising.append($("h3", "", "Promising"));
    const usd = cents => (cents / 100).toLocaleString("en-US", {style: "currency", currency: "USD"});
    if (data.promising?.length) for (const item of data.promising) {
      const article = $("article", "scout-result");
      article.append(safeLink(item.title, item.url), $("p", "", item.reason || ""), $("p", "scout-meta", `${item.trades} trades · simulated net ${usd(item.net_cents)} · mean annual stressed prop net ${usd(item.payout_cents)}`));
      article.append($("details", "", $("summary", "", "Rules and screening evidence"),
        $("pre", "", JSON.stringify({rules: item.rules, evidence: item.evidence}, null, 2))));
      promising.append(article);
    } else promising.append($("p", "scout-muted", "No promising items in this summary."));
    box.append(promising);
    if (!compact) {
      for (const [heading, items] of [["Blockers", data.blockers], ["Decisions", data.decisions]]) {
        const section = $("section", "scout-notes"); section.append($("h3", "", heading));
        if (items?.length) { const list = $("ul"); for (const item of items) list.append($("li", "", item)); section.append(list); }
        else section.append($("p", "scout-muted", "None"));
        box.append(section);
      }
      if (data.recent?.length) {
        const recent = $("section", "scout-notes"); recent.append($("h3", "", "Recent sources"));
        const list = $("ul");
        for (const item of [...data.recent].sort((a,b) => Boolean(b.review) - Boolean(a.review)).slice(0, 5)) {
          const row = $("li"); row.append(safeLink(item.title, item.url), $("span", "scout-meta", ` · ${item.status || "queued"}${item.reason ? ` · ${item.reason}` : ""}`)); list.append(row);
          if (item.related?.length) row.append($("p", "scout-muted", "Related notes · " + item.related.join(" · ")));
          if (item.review) row.append($("details", "", $("summary", "", "Local AI review · unverified"),
            $("blockquote", "", item.review.quote), $("p", "", item.review.concern),
            $("p", "scout-muted", item.review.reference || "No matching note cited")));
        }
        recent.append(list); box.append(recent);
      }
    }
    return box;
  }

  let timer;
  function watchSummary(root, refresh) {
    clearInterval(timer);
    timer = setInterval(() => {
      if (!root.isConnected || root.closest("[hidden]")) clearInterval(timer);
      else if (!document.hidden) refresh();
    }, 60000);
  }

  async function launchSummary(call) {
    const root = document.getElementById("st-scout");
    if (!root) return;
    watchSummary(root, () => launchSummary(call));
    root.setAttribute("aria-busy", "true");
    try { root.replaceChildren(morningSummary(await call("scout/morning"), true)); }
    catch (error) { root.replaceChildren($("p", "scout-alert", error.message || "Scout summary could not be loaded.")); }
    finally { root.setAttribute("aria-busy", "false"); }
  }

  function library(call) {
    const form = $("form", "scout-panel"), results = $("div", "scout-notes");
    const query = input("Search MNQ research", "query", {type: "search", maxlength: 160,
      placeholder: "Opening range, failed checks, LucidFlex…"});
    const submit = $("button", "scout-button", "Search library");
    submit.type = "submit";
    results.setAttribute("aria-live", "polite");
    form.append(query, submit, results);
    form.addEventListener("submit", async event => {
      event.preventDefault();
      submit.disabled = true;
      try {
        const data = await call("scout/search", {query: value(form, "query")});
        results.replaceChildren(...data.matches.map(hit => $("article", "scout-result",
          $("h3", "", hit.title), $("p", "scout-muted", hit.section), $("p", "", hit.excerpt))));
        if (!data.matches.length) results.append("No matching research notes.");
      } catch (error) { results.replaceChildren(error.message); }
      finally { submit.disabled = false; }
    });
    return form;
  }

  function show(call) {
    const root = document.getElementById("scout");
    if (!root) return;
    root.replaceChildren();
    const intro = $("div", "scout-hero");
    intro.append($("h1", "", "Scout"), $("p", "", "Find sourced MNQ ideas and screen them against development history. Promising ideas still need independent validation."));
    const status = $("p", "scout-status", "Loading Scout cards…"); status.setAttribute("role", "status"); status.setAttribute("aria-live", "polite");
    const list = $("div", "scout-list");
    const panel = $("section", "scout-panel");
    const research = $("section", "scout-panel");
    const morning = $("section", "scout-panel");
    const showBrief = (item, title) => {
      const details = $("details", ""), body = $("pre", "");
      body.textContent = JSON.stringify(item.protocol, null, 2);
      details.append($("summary", "", title + " · " + item.id.slice(0, 8)), body);
      return details;
    };
    const error = $("p", "scout-alert"); error.hidden = true; error.setAttribute("role", "alert");
    let on = false;
    const paint = data => {
      on = !!data.enabled;
      power.replaceChildren(on ? "Turn off Scout" : "Turn on Scout");
      power.disabled = false;
      morning.replaceChildren(morningSummary(data));
    };
    const configure = async (enabled, buttonNode) => {
      const n = Number(budget.value);
      if (!Number.isInteger(n) || n < 1 || n > 10) { error.hidden = false; error.textContent = "Choose between 1 and 10 strategies per night."; return; }
      buttonNode.disabled = true;
      try {
        paint(await call("scout/configure", {enabled, budget: n}));
        error.hidden = true;
      } catch (e) { error.hidden = false; error.textContent = e.message || "Could not update the overnight schedule."; }
      finally { buttonNode.disabled = false; }
    };
    const power = button("Turn on Scout", () => configure(!on, power), "scout-button scout-primary");
    power.disabled = true;
    intro.append($("div", "scout-power", power, $("p", "scout-muted", "Turning Scout on approves this standing overnight schedule: free searches and development tests, up to your nightly limit, until you turn it off.")));
    const controls = $("section", "scout-panel scout-overnight");
    controls.append($("h2", "", "Overnight review"), $("p", "scout-muted", "Scout searches public feeds hourly between 20:00 and 06:00 local time. The app must be running and the computer awake. Unfinished work resumes after restart during that window. Approval covers free searches and development tests only. Pausing lets the active test finish."));
    const schedule = $("form", "scout-schedule");
    const budgetLabel = $("label", "scout-field"); budgetLabel.append($("span", "", "Strategies per night (1–10)"));
    const budget = $("input"); budget.type = "number"; budget.name = "budget"; budget.min = "1"; budget.max = "10"; budget.step = "1"; budget.value = "10"; budget.required = true; budgetLabel.append(budget);
    const saveSchedule = $("button", "scout-button scout-primary", "Save limit"); saveSchedule.type = "submit";
    schedule.append(budgetLabel, saveSchedule);
    schedule.addEventListener("submit", event => {
      event.preventDefault();
      configure(on, saveSchedule);
    });
    const importer = $("form", "scout-import"); importer.append($("h3", "", "Queue a public source"), input("Title", "title", {maxlength: 1000}), input("Source URL (HTTPS)", "url", {type: "url", maxlength: 1000}), input("Pasted source text", "text", {long: true, rows: 5, maxlength: 20000}));
    const importButton = $("button", "scout-button", "Queue source"); importButton.type = "submit"; importer.append(importButton);
    importer.addEventListener("submit", async event => {
      event.preventDefault(); if (!importer.reportValidity()) return;
      const url = value(importer, "url");
      try { if (new URL(url).protocol !== "https:") throw new Error("Use an HTTPS public source URL."); }
      catch (e) { error.hidden = false; error.textContent = e.message || "Enter a valid HTTPS source URL."; return; }
      importButton.disabled = true;
      try { const updated = await call("scout/import", {title: value(importer, "title"), url, text: value(importer, "text")}); importer.reset(); morning.replaceChildren(morningSummary(updated)); }
      catch (e) { error.hidden = false; error.textContent = e.message || "Could not queue the source."; }
      finally { importButton.disabled = false; }
    });
    controls.append(schedule, $("details", "", $("summary", "", "Add a public source"), importer));
    const refresh = async () => {
      const data = await call("scout/status");
      const cards = data.cards || [];
      const shortlist = data.shortlist || [];
      status.textContent = `${shortlist.length} of 5 shortlist places filled · ${cards.length} active ${cards.length === 1 ? "card" : "cards"}. Live routing is disabled.`;
      panel.hidden = status.hidden = !cards.length;
      list.replaceChildren();
      const ids = new Set();
      for (const card of [...shortlist, ...cards]) {
        if (ids.has(card.id)) continue;
        ids.add(card.id);
        list.append(sourceCard(card,
          async id => { await call("scout/dismiss", {id}); await refresh(); },
          async id => { await call("scout/archive", {id}); await refresh(); }));
      }
      if (!ids.size) list.append($("p", "scout-empty", "No proposals saved yet."));
      const saved = await call("scout/frozen");
      research.hidden = !saved.items.length && !shortlist.length;
      research.replaceChildren($("h2", "", "Study briefs"),
        $("p", "scout-muted", "Freeze up to five proposals with their controls and thresholds. A brief requires separate implementation review and approval. It cannot run tests."));
      if (shortlist.length) {
        const current = await call("scout/brief");
        if (!saved.items.some(item => item.id === current.id)) {
          const draft = showBrief(current, "Review the shortlist and protocol");
          draft.append(button("Freeze this brief", async () => {
            try {
              await call("scout/freeze", {id: current.id});
              await refresh();
            } catch (e) { error.hidden = false; error.textContent = e.message; }
          }));
          research.append(draft);
        }
      }
      for (const item of saved.items) research.append(showBrief(item, "Frozen brief"));
    };
    panel.append($("h2", "", "Source review"), list);
    root.append(intro, status, error, morning, library(call), controls, panel, research);
    refresh().catch(e => { status.textContent = "Scout status could not be loaded."; error.textContent = e.message || "Could not load Scout."; error.hidden = false; });
    watchSummary(morning, () => call("scout/morning").then(paint).catch(e => { error.hidden = false; error.textContent = e.message; }));
    call("scout/morning").then(data => { paint(data); budget.value = String(data.budget ?? 10); }).catch(e => { morning.replaceChildren($("p", "scout-alert", e.message || "Scout summary could not be loaded.")); });
  }
  window.Scout = {show, launchSummary};
})();
