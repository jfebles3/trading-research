"""Compact research panels. All values come from the selected simulation."""
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

from trading_research.backtest import study

# Keep each series recognizable when the active rule or comparison list changes.
SERIES = {"Crossover": "#3987e5", "SPY": "#d95926", "Equal basket": "#199e70",
          "Relative strength": "#c98500", "Breakout": "#d55181", "Cash": "#008300"}


def navigation():
    st.html(Path(__file__).with_name("terminal.css").read_text(encoding="utf8"))
    with st.sidebar:
        st.html('<div class="desk-brand"><b>TR</b> Trading Research</div>')
        page = st.radio("Workspace", ["Overview", "Strategies", "Backtesting", "Forward testing",
                                      "History", "Settings", "Archived study", "Intraday CSV"])
        st.divider()
        st.html('<div class="desk-book"><header>Local session</header>'
                '<div class="desk-line">Data <b>Local files</b></div>'
                '<div class="desk-line">Broker <span>Disconnected</span></div>'
                '<div class="desk-line">Orders <span>Disabled</span></div></div>')
    st.html(f'<div class="desk-bar"><strong role="heading" aria-level="1">{page}</strong>'
            'USD &nbsp; / &nbsp; New York <span>● Simulation only</span></div>')
    return page


def run_strip(meta, folder, sessions):
    fields = [meta["universe"], meta["risk_profile"] + " risk", f'{meta["start"]} → {meta["end"]}',
              f"{sessions:,} sessions", f'{meta["plan"]["bps"]/100:g}% per fill', "ID " + folder.name[-10:]]
    st.html('<div class="desk-meta"><b>DAILY REPLAY</b>' +
            "".join(f"<span>{escape(item)}</span>" for item in fields) + "</div>")


def number(value, fmt=".2f", suffix=""):
    return "—" if pd.isna(value) else format(value, fmt) + suffix


def state(row):
    if str(row.get("paused", False)).lower() == "true":
        return "PAUSED"
    if str(row.get("warned", False)).lower() == "true":
        return "WARNING"
    return "CLEAR"


def matrix(rows, strategies):
    headers = ["Strategy" if strategies else "Benchmark", "Net %", "Annual %", "Worst drop %", "Sharpe"]
    if strategies:
        headers += ["Win %", "Closed", "Blocked", "Risk"]
    body = []
    for _, row in rows.iterrows():
        cells = [escape(row.rule), number(row.return_pct, "+.2f"), number(row.annual_pct, "+.2f"),
                 number(row.drawdown_pct), number(row.sharpe, ".3f")]
        if strategies:
            cells += [number(row.win_pct, ".1f"), number(row.completed, ".0f"),
                      number(row.blocked, ".0f"), state(row)]
        colors = {"PAUSED": "desk-down", "WARNING": "desk-warn", "CLEAR": "desk-up"}
        line = []
        for value in cells:
            style = colors.get(value, "")
            if value.startswith(("+", "-")):
                style = "desk-up" if value.startswith("+") else "desk-down"
            line.append(f'<td class="{style}">{value}</td>')
        body.append("<tr>" + "".join(line) + "</tr>")
    st.html('<div class="desk-scroll" tabindex="0"><table class="desk-matrix"><thead><tr>' +
            "".join(f"<th>{name}</th>" for name in headers) + "</tr></thead><tbody>" +
            "".join(body) + "</tbody></table></div>")


def ranking(summary):
    labels = {"Sharpe": "sharpe", "Net return": "return_pct", "Smallest drop": "drawdown_pct"}
    heading, control = st.columns([1, 2])
    heading.subheader("Strategy rankings")
    sort = control.segmented_control("Rank by", list(labels), default="Sharpe",
                                     label_visibility="collapsed") or "Sharpe"
    mask = ~summary.rule.isin(study.BENCHMARKS)
    matrix(summary[mask].sort_values(labels[sort], ascending=False), True)
    matrix(summary[~mask], False)
    st.caption("Each rule starts with its own balance. A pause stops new buys and still allows exits.")
    with st.expander("How to read these numbers"):
        st.markdown(
            "**Sharpe** measures return relative to volatility. Higher means more return for the same volatility.\n\n"
            "**Worst drop** is the largest decline from a previous peak. **Annual %** expresses the run's "
            "growth as a yearly rate. Short runs can produce extreme annualized figures.\n\n"
            "**Closed** counts completed trades. **Blocked** counts orders that did not fill. "
            "**Win %** is the share of closed trades that made money. A dash means the metric is unavailable.\n\n"
            "**Risk** shows the highest threshold reached during the run. A warning flags a decline "
            "without stopping entries.")


