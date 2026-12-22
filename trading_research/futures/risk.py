"""Offline, one-trade futures stop and risk-sizing replay.

The simulator consumes only caller supplied OHLC bars and close-time signals.
It is deterministic and does not connect to a feed, account, or order route.
"""

from __future__ import annotations

from datetime import timedelta
from math import ceil, isfinite
from typing import Sequence

from .contracts import contract
from .replay import Bar, _utc, _whole_int


def run_session(
    bars: Sequence[Bar],
    targets: Sequence[int],
    *,
    stop_ticks: int,
    reward_r: float,
    mode: str = "fixed",
    risk_cents: int = 10_000,
    capital_cents: int = 1_000_000,
    max_contracts: int = 3,
    margin_cents: int = 150_000,
    fee_cents: int = 75,
    slippage_ticks: int = 1,
    spread_ticks: int = 2,
    max_hold: int = 12,
) -> dict:
    """Replay one first-signal trade with protective stop and integer sizing.

    A signal at a bar close enters at the next bar open. The final bar open is
    a mandatory flat cutoff, so it cannot be an entry. Stops and reward targets
    are checked against each bar's range; a stop takes precedence if both are
    touched. Gap-through stops execute from the open. Stop adjustments use only
    completed bars and take effect on the following bar.
    """
    stop_ticks = _whole_int(stop_ticks, "stop_ticks", minimum=1)
    risk_cents = _whole_int(risk_cents, "risk_cents", minimum=1)
    capital_cents = _whole_int(capital_cents, "capital_cents", minimum=1)
    max_contracts = _whole_int(max_contracts, "max_contracts", minimum=1)
    margin_cents = _whole_int(margin_cents, "margin_cents", minimum=1)
    fee_cents = _whole_int(fee_cents, "fee_cents", minimum=0)
    slippage_ticks = _whole_int(slippage_ticks, "slippage_ticks", minimum=0)
    spread_ticks = _whole_int(spread_ticks, "spread_ticks", minimum=0)
    max_hold = _whole_int(max_hold, "max_hold", minimum=1)
    if isinstance(reward_r, bool) or not isinstance(reward_r, (int, float)) or not isfinite(reward_r) or reward_r <= 0:
        raise ValueError("reward_r must be positive")
    if mode not in {"fixed", "volatility", "structure", "trailing", "breakeven"}:
        raise ValueError("unsupported stop mode")
    rows = list(bars)
    if not rows or len(rows) != len(targets):
        raise ValueError("bars and targets must be nonempty and have equal length")
    if any(not isinstance(row, Bar) for row in rows):
        raise ValueError("bars must contain Bar values")
    symbol = rows[0].symbol
    instrument = contract(symbol)
    previous = None
    for i, (bar, target) in enumerate(zip(rows, targets)):
        _utc(bar.at, f"bar {i} time")
        if bar.symbol != symbol:
            raise ValueError("replay accepts one dated symbol only")
        if previous is not None and (bar.at <= previous or bar.at - previous != timedelta(minutes=1)):
            raise ValueError("bars must form a continuous one-minute UTC grid")
        previous = bar.at
        vals = (bar.open_ticks, bar.high_ticks, bar.low_ticks, bar.close_ticks)
        if any(isinstance(v, bool) or not isinstance(v, int) or v <= 0 for v in vals):
            raise ValueError("OHLC values must be positive integer ticks")
        if not bar.low_ticks <= min(bar.open_ticks, bar.close_ticks) <= max(bar.open_ticks, bar.close_ticks) <= bar.high_ticks:
            raise ValueError("invalid OHLC range")
        if isinstance(target, bool) or not isinstance(target, int) or target not in (-1, 0, 1):
            raise ValueError("targets must be -1, 0, or 1")

    half_spread = (spread_ticks + 1) // 2
    one_side_cost_ticks = slippage_ticks + half_spread
    trade_side_cost_cents = one_side_cost_ticks * instrument.tick_cents
    fills: list[dict] = []
    balance = capital_cents
    planned_risk = 0
    actual_stop = stop_ticks
    entry_i = None
    direction = 0
    quantity = 0
    entry_price = 0
    live_stop = 0
    take = 0
    favorable_extreme = 0
    reason = "no_signal"
    signal_seen = False
    time_exit_pending = False

    def execute(side: int, qty: int, reference: int) -> int:
        nonlocal balance
        # All fills pay adverse spread and slippage; stop gaps use the worse open.
        price = reference + side * one_side_cost_ticks
        if price <= 0:
            raise ValueError("cost-adjusted fill price must be positive")
        fee = qty * fee_cents
        balance -= fee
        return price

    def record(index: int, side: int, qty: int, price: int) -> None:
        fills.append({"at": rows[index].at.isoformat(),
                      "symbol": symbol, "quantity": side * qty, "price_ticks": price,
                      "fee_cents": qty * fee_cents, "balance_cents": balance})

    for i, bar in enumerate(rows):
        if i == len(rows) - 1 or time_exit_pending:
            if direction:
                fill = execute(-direction, quantity, bar.open_ticks)
                balance += (fill - entry_price) * instrument.tick_cents * direction * quantity
                record(i, -direction, quantity, fill)
                reason = "cutoff" if i == len(rows) - 1 else "time"
            break

        # One trade maximum; a close signal from bar i-1 enters at this open.
        if not direction and not signal_seen and i > 0 and targets[i - 1] != 0:
            signal_seen = True
            direction = targets[i - 1]
            entry_i = i
            # Dynamic initial distances can tighten the supplied hard stop only.
            distance = stop_ticks
            if mode == "volatility" and i >= 2:
                ranges = [max(rows[j].high_ticks - rows[j].low_ticks,
                              abs(rows[j].high_ticks - rows[j - 1].close_ticks),
                              abs(rows[j].low_ticks - rows[j - 1].close_ticks))
                          for j in range(max(1, i - 5), i)]
                distance = min(stop_ticks, max(1, round(sum(ranges) / len(ranges))))
            elif mode == "structure":
                lookback = rows[max(0, i - 5):i]
                extreme = min(b.low_ticks for b in lookback) if direction > 0 else max(b.high_ticks for b in lookback)
                structural = (bar.open_ticks - extreme) if direction > 0 else (extreme - bar.open_ticks)
                if structural > 0:
                    distance = min(stop_ticks, structural)
            actual_stop = max(1, distance)
            friction = 2 * (trade_side_cost_cents + fee_cents)
            unit_risk = actual_stop * instrument.tick_cents + friction
            quantity = min(max_contracts, risk_cents // unit_risk,
                           capital_cents // (margin_cents + 2 * fee_cents))
            if quantity < 1 or quantity * margin_cents + 2 * quantity * fee_cents > capital_cents:
                direction = 0
                quantity = 0
                reason = "risk_or_capital_limit"
                continue
            planned_risk = quantity * unit_risk
            entry_price = execute(direction, quantity, bar.open_ticks)
            record(i, direction, quantity, entry_price)
            live_stop = bar.open_ticks - direction * actual_stop
            # Quote the target in net planned R. Round away from entry to a tradable tick.
            reward_ticks = ceil((unit_risk * reward_r + friction) / instrument.tick_cents)
            take = bar.open_ticks + direction * reward_ticks
            if live_stop <= 0 or take <= 0:
                raise ValueError("stop or reward price must be positive")
            favorable_extreme = bar.open_ticks

        if not direction:
            continue

        # Intrabar stop precedence makes ambiguous OHLC bars conservative.
        stop_touched = bar.low_ticks <= live_stop if direction > 0 else bar.high_ticks >= live_stop
        take_touched = bar.high_ticks >= take if direction > 0 else bar.low_ticks <= take
        if stop_touched or take_touched:
            reference = take
            if stop_touched:
                reference = min(bar.open_ticks, live_stop) if direction > 0 else max(bar.open_ticks, live_stop)
            fill = execute(-direction, quantity, reference)
            realized = (fill - entry_price) * instrument.tick_cents * direction * quantity
            balance += realized
            record(i, -direction, quantity, fill)
            reason = "stop" if stop_touched else "target"
            break

        held = i - entry_i + 1
        if held >= max_hold:
            time_exit_pending = True
            continue

        # Adjustments computed at close become active next bar.
        if direction > 0:
            favorable_extreme = max(favorable_extreme, bar.high_ticks)
        else:
            favorable_extreme = min(favorable_extreme, bar.low_ticks)
        if mode == "trailing":
            candidate = favorable_extreme - direction * actual_stop
            live_stop = max(live_stop, candidate) if direction > 0 else min(live_stop, candidate)
        elif mode == "breakeven" and (favorable_extreme - entry_price) * direction >= actual_stop:
            # Include both fees and the expected exit friction in the break-even trigger.
            extra = one_side_cost_ticks + (2 * fee_cents + instrument.tick_cents - 1) // instrument.tick_cents
            candidate = entry_price + direction * extra
            if (bar.close_ticks - candidate) * direction <= 0:
                continue
            live_stop = max(live_stop, candidate) if direction > 0 else min(live_stop, candidate)

    # Return actual realized trade P&L and the original sized risk budget use.
    net = balance - capital_cents
    return {"net_cents": net, "risk_cents": planned_risk,
            "r_multiple": (net / planned_risk if planned_risk else None),
            "fills": fills, "reason": reason, "stop_ticks": actual_stop}
