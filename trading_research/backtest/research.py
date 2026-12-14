"""Offline long-only daily replay. This module has no broker or model access."""
from copy import deepcopy
from dataclasses import dataclass, field
import math
import re

import numpy as np
import pandas as pd

from trading_research.strategies import daily
from trading_research.strategies.daily import signals

# Archived-study defaults. config.toml [strategies] sets the active list.
STRATEGIES = {"Crossover": dict(type="crossover", fast=50, slow=200),
              "Relative strength": dict(type="relative_strength", fast=50, slow=200, period=20),
              "Breakout": dict(type="breakout", entry=55, exit=20)}
BENCHMARKS = ("SPY", "Equal basket", "Cash")


@dataclass(frozen=True)
class Plan:
    bps: float = 5
    delay: int = 1
    starting_cash: float = 5_000
    cap: float = 0.10
    max_orders: int = 3
    loss_limit: float = 0.02
    gap_reserve: float = 0.01
    warn: float | None = None
    pause: float | None = None
    strategies: dict = field(default_factory=lambda: deepcopy(STRATEGIES))

    def __post_init__(self):
        if not all(type(n) is int and n >= 1 for n in (self.delay, self.max_orders)):
            raise ValueError("delay and order count must be positive integers")
        if (not isinstance(self.strategies, dict) or not self.strategies
                or any(not isinstance(k, str) or k in BENCHMARKS for k in self.strategies)):
            raise ValueError("Name at least one strategy. SPY, Equal basket and Cash are reserved.")
        self.warmup  # validates every strategy's type and periods
        values = (self.bps, self.cap, self.loss_limit, self.starting_cash, self.gap_reserve)
        if any(type(v) not in (float, int) or not math.isfinite(v) for v in values):
            raise ValueError("research amounts must be finite numbers")
        if self.warn is not None or self.pause is not None:
            if not all(type(v) in (float, int) for v in (self.warn, self.pause)) or not 0 < self.warn < self.pause <= 1:
                raise ValueError("drawdown requires 0 < warn < pause <= 1")
        if not (0 <= self.bps <= 500 and 0 < self.cap <= 1
                and 0 < self.loss_limit <= 1 and self.starting_cash > 0 and 0 <= self.gap_reserve < 1):
            raise ValueError("invalid research settings")

    @property
    def warmup(self):
        """Sessions of history every strategy needs before its first signal, plus the fill delay."""
        return max(daily.warmup(spec) for spec in self.strategies.values()) + self.delay


def validate(data):
    """Fail closed on broken panels. Price anomalies require investigation, never silent winsorizing."""
    needed = {"date", "symbol", "open", "high", "low", "close", "volume"}
    if not needed.issubset(data) or data.empty:
        raise ValueError("Expected date, symbol, open, high, low, close, volume and optional dividend")
    d = data.copy()
    if "lot" not in d:
        d["lot"] = 1.
    if "dividend" not in d:
        d["dividend"] = 0.
    if d.symbol.isna().any() or any(not re.fullmatch("[A-Z][A-Z0-9.-]{0,14}", str(s)) for s in d.symbol.unique()):
        raise ValueError("Invalid symbol")
    d["date"] = pd.to_datetime(d.date, format="%Y-%m-%d", errors="raise")
    if d.date.dt.tz is not None or (d.date.dt.normalize() != d.date).any():
        raise ValueError("Expected a daily session date without a time or timezone")
    if d.date.isna().any() or d.duplicated(["date", "symbol"]).any() or (d.date.dt.day_of_week >= 5).any():
        raise ValueError("Missing, duplicate or weekend session")
    if "SPY" not in set(d.symbol) or not 2 <= d.symbol.nunique() <= 50:
        raise ValueError("Supply SPY and 1 to 49 other stocks or ETFs")
    d = d.sort_values(["date", "symbol"]).reset_index(drop=True)
    dates = d.date.drop_duplicates()
    if len(d) != len(dates) * d.symbol.nunique() or dates.diff().dt.days.gt(6).any():
        raise ValueError("Mismatched or gapped sessions. Supply a complete common calendar.")
    for col in ("open", "high", "low", "close", "volume", "dividend", "lot"):
        d[col] = pd.to_numeric(d[col], errors="raise").astype(float)
        if not np.isfinite(d[col]).all() or (d[col] < 0).any():
            raise ValueError(f"Invalid {col}")
    invalid = ((d.lot <= 0) | (d.low <= 0) | (d.volume <= 0) | (d.high < d[["open", "close"]].max(axis=1))
               | (d.low > d[["open", "close"]].min(axis=1)))
    prev = d.groupby("symbol").close.shift()
    invalid |= (d.high > prev * 1.6) | (d.low < prev * .4) | (d.high > d.low * 2)
    if invalid.any():
        row = d[invalid].iloc[0]
        raise ValueError(f"Check OHLC, volume or possible split/spike for {row.symbol} on {row.date.date()}")
    return d


