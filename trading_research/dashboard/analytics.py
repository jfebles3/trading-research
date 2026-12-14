"""Descriptive statistics on matched, after-cost daily balances."""
import numpy as np
import pandas as pd


def analyze(equity, cash, rule, window):
    if window not in (21, 63, 126, 252):
        raise ValueError("Unsupported rolling window")
    prices = equity.set_index("date")
    prices.index = pd.to_datetime(prices.index)
    returns = prices.pct_change(fill_method=None)
    returns.iloc[0] = prices.iloc[0] / cash - 1
    r = returns[rule]
    spy = returns["SPY"]
    roll = r.rolling(window)
    vol = roll.std()
    variance = spy.rolling(window).var()
    frame = pd.DataFrame({
        "Volatility": vol * np.sqrt(252) * 100,
        "Sharpe": roll.mean() / vol.where(vol > 1e-12) * np.sqrt(252),
        "Beta": roll.cov(spy) / variance.where(variance > 1e-20),
        "Drawdown": (prices[rule] / prices[rule].cummax().clip(lower=cash) - 1) * 100
    })
    frame["date"] = frame.index.strftime("%Y-%m-%d")
    monthly = (1 + r).groupby(r.index.strftime("%Y-%m")).prod() - 1
    annual = (1 + r).groupby(r.index.strftime("%Y")).prod() - 1
    counts, edges = np.histogram(r * 100, bins=25, range=(-1, 1) if r.abs().max() == 0 else None)
    corr = returns.drop(columns="Cash", errors="ignore").corr()
    return dict(rolling=frame, monthly=(monthly * 100).to_dict(), annual=(annual * 100).to_dict(),
                correlation=corr, counts=counts.tolist(), edges=edges.tolist(),
                flat=int((r == 0).sum()), positive=int((r > 0).sum()), negative=int((r < 0).sum()))
