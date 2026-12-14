"""Local Streamlit entry point."""
import json
import sqlite3

import pandas as pd
import streamlit as st

from trading_research import config, data
from trading_research.backtest import intraday, study
from trading_research.dashboard import research_ui, terminal, workspace

st.set_page_config(page_title="Trading Research", layout="wide")
page = terminal.navigation()


def daily(cfg):
    with st.container(border=True):
        plan, symbols, group, risk = workspace.setup(cfg)
        source = workspace.prices(symbols, "daily")
        if st.button("Compare strategies", type="primary", disabled=source is None):
            with st.spinner("Replaying daily sessions..."):
                result = study.compare(source(), plan, symbols)
                cached = st.session_state.get("localdaily", False)
                result[0].update(universe=group, risk_profile=risk,
                                 price_source=data.PROVIDER if cached else data.CSV,
                                 cache=data.manifest() if cached else None)
                st.session_state.last_run = study.save_run(result)
    if "last_run" in st.session_state:
        st.caption("Last saved comparison. Rerun to apply new settings.")
        workspace.report(st.session_state.last_run)


def saved(page):
    if page == "Overview":
        workspace.trial_overview()
    folders = list(data.sourced_runs(config.ROOT / "logs/runs"))
    if not folders:
        st.info("Open Backtesting to run a comparison with Alpaca data or a CSV.")
        if page == "Overview" and data.archive_path().exists():
            workspace.example()
        return
    folder = folders[0]
    if page == "History":
        left, right = st.columns(2)
        folder = left.selectbox("Saved run (UTC)", folders, format_func=lambda p: p.name)
        other = right.selectbox("Compare with", [None, *[p for p in folders if p != folder]],
                                format_func=lambda p: p.name if p else "Single run")
        if other:
            st.caption("Each column uses its own dates and assumptions. Check both before comparing returns.")
            for col, path in zip(st.columns(2), (folder, other)):
                with col:
                    meta = json.loads((path / "settings.json").read_text(encoding="utf8"))
                    st.write(f"**{meta['universe']}** / {meta['risk_profile']}")
                    st.caption(f"{meta['start']} to {meta['end']} / USD {meta['plan']['starting_cash']:,.2f}")
                    research_ui.table(pd.read_csv(path / "summary.csv"),
                                      ["rule", "return_pct", "drawdown_pct", "sharpe"])
            st.divider()
    workspace.report(folder, strategies=page == "Strategies")


def morning(cfg):
    st.header("Opening range breakout")
    st.write("Upload five-minute prices for SPY and at least one other symbol, 09:30 through 11:00 New York time.")
    st.code("date,symbol,open,high,low,close,volume", language=None)
    st.caption("Exploratory replay using the daily cost and position settings. Daily drawdown profiles do not apply.")
    minutes = st.radio("Signal interval in minutes", [5, 15], horizontal=True)
    upload = st.file_uploader("Intraday CSV", type="csv")
    if upload and st.button("Run simulation"):
        plan = study.study_plan(cfg, cfg["study"]["default_risk"])
        row, curve, trades = intraday.morning(intraday.prepare(pd.read_csv(upload)), minutes, plan)
        research_ui.headline(row, plan.starting_cash)
        st.line_chart(curve[["equity", "spy"]])
        st.download_button("Download order log", trades.to_csv(index=False), "orders.csv", "text/csv")


try:
    cfg = config.load()
    for section, changes in st.session_state.get("overrides", {}).items():
        cfg[section].update(changes)
    if page == "Backtesting":
        daily(cfg)
    elif page == "Forward testing":
        workspace.trial_page(cfg)
    elif page == "Settings":
        workspace.settings(cfg)
    elif page == "Archived study":
        research_ui.render()
    elif page == "Intraday CSV":
        morning(cfg)
    else:
        saved(page)
except (ValueError, TypeError, KeyError, IndexError, OverflowError, OSError, sqlite3.Error) as exc:
    st.error(f"Check your settings and data. {exc}")