def metrics(equity, initial):
    e = np.r_[initial, np.asarray(equity, dtype=float)]
    r = np.diff(e) / e[:-1]
    volatility = r.std(ddof=1) if len(r) > 1 else 0
    return {"return_pct": 100 * (e[-1] / e[0] - 1),
            "annual_pct": 100 * ((e[-1] / e[0]) ** (252 / len(r)) - 1),
            "drawdown_pct": 100 * (e / np.maximum.accumulate(e) - 1).min(),
            "sharpe": math.sqrt(252) * r.mean() / volatility if volatility > 1e-12 else None}


def drawdown_stress(returns, block=10, paths=1000, seed=42):
    """Circular block resampling of daily portfolio returns over a 252-session horizon."""
    r = np.asarray(returns)
    if len(r) < 252:
        return None, None
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, len(r), (paths, math.ceil(252 / block), 1))
    idx = ((starts + np.arange(block)) % len(r)).reshape(paths, -1)[:, :252]
    paths_eq = np.cumprod(1 + r[idx], axis=1)
    peak = np.maximum(1, np.maximum.accumulate(paths_eq, axis=1))
    worst = 100 * (paths_eq / peak - 1).min(axis=1)
    cutoff = float(np.quantile(worst, .05))
    return cutoff, float(worst[worst <= cutoff].mean())


