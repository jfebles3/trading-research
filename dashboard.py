"""Local Streamlit entry point."""
import pandas as pd
import streamlit as st

from trading_research import config, data
from trading_research.backtest import intraday, study
from trading_research.dashboard import research_ui

st.set_page_config(page_title="Trading Research", layout="wide")
st.title("Trading Research")
st.caption("Local simulation only. No broker orders or AI requests.")
page = st.sidebar.radio("Workspace", ["Daily comparison", "Saved runs", "Archived study", "Intraday CSV"])


def show_run(folder):
    st.subheader("Strategy and benchmark results")
    summary = pd.read_csv(folder / "summary.csv")
    equity = pd.read_csv(folder / "equity.csv", index_col="date", parse_dates=True)
    st.caption(f"{equity.index[0]:%b %d, %Y} to {equity.index[-1]:%b %d, %Y}   /   {len(equity):,} sessions")
    st.line_chart(equity, y_label="Portfolio value ($)")
    research_ui.table(summary, ["rule", "return_pct", "drawdown_pct", "sharpe", "completed", "blocked"])
    for row in summary.head(len(study.RULES)).itertuples():
        if row.paused:
            st.warning(f"{row.rule} reached its drawdown pause. Only exits were allowed thereafter.")
        elif row.warned:
            st.info(f"{row.rule} crossed its drawdown warning threshold.")
    with st.expander("Settings and data fingerprint"):
        st.code((folder / "settings.json").read_text(encoding="utf8"), language="json")
    st.download_button("Download order log", (folder / "orders.csv").read_bytes(), "orders.csv", "text/csv")


def daily(cfg):
    groups = {"Watchlist": cfg["limits"]["watchlist"], "Sector ETFs": cfg["study"]["sector_etfs"]}
    col1, col2 = st.columns(2)
    group = col1.selectbox("Universe", list(groups))
    profiles = [p for p in cfg["drawdown"] if p != "combined"]
    risk = col2.selectbox("Risk profile", profiles, index=profiles.index(cfg["study"]["default_risk"]))
    symbols = groups[group]
    plan = study.study_plan(cfg, risk)
    st.caption(", ".join(symbols) + "  /  SPY is the benchmark only.")
    a, b, c = st.columns(3)
    a.metric("Starting cash per strategy", f"${plan.starting_cash:,.2f}")
    b.metric("Cost per fill", f"{plan.bps:g} bp")
    c.metric("Drawdown warning / pause", f"{plan.warn:.1%} / {plan.pause:.1%}")
    local = all((data.DATA / f"{symbol}-history.json").is_file() for symbol in symbols)
    use_local = local and st.checkbox("Use saved historical snapshots", value=True)
    uploaded = None
    if not use_local:
        st.write("Upload split-adjusted daily prices for all listed symbols on a common calendar.")
        st.code("date,symbol,open,high,low,close,volume", language=None)
        st.caption("Optional dividend and lot columns. Use YYYY-MM-DD dates.")
        uploaded = st.file_uploader("Daily CSV", type="csv")
    if st.button("Compare strategies", type="primary", disabled=not use_local and uploaded is None):
        if use_local:
            raw = data.source(data.DATA, "history", symbols)
            # Symbols can have different listing dates. Never silently fill internal gaps.
            raw = raw[raw.date >= raw.groupby("symbol").date.min().max()]
        else:
            raw = pd.read_csv(uploaded)
        result = study.compare(raw, plan, symbols)
        result[0].update(universe=group, risk_profile=risk)
        st.session_state.last_run = study.save_run(result)
    if "last_run" in st.session_state:
        st.caption("Last saved comparison. Rerun to apply new settings.")
        show_run(st.session_state.last_run)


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
    if page == "Daily comparison":
        daily(config.load())
    elif page == "Saved runs":
        folders = sorted((config.ROOT / "logs/runs").glob("*/settings.json"), reverse=True)
        if folders:
            show_run(st.selectbox("Run (UTC)", [p.parent for p in folders], format_func=lambda p: p.name))
        else:
            st.info("Run a daily comparison to save your first study.")
    elif page == "Archived study":
        research_ui.render()
    else:
        morning(config.load())
except (ValueError, TypeError, KeyError, IndexError, OverflowError, OSError) as exc:
    st.error(f"Check your settings and data. {exc}")
