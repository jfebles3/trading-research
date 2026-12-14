"""Read-only evidence and local CSV replay. Accessible without a brokerage account."""
import json
from trading_research.config import ROOT

import pandas as pd
import streamlit as st


LABELS = {"rule": "Strategy", "return_pct": "Net %", "drawdown_pct": "Worst drop %",
          "completed": "Closed trades", "sharpe": "Sharpe", "test": "Scenario",
          "exposure_pct": "Invested %", "spy_pct": "SPY morning %"}
RULES = {
    "Crossover": "Buy after the 50-day average crosses above the 200-day average. Exit on a downward cross.",
    "Relative strength": "Use that same crossover only when the last 20 sessions also beat SPY.",
    "Breakout": "Buy a close above the preceding 55 closes. Sell below the preceding 20 closes.",
}


def table(rows, keys):
    frame = pd.DataFrame(rows)[keys].rename(columns=LABELS).round(3)
    if "Closed trades" in frame:
        frame["Closed trades"] = frame["Closed trades"].astype("Int64")
    st.dataframe(frame, hide_index=True, width="stretch")


def headline(row, cash):
    net = row["return_pct"]
    a, b, c = st.columns(3)
    a.metric("End balance", f"\u0024{cash * (1 + net / 100):,.2f}", f"{net:+.3f}%")
    b.metric("Worst drop", f"{row['drawdown_pct']:.2f}%")
    c.metric("Closed trades", row["completed"])


def render():
    path = ROOT / "docs/archive/evidence.json"
    report = json.loads(path.read_text(encoding="utf8"))
    cash = report["plan"]["starting_cash"]
    st.header("Archived study")
    st.caption("HISTORICAL SIMULATION   /   $5,000 START   /   NO ORDERS")
    mode = st.radio("Time horizon", ["Daily", "5 minutes", "15 minutes"], horizontal=True)
    if mode == "Daily":
        left, right = st.columns(2)
        period = left.selectbox("Test window", ["Later", "Early"],
                                format_func=lambda x: "2022 – Nov 2026" if x == "Later" else "2014 – 2021")
        rule = right.selectbox("Strategy", list(RULES))
        rows = [v for v in report["daily"] if v["period"] == period]
        selected = next(v for v in rows if v["rule"] == rule)
        st.write(RULES[rule])
        headline(selected, cash)
        curve = pd.DataFrame.from_dict(report["curves"][period], orient="index")
        curve.index = pd.to_datetime(curve.index)
        st.line_chart(curve[[rule, "SPY hold", "Equal initial basket"]], y_label="Month-end value ($)")
        st.caption("SPY tracks the S&P 500. The basket buys the same seven symbols once with equal starting budgets.")
        table(rows, ["rule", "return_pct", "drawdown_pct", "completed", "exposure_pct", "sharpe"])
        st.caption("Sharpe measures return per unit of volatility. Higher is better for this measure. "
                   "Invested shows the average share of the account held in stocks and ETFs.")
        if period == "Later":
            variants = [r for r in report["stress"] if r["rule"] == rule]
            st.subheader("What happens if assumptions change?")
            table(variants, ["test", "return_pct", "drawdown_pct", "completed"])
            st.caption("20 bp means 20 cents per $100 traded. Shorter and longer change the lookback windows by about 10%.")
            with st.expander("Would this work on other holdings?"):
                st.write("Same rules and dates on nine sector ETFs. All three lagged the simple sector basket.")
                table(report["sectors"], ["rule", "return_pct", "drawdown_pct", "completed", "sharpe"])
                st.caption(", ".join(report["sector_universe"][:-1]))
                st.write("The daily returns of crossover and relative strength had a correlation of 0.994. "
                         "They moved almost identically. Counting them as two independent votes would be misleading.")
        with st.expander("How bad could a year get?"):
            st.write(f"In 1,000 simulated years, about 5% had a drop of {abs(selected['stress_pct']):.1f}% "
                     f"or worse. Those drops averaged {abs(selected['tail_mean_pct']):.1f}%. These simulations reuse 10-day stretches from this test. Future losses can be larger.")
            st.dataframe(pd.DataFrame([r for r in report["years"]
                                       if (int(r["year"]) >= 2022) == (period == "Later")]).round(2), hide_index=True)
            st.caption("Calendar returns in percent. The final year ends in November.")
    else:
        minutes = int(mode.split()[0])
        rows = [r for r in report["intraday"] if r["bars"] == minutes]
        st.subheader("Opening range breakout")
        st.write("Wait for a completed candle to close above the first half-hour high. "
                 "Buy at the next bar and exit at 11 a.m. New York time.")
        headline(rows[0], cash)
        st.info("Only 42 mornings from Oct 14 to Dec 11, 2026. Both timeframes lost money after modeled costs.")
        curve = pd.DataFrame.from_dict(report["curves"][str(minutes)], orient="index")
        curve.index = pd.to_datetime(curve.index)
        st.line_chart(curve[["equity"]], y_label="Balance after exit ($)")
        table(rows, ["test", "return_pct", "drawdown_pct", "completed", "spy_pct"])
        st.caption("SPY morning buys at 9:30 and sells at 11 with nearly all cash each day. It takes much more "
                   "exposure. Holding cash returned 0%. The input includes 39 bars reporting zero volume.")
    st.caption("Today's watchlist favors technology stocks. Picking past winners can inflate results. "
               "The tests use whole shares, a 10% entry cap and 0.05% per fill. Actual fills can differ.")
    st.download_button("Download full study", path.read_bytes(), "evidence.json", "application/json")