def replay(data, rule, start, plan=Plan(), end=None, *, fresh_signals=False):
    """Start flat, use history only to warm up, and value open holdings at the final close."""
    def panel(col):
        return data.pivot(index="date", columns="symbol", values=col).sort_index()

    close = panel("close")
    opening = panel("open")
    div = panel("dividend")
    buy, sell = signals(close, plan.strategies[rule])
    symbols = list(buy.columns)
    entries, exits = buy.to_numpy(), sell.to_numpy()
    dates = close.index
    first = int(dates.searchsorted(pd.Timestamp(start)))
    if fresh_signals:
        entries = entries.copy()
        entries[:first] = False
    last = int(dates.searchsorted(pd.Timestamp(end), side="right")) if end else len(dates)
    if first < plan.warmup or last <= first:
        raise ValueError("Supply enough completed sessions before the chosen start and at least one test day.")
    opens = opening[symbols].to_numpy()
    closes = close[symbols].to_numpy()
    payouts = div[symbols].to_numpy()
    lots = panel("lot")
    steps = lots[symbols].to_numpy()
    qty = np.zeros(len(symbols))
    basis = np.zeros(len(symbols))
    income = np.zeros(len(symbols))
    peak = equity = cash = plan.starting_cash
    paused = warned = False
    fee = plan.bps / 10000
    journal, curve, deferred = [], [], {}
    for i in range(first, last):
        j = i - plan.delay
        dividend = qty * payouts[i]
        income += dividend
        cash += dividend.sum()
        mark = cash + qty @ opens[i]
        # Check opening gaps and prior closes before admitting exposure. Exits stay enabled.
        if plan.pause is not None:
            low = min(mark, equity)
            paused |= bool(low <= peak * (1 - plan.pause))
            warned |= bool(low <= peak * (1 - plan.warn))
        allowed = mark > equity * (1 - plan.loss_limit)
        budget = plan.cap * min(equity, mark)
        # Exit first. Alphabetical tie-breaks never use today's later returns.
        orders = 0
        for k in np.flatnonzero(exits[j] & (qty > 0)):
            deferred.setdefault(k, j)
        for k in [*list(deferred), *np.flatnonzero(entries[j] & (qty == 0))]:
            price = float(opens[i, k])
            side = "sell" if qty[k] else "buy"
            trade = {"signal": str(dates[deferred.get(k, j)].date()), "session": str(dates[i].date()), "symbol": symbols[k],
                     "side": side, "open": price * steps[i, k], "qty": 0, "cost": 0., "pnl": None, "status": "filled"}
            journal.append(trade)
            if orders >= plan.max_orders:
                trade["status"] = "order cap"
                continue
            if side == "buy":
                if paused:
                    trade["status"] = "drawdown pause"
                    continue
                if not allowed:
                    trade["status"] = "loss limit"
                    continue
                # Reserve a buffer for gaps before the opening quote. Never resize at the open.
                lot = steps[i, k]  # number of adjusted units in one then-tradable share
                units = lot * int(plan.cap * equity / (lot * closes[i-1, k] * (1 + plan.gap_reserve) * (1 + fee)))
                if units < lot or units * price * (1 + fee) > min(cash, budget):
                    trade["status"] = "no capacity"
                    continue
                qty[k] = units
                basis[k] = units * price * (1 + fee)
                cash -= basis[k]
            else:
                deferred.pop(k)
                units = qty[k]
                proceeds = units * price * (1 - fee)
                cash += proceeds
                trade["pnl"] = proceeds - basis[k] + income[k]
                qty[k] = basis[k] = income[k] = 0
            orders += 1
            trade.update(qty=round(units / steps[i, k], 6), open=price * steps[i, k], cost=price * units * fee)
        invested = qty @ closes[i]
        equity = cash + invested
        peak = max(peak, equity)
        if plan.pause is not None:
            paused |= bool(equity <= peak * (1 - plan.pause))
            warned |= bool(equity <= peak * (1 - plan.warn))
        curve.append((equity, cash, invested / equity, int((qty > 0).sum())))
    daily = pd.DataFrame(curve, columns=["equity", "cash", "exposure", "positions"], index=dates[first:last])
    daily["return"] = daily.equity.pct_change().fillna(daily.equity.iloc[0] / plan.starting_cash - 1)
    daily["drawdown"] = daily.equity / daily.equity.cummax().clip(lower=plan.starting_cash) - 1
    daily["spy"] = hold(opening.SPY, close.SPY, div.SPY, first, last, plan.starting_cash, fee)
    daily["basket"] = sum(hold(opening[s], close[s], div[s], first, last, plan.starting_cash / len(symbols), fee, lots[s].iloc[first])
                          for s in symbols)
    trades = pd.DataFrame(journal, columns=["signal", "session", "symbol", "side", "open", "qty", "cost", "pnl", "status"])
    realized = trades.pnl.dropna().astype(float)
    losses = -realized[realized < 0].sum()
    cutoff, tail = drawdown_stress(daily["return"])
    summary = {**metrics(daily.equity, plan.starting_cash),
               "completed": len(realized), "open": int(daily.positions.iloc[-1]),
               "win_pct": 100 * (realized > 0).mean() if len(realized) else None,
               "profit_factor": realized[realized > 0].sum() / losses if losses else None,
               "cost": float(trades.cost.sum()), "blocked": int((trades.status != "filled").sum()),
               "exposure_pct": daily.exposure.mean() * 100,
               "stress_pct": cutoff, "tail_mean_pct": tail}
    if plan.pause is not None:
        summary.update(warned=warned, paused=paused)
    return summary, daily, trades


def hold(opening, close, dividends, first, last, capital, fee, lot=1.):
    price = opening.iloc[first]
    units = lot * int(capital / (lot * price * (1 + fee)))
    payouts = dividends.iloc[first:last].copy()
    payouts.iloc[0] = 0.
    return capital + units * (close.iloc[first:last] + payouts.cumsum() - price * (1 + fee))
