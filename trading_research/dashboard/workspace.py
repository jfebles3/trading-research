"""Shared presentation for local replays and registered trials."""
from io import StringIO
import json

import pandas as pd
import streamlit as st

from trading_research import data
from trading_research.backtest import study, forward
from trading_research.dashboard import terminal


def trial_overview():
    registered = forward.trials()
    if not registered:
        return
    with st.expander(f"Forward testing  ·  {len(registered)} registered"):
        rows = []
        for key, spec in registered.items():
            last = forward.latest(key) or {}
            rows.append({"Trial": key[:8], "Universe": spec["universe"], "Risk": spec["risk"],
                         "Sessions": f"{last.get('sessions', 0)} / {spec['sessions']}",
                         "Through": last.get("end", "Awaiting data"),
                         **{v["Strategy"]: v["Result"] for v in last.get("verdicts", [])}})
        st.dataframe(rows, hide_index=True, width="stretch")


def settings(cfg):
    st.caption("Applies to new simulations in this session. Saved runs and frozen trials keep their settings.")
    limits, study_cfg = cfg["limits"], cfg["study"]
    with st.form("preferences", border=True):
        st.subheader("Simulation defaults")
        a, b = st.columns(2)
        cash = a.number_input("Starting cash per strategy ($)", 1., value=float(study_cfg["starting_cash"]))
        cost = b.number_input("Cost per fill (basis points)", 0., 500., float(study_cfg["bps"]))
        cap = a.number_input("Maximum position (%)", .01, 100., float(limits["max_position_pct"]*100))
        loss = b.number_input("Daily loss limit (%)", .01, 100., float(limits["daily_loss_limit_pct"]*100))
        orders = a.number_input("Maximum fills per day", 1, value=limits["max_orders_per_run"])
        if st.form_submit_button("Apply settings", type="primary"):
            st.session_state.overrides = {
                "study": dict(starting_cash=cash, bps=cost),
                "limits": dict(max_position_pct=cap/100, daily_loss_limit_pct=loss/100, max_orders_per_run=orders)}
            st.success("Applied to this session.")
    if st.button("Restore config.toml defaults"):
        st.session_state.pop("overrides", None)
        st.rerun()
    st.subheader("Daily drawdown limits")
    st.caption("Warnings flag losses from peak value. A pause stops new entries until the replay ends.")
    st.table(pd.DataFrame({k: v for k, v in cfg["drawdown"].items() if k != "combined"}).T
             .rename(columns={"warn": "Warning", "pause": "Pause"}).map(lambda x: f"{x:.1%}"))


def setup(cfg):
    groups = cfg["groups"]
    a, b = st.columns(2)
    group = a.selectbox("Universe", list(groups))
    profiles = [p for p in cfg["drawdown"] if p != "combined"]
    risk = b.selectbox("Risk profile", profiles, index=profiles.index(cfg["study"]["default_risk"]))
    plan = study.study_plan(cfg, risk)
    st.caption(", ".join(groups[group]) + "   ·   SPY is a benchmark only.")
    st.write(f"**USD {plan.starting_cash:,.2f}** per strategy  ·  **{plan.bps:g} bp** per fill  ·  "
             f"**{plan.warn:.1%}** warning  ·  **{plan.pause:.1%}** pause")
    return plan, groups[group], group, risk


def prices(symbols, key):
    local = data.available(symbols)
    if local and st.checkbox("Use Alpaca SIP cache", True, key="local"+key):
        def read():
            raw = data.source(data.DATA, "history", symbols)
            return raw[raw.date >= raw.groupby("symbol").date.min().max()]
        return read
    st.caption("Split-adjusted daily CSV · date, symbol, open, high, low, close, volume · optional dividend and lot")
    upload = st.file_uploader("Daily CSV", type="csv", key="csv"+key,
                              on_change=lambda: st.session_state.pop("origin"+key, None))
    if upload is not None:
        origin = st.text_input("Market data provider", key="origin"+key, max_chars=120,
                               help="Use only observed market data for research. Leave blank for development.")
        if key != "daily" and not data.csv_origin(origin):
            st.info("Identify the market data provider before updating a trial.")
            return None
        return lambda: pd.read_csv(upload)


