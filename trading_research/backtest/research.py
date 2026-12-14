"""Offline long-only daily replay. This module has no broker or model access."""
from copy import deepcopy
from dataclasses import dataclass, field, replace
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
PORTFOLIO = "Equal portfolio"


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
    combined: float | None = None  # portfolio-wide drawdown pause, used only when strategies share a budget
    strategies: dict = field(default_factory=lambda: deepcopy(STRATEGIES))

    def __post_init__(self):
        if not all(type(n) is int and n >= 1 for n in (self.delay, self.max_orders)):
            raise ValueError("delay and order count must be positive integers")
        if (not isinstance(self.strategies, dict) or not self.strategies
                or any(not isinstance(k, str) or k in (*BENCHMARKS, PORTFOLIO) for k in self.strategies)):
            raise ValueError("Name at least one strategy. SPY, Equal basket, Cash and Equal portfolio are reserved.")
        self.warmup  # validates every strategy's type and periods
        values = (self.bps, self.cap, self.loss_limit, self.starting_cash, self.gap_reserve)
        if any(type(v) not in (float, int) or not math.isfinite(v) for v in values):
            raise ValueError("research amounts must be finite numbers")
        if self.warn is not None or self.pause is not None:
            if not all(type(v) in (float, int) for v in (self.warn, self.pause)) or not 0 < self.warn < self.pause <= 1:
                raise ValueError("drawdown requires 0 < warn < pause <= 1")
        if self.combined is not None and (type(self.combined) not in (float, int) or not 0 < self.combined <= 1):
            raise ValueError("combined pause must be between 0 and 1")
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


def size(plan, equity, price, lot=1.):
    """Whole then-tradable shares (in adjusted units) for one position, sized at the prior close with a gap reserve."""
    fee = plan.bps / 10000
    return lot * int(plan.cap * equity / (lot * price * (1 + plan.gap_reserve) * (1 + fee)))


def hit(equity, peak, limit):
    """True once equity is `limit` below its peak. Peaks include starting cash."""
    return limit is not None and bool(equity <= peak * (1 - limit))


def panels(data):
    return {col: data.pivot(index="date", columns="symbol", values=col).sort_index()
            for col in ("close", "open", "dividend", "lot")}


def bounds(dates, start, end, plan):
    first = int(dates.searchsorted(pd.Timestamp(start)))
    last = int(dates.searchsorted(pd.Timestamp(end), side="right")) if end else len(dates)
    if first < plan.warmup or last <= first:
        raise ValueError("Supply enough completed sessions before the chosen start and at least one test day.")
    return first, last