def diagnostics(row, spread):
    items = [
        ("Risk state", state(row)),
        ("Sharpe", number(row.sharpe, ".3f")),
        ("Annual return", number(row.annual_pct, "+.2f", "%")),
        ("Net vs SPY", number(spread, "+.2f", " pp")),
        ("Avg. invested", number(row.exposure_pct, ".1f", "%")),
        ("Win rate", number(row.win_pct, ".1f", "%")),
        ("Profit factor", number(row.profit_factor)),
        ("Open positions", number(row.open, ".0f")),
        ("Blocked orders", number(row.blocked, ".0f")),
        ("Trading costs", "$" + number(row.cost, ",.2f")),
    ]
    st.html('<div class="desk-book"><header>Risk and execution</header>' +
            "".join(f'<div class="desk-line">{label}<b data-state="{value}">{value}</b></div>' for label, value in items)
            + "</div>")


def drawdown(series, cash, sessions):
    """Keep the pre-window high when zooming in on an existing decline."""
    decline = 100 * (series / series.cummax().clip(lower=cash) - 1)
    return decline.tail(sessions).rename("Drawdown")


def balance_spec(names):
    """One observation per date for the cursor, with individual lines drawn by fold."""
    x = {"field": "Session", "type": "temporal", "scale": {"type": "utc"}, "title": None}
    details = [{"field": "Date", "type": "nominal"}]
    details += [{"field": name, "type": "quantitative", "format": "$,.2f"} for name in names]
    details.append({"field": "Drawdown", "type": "quantitative", "format": ".2%"})
    return {
        "height": 235,
        "encoding": {"x": x},
        "layer": [
            {"transform": [{"fold": names, "as": ["Series", "Balance"]}],
             "mark": {"type": "line", "clip": True},
             "encoding": {
                 "y": {"field": "Balance", "type": "quantitative", "title": "Balance ($)",
                       "axis": {"format": ",.0f"}},
                 "color": {"field": "Series", "type": "nominal",
                           "scale": {"domain": names, "range": [SERIES[name] for name in names]},
                           "legend": {"orient": "bottom", "title": None, "symbolStrokeWidth": 3}},
                 "strokeWidth": {"condition": {"test": {"field": "Series", "equal": names[0]},
                                                "value": 2.5}, "value": 1.6}}},
            {"params": [{"name": "cursor", "select": {"type": "point", "fields": ["Session"],
                         "nearest": True, "on": "pointerover", "clear": "pointerout"}}],
             "mark": {"type": "rule", "color": "#cedbe6"},
             "encoding": {"opacity": {"condition": {"param": "cursor", "empty": False, "value": .7},
                                      "value": 0}, "tooltip": details}}
        ],
    }


def chart(summary, equity, cash):
    a, b, c = st.columns([1.4, 1, 2.4])
    rule = a.selectbox("Strategy", [r for r in summary.rule if r not in study.BENCHMARKS])
    windows = {"All": len(equity), "1 year": 252, "3 months": 63, "1 month": 21}
    period = b.selectbox("Chart range", list(windows))
    refs = c.multiselect("Compare with", [k for k in equity if k != rule], ["SPY", "Equal basket"])
    stats = summary.set_index("rule")
    row = stats.loc[rule]
    value = equity[rule].iloc[-1]
    a, b, c, d, e = st.columns(5)
    a.metric("End balance", f"${value:,.2f}")
    b.metric("Net profit", f"${value-cash:,.2f}")
    c.metric("Net return", f"{row.return_pct:+.2f}%")
    d.metric("Worst drop", f"{row.drawdown_pct:.2f}%", help="Largest decline from a previous peak.")
    e.metric("Closed trades", int(row.completed))
    if state(row) == "PAUSED":
        st.warning(f"{rule} hit its drawdown limit. The simulation stopped new buys and continued to allow exits.")
    elif state(row) == "WARNING":
        st.info(f"{rule} reached its drawdown warning. New buys were still allowed.")
    left, right = st.columns([3, 1.25])
    with left:
        shown = equity[[rule, *refs]].tail(windows[period])
        if len(shown) == 1:
            st.dataframe(shown, width="stretch")
        else:
            dd = drawdown(equity[rule], cash, len(shown))
            panel = shown.assign(Session=shown.index.strftime("%Y-%m-%d"),
                                 Date=shown.index.strftime("%b %d, %Y"), Drawdown=dd / 100)
            st.vega_lite_chart(panel.reset_index(drop=True), balance_spec(list(shown)), width="stretch")
            st.area_chart(dd, y_label="Drawdown %", height=142, color="#f26778")
    with right:
        diagnostics(row, row.return_pct - stats.loc["SPY", "return_pct"])
    st.caption(f"Charts show {shown.index[0]:%b %d, %Y} to {shown.index[-1]:%b %d, %Y}. "
               f"Drawdown shows how far {rule} fell below its previous peak. Metrics cover the full run.")
    with st.expander("Risk and execution guide"):
        st.write("Net vs SPY is the difference in total return, measured in percentage points (pp). "
                 "Average invested shows how much of the balance was typically in positions. "
                 "Profit factor divides total winning trade profits by total losing trade losses. "
                 "A dash means the ratio cannot be calculated.")