def report(folder, strategies=False):
    meta = json.loads((folder / "settings.json").read_text(encoding="utf8"))
    if meta.get("environment") == "development":
        st.warning("Development replay. Excluded from research history.")
    else:
        st.caption(meta.get("csv_origin") or meta.get("price_source", "Unknown source"))
    summary = pd.read_csv(folder / "summary.csv")
    equity = pd.read_csv(folder / "equity.csv", index_col="date", parse_dates=True)
    terminal.run_strip(meta, folder, len(equity))
    if strategies:
        terminal.ranking(summary)
        with st.expander("Strategy settings", expanded=True):
            for name, spec in meta["plan"].get("strategies", {}).items():
                st.write(f"**{name}** · {spec['type']} · " + ", ".join(
                    f"{k} {v}" for k, v in spec.items() if k not in ("type", "control", "min_trades")))
    else:
        terminal.chart(summary, equity, meta["plan"]["starting_cash"])
        terminal.ranking(summary)
    with st.expander("Settings and data fingerprint"):
        st.json(meta)
    st.download_button("Download order log", (folder / "orders.csv").read_bytes(), "orders.csv", "text/csv")


def trial_page(cfg):
    st.caption("Register before collecting evidence. Each trial begins on the next New York exchange session.")
    trials = forward.trials()
    with st.expander("Register a daily trial", expanded=not trials):
        plan, symbols, group, risk = setup(cfg)
        a, _, _ = st.columns(3)
        n = a.number_input("Trial sessions", 1, 1260, cfg["trials"]["sessions"])
        benchmarks = cfg["trials"]["benchmarks"]
        st.write("To pass, a strategy must beat " + ", ".join(benchmarks) + " and its control after costs, "
                 "without a drawdown pause. Change controls and minimum trades in config.toml.")
        st.table(pd.DataFrame({k: {"Control": s.get("control") or "None", "Minimum trades": s.get("min_trades")}
                               for k, s in plan.strategies.items()}).T)
        st.caption("Only non-overlapping closed trades count. Short samples remain inconclusive. "
                   "The window closes after the chosen number of sessions, even with too few trades.")
        if st.button("Freeze and register", type="primary"):
            st.session_state.trial = forward.register(plan, symbols, group, risk, n, benchmarks)
            st.rerun()
    if trials:
        def label(k):
            s = trials[k]
            return f"{s['registered'][:10]}  ·  {s['universe']}  ·  {s['risk']}  ·  {k[:8]}"
        key = st.selectbox("Registered trial", list(trials), format_func=label, key="trial")
        spec, result = trials[key], forward.latest(key)
        n = spec["sessions"]
        done = result["sessions"] if result else 0
        dates = spec["dates"]
        st.subheader("Complete" if done == n else "In progress" if done else "Awaiting data")
        st.progress(done/n, text=f"{done} of {n} sessions   ·   {dates[-n]} through {dates[-1]}")
        if done < n:
            st.write(f"Supply every session from **{dates[0]}** for warm-up through **{dates[-n+done]}** "
                     "or later. Include only dates before today in New York.")
            st.caption(", ".join(spec["symbols"]))
            source = prices(spec["symbols"], key)
            if st.button("Update trial", disabled=source is None, type="primary"):
                try:
                    if st.session_state.get("csv"+key) is not None and not st.session_state.get("local"+key):
                        data.update_csv_trial(key, source, st.session_state.get("origin"+key))
                    elif data.manifest().get("massive_sessions"):
                        raise ValueError("Forward trials wait until Alpaca replaces the Massive fallback sessions.")
                    else:
                        forward.evaluate(key, source)
                except (ValueError, KeyError, TypeError, OSError, AttributeError) as exc:
                    st.error(str(exc))
                else:
                    st.rerun()
        if result:
            st.caption(f"Through {result['end']} · Lead is net return minus the strongest required benchmark in percentage points.")
            st.dataframe(pd.DataFrame(result["verdicts"]).round(3), hide_index=True, width="stretch")
            terminal.chart(pd.read_csv(StringIO(result["summary"])),
                           pd.read_csv(StringIO(result["equity"]), index_col="date", parse_dates=True),
                           spec["plan"]["starting_cash"])
            st.download_button("Download trial orders", result["orders"], "trial-orders.csv", "text/csv")
            st.download_button("Download all results", result["summary"], "trial-results.csv", "text/csv")
        with st.expander("Frozen trial settings"):
            st.json(spec, expanded=1)
    with st.expander("Experiment log"):
        st.dataframe(pd.DataFrame(forward.history()), hide_index=True, width="stretch")