class Book:
    """One strategy's cash and holdings, stepped a session at a time: open, trade, close."""

    def __init__(self, p, rule, first, plan, fresh_signals=False):
        spec = plan.strategies[rule]
        buy, sell = signals(p["close"], spec)
        # Detect noncausal custom rules by recomputing prefixes. Built-in formulas
        # cannot refer to future rows by construction.
        if spec["type"] not in {"formula", "breakout", "relative_strength", "crossover"}:
            for stop in range(first, len(buy)):
                earlier = signals(p["close"].iloc[:stop], spec)
                if any(not x.iloc[:stop].equals(y) for x, y in zip((buy, sell), earlier)):
                    raise ValueError("Strategy changes earlier signals when future prices arrive.")
        self.p, self.plan, self.first = p, plan, first
        self.symbols = symbols = list(buy.columns)
        self.entries, self.exits = buy.to_numpy(), sell.to_numpy()
        if fresh_signals:
            self.entries = self.entries.copy()
            self.entries[:first] = False
        self.dates = p["close"].index
        self.opens = p["open"][symbols].to_numpy()
        self.closes = p["close"][symbols].to_numpy()
        self.payouts = p["dividend"][symbols].to_numpy()
        self.steps = p["lot"][symbols].to_numpy()
        self.qty = np.zeros(len(symbols))
        self.basis = np.zeros(len(symbols))
        self.income = np.zeros(len(symbols))
        self.peak = self.equity = self.cash = plan.starting_cash
        self.paused = self.warned = False
        self.fee = plan.bps / 10000
        self.journal, self.curve, self.deferred = [], [], {}

    def open(self, i):
        """Pay dividends and mark holdings at the open. Returns the lower of that mark and the prior close."""
        plan = self.plan
        dividend = self.qty * self.payouts[i]
        self.income += dividend
        self.cash += dividend.sum()
        self.mark = self.cash + self.qty @ self.opens[i]
        # Check opening gaps and prior closes before admitting exposure. Exits stay enabled.
        low = min(self.mark, self.equity)
        if plan.pause is not None:
            self.paused |= hit(low, self.peak, plan.pause)
            self.warned |= hit(low, self.peak, plan.warn)
        return low

    def trade(self, i, blocked=False):
        """Fill yesterday's signals at today's open. `blocked` is a portfolio-wide pause on new buys."""
        plan, fee, qty, steps = self.plan, self.fee, self.qty, self.steps
        j = i - plan.delay
        allowed = self.mark > self.equity * (1 - plan.loss_limit)
        budget = plan.cap * min(self.equity, self.mark)
        # Exit first. Alphabetical tie-breaks never use today's later returns.
        orders = 0
        for k in np.flatnonzero(self.exits[j] & (qty > 0)):
            self.deferred.setdefault(k, j)
        for k in [*list(self.deferred), *np.flatnonzero(self.entries[j] & (qty == 0))]:
            price = float(self.opens[i, k])
            side = "sell" if qty[k] else "buy"
            trade = {"signal": str(self.dates[self.deferred.get(k, j)].date()), "session": str(self.dates[i].date()),
                     "symbol": self.symbols[k], "side": side, "open": price * steps[i, k], "qty": 0, "cost": 0.,
                     "pnl": None, "status": "filled"}
            self.journal.append(trade)
            if orders >= plan.max_orders:
                trade["status"] = "order cap"
                continue
            if side == "buy":
                if self.paused or blocked:
                    trade["status"] = "drawdown pause" if self.paused else "portfolio pause"
                    continue
                if not allowed:
                    trade["status"] = "loss limit"
                    continue
                # Reserve a buffer for gaps before the opening quote. Never resize at the open.
                lot = steps[i, k]  # number of adjusted units in one then-tradable share
                units = size(plan, self.equity, self.closes[i-1, k], lot)
                if units < lot or units * price * (1 + fee) > min(self.cash, budget):
                    trade["status"] = "no capacity"
                    continue
                qty[k] = units
                self.basis[k] = units * price * (1 + fee)
                self.cash -= self.basis[k]
            else:
                self.deferred.pop(k)
                units = qty[k]
                proceeds = units * price * (1 - fee)
                self.cash += proceeds
                trade["pnl"] = proceeds - self.basis[k] + self.income[k]
                qty[k] = self.basis[k] = self.income[k] = 0
            orders += 1
            trade.update(qty=round(units / steps[i, k], 6), open=price * steps[i, k], cost=price * units * fee)

    def close(self, i):
        invested = self.qty @ self.closes[i]
        self.equity = self.cash + invested
        self.peak = max(self.peak, self.equity)
        if self.plan.pause is not None:
            self.paused |= hit(self.equity, self.peak, self.plan.pause)
            self.warned |= hit(self.equity, self.peak, self.plan.warn)
        self.curve.append((self.equity, self.cash, invested / self.equity, int((self.qty > 0).sum())))
        return self.equity

    def result(self, last):
        plan, p, first, symbols = self.plan, self.p, self.first, self.symbols
        fee = self.fee
        daily = pd.DataFrame(self.curve, columns=["equity", "cash", "exposure", "positions"],
                             index=self.dates[first:last])
        daily["return"] = daily.equity.pct_change().fillna(daily.equity.iloc[0] / plan.starting_cash - 1)
        daily["drawdown"] = daily.equity / daily.equity.cummax().clip(lower=plan.starting_cash) - 1
        opening, close, div, lots = p["open"], p["close"], p["dividend"], p["lot"]
        daily["spy"] = hold(opening.SPY, close.SPY, div.SPY, first, last, plan.starting_cash, fee)
        daily["basket"] = sum(hold(opening[s], close[s], div[s], first, last, plan.starting_cash / len(symbols), fee,
                                   lots[s].iloc[first]) for s in symbols)
        trades = pd.DataFrame(self.journal, columns=["signal", "session", "symbol", "side", "open", "qty", "cost",
                                                     "pnl", "status"])
        summary = {**stats(daily, trades, plan.starting_cash), "open": int(daily.positions.iloc[-1]),
                   "exposure_pct": daily.exposure.mean() * 100}
        if plan.pause is not None:
            summary.update(warned=self.warned, paused=self.paused)
        return summary, daily, trades


def stats(daily, trades, initial):
    realized = trades.pnl.dropna().astype(float)
    losses = -realized[realized < 0].sum()
    cutoff, tail = drawdown_stress(daily["return"])
    return {**metrics(daily.equity, initial),
            "completed": len(realized),
            "win_pct": 100 * (realized > 0).mean() if len(realized) else None,
            "profit_factor": realized[realized > 0].sum() / losses if losses else None,
            "cost": float(trades.cost.sum()), "blocked": int((trades.status != "filled").sum()),
            "stress_pct": cutoff, "tail_mean_pct": tail}


def replay(data, rule, start, plan=Plan(), end=None, *, fresh_signals=False):
    """Start flat, use history only to warm up, and value open holdings at the final close."""
    p = panels(data if end is None else data.loc[data.date <= pd.Timestamp(end)])
    first, last = bounds(p["close"].index, start, end, plan)
    book = Book(p, rule, first, plan, fresh_signals)
    for i in range(first, last):
        book.open(i)
        book.trade(i)
        book.close(i)
    return book.result(last)


def portfolio(data, names, start, plan=Plan(), end=None, *, fresh_signals=False):
    """The named strategies split starting cash equally, each in its own book. Once combined equity falls
    plan.combined below its peak, no book may buy again. Exits stay enabled."""
    if not names:
        raise ValueError("Name at least one strategy for the portfolio.")
    p = panels(data if end is None else data.loc[data.date <= pd.Timestamp(end)])
    first, last = bounds(p["close"].index, start, end, plan)
    share = replace(plan, starting_cash=plan.starting_cash / len(names))
    books = [Book(p, name, first, share, fresh_signals) for name in names]
    peak = equity = plan.starting_cash
    blocked = False
    for i in range(first, last):
        for b in books:
            b.open(i)
        # Compare simultaneous marks, never a mix of yesterday and today.
        blocked |= hit(sum(b.mark for b in books), peak, plan.combined)
        for b in books:
            b.trade(i, blocked)
        equity = sum(b.close(i) for b in books)
        peak = max(peak, equity)
        blocked |= hit(equity, peak, plan.combined)
    parts = [b.result(last) for b in books]
    daily = pd.DataFrame({"equity": sum(d.equity for _, d, _ in parts)})
    daily["return"] = daily.equity.pct_change().fillna(daily.equity.iloc[0] / plan.starting_cash - 1)
    trades = pd.concat([t.assign(book=n) for n, (_, _, t) in zip(names, parts)], ignore_index=True)
    invested = sum(d.equity * d.exposure for _, d, _ in parts)
    summary = {**stats(daily, trades, plan.starting_cash), "open": sum(s["open"] for s, _, _ in parts),
               "exposure_pct": (invested / daily.equity).mean() * 100, "paused": blocked}
    return summary, daily.equity, trades


def hold(opening, close, dividends, first, last, capital, fee, lot=1.):
    price = opening.iloc[first]
    units = lot * int(capital / (lot * price * (1 + fee)))
    payouts = dividends.iloc[first:last].copy()
    payouts.iloc[0] = 0.
    return capital + units * (close.iloc[first:last] + payouts.cumsum() - price * (1 + fee))
