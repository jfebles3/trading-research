"""Deterministic, integer-tick synthetic futures accounting replay."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable, Sequence

from .contracts import contract


@dataclass(frozen=True)
class Bar:
    """OHLC prices in contract ticks; ``at`` is the UTC bar-open time."""

    at: datetime
    symbol: str
    open_ticks: int
    high_ticks: int
    low_ticks: int
    close_ticks: int


def _utc(value: datetime, label: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{label} must be timezone-aware UTC")
    if value.second != 0 or value.microsecond != 0:
        raise ValueError(f"{label} must be aligned to a whole minute")


def _whole_int(value: object, label: str, *, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be an integer")
    if minimum is not None and value < minimum:
        raise ValueError(f"{label} must be at least {minimum}")
    return value


def replay(
    bars: Iterable[Bar],
    targets: Sequence[int],
    *,
    cutoff: datetime,
    starting_cents: int,
    margin_cents: int,
    fee_cents: int,
    slippage_ticks: int,
    spread_ticks: int,
    max_contracts: int = 1,
) -> dict:
    """Replay one symbol session.

    ``targets[i]`` is the desired signed position known at bar ``i`` close;
    it is filled at bar ``i + 1`` open. The bar exactly at ``cutoff`` is
    required, and any position is forcibly closed there. ``spread_ticks`` is
    the full quoted bid/ask width. Each fill crosses one half (rounding up to
    a whole tick), while slippage is charged in the trade's adverse direction.
    Fees are cents per contract per side. Margin is required for the entire
    post-fill position, including after a reversal.
    """
    _utc(cutoff, "cutoff")
    starting_cents = _whole_int(starting_cents, "starting_cents", minimum=1)
    margin_cents = _whole_int(margin_cents, "margin_cents", minimum=1)
    fee_cents = _whole_int(fee_cents, "fee_cents", minimum=0)
    slippage_ticks = _whole_int(slippage_ticks, "slippage_ticks", minimum=0)
    spread_ticks = _whole_int(spread_ticks, "spread_ticks", minimum=0)
    max_contracts = _whole_int(max_contracts, "max_contracts", minimum=1)

    rows = list(bars)
    if not rows or len(rows) != len(targets):
        raise ValueError("bars and targets must be nonempty and have equal length")
    if any(not isinstance(row, Bar) for row in rows):
        raise ValueError("bars must contain Bar values")
    symbol = rows[0].symbol
    if not isinstance(symbol, str):
        raise ValueError("bar symbol must be a dated contract")
    instrument = contract(symbol)
    if not isinstance(instrument.tick_cents, int) or instrument.tick_cents <= 0:
        raise ValueError("contract tick value is missing or invalid")

    previous_at = None
    for i, (bar, target) in enumerate(zip(rows, targets)):
        _utc(bar.at, f"bar {i} time")
        if bar.symbol != symbol:
            raise ValueError("replay accepts one dated symbol only")
        if previous_at is not None and bar.at <= previous_at:
            raise ValueError("bar times must be strictly increasing")
        if previous_at is not None and bar.at - previous_at != timedelta(minutes=1):
            raise ValueError("bars must form a continuous one-minute UTC grid")
        previous_at = bar.at
        if bar.at > cutoff:
            raise ValueError("bars after cutoff are not allowed")
        values = (bar.open_ticks, bar.high_ticks, bar.low_ticks, bar.close_ticks)
        if any(isinstance(v, bool) or not isinstance(v, int) or v <= 0 for v in values):
            raise ValueError("OHLC values must be positive integer ticks")
        if not (bar.low_ticks <= min(bar.open_ticks, bar.close_ticks)
                <= max(bar.open_ticks, bar.close_ticks) <= bar.high_ticks):
            raise ValueError("invalid OHLC range")
        if isinstance(target, bool) or not isinstance(target, int):
            raise ValueError("targets must be signed whole contract counts")
        if abs(target) > max_contracts:
            raise ValueError("target exceeds max_contracts")
    cutoff_indices = [i for i, row in enumerate(rows) if row.at == cutoff]
    if not cutoff_indices:
        raise ValueError("missing cutoff open; cannot guarantee session flattening")
    cutoff_index = cutoff_indices[0]

    balance = starting_cents
    lots: list[list[int]] = []  # [signed quantity, entry execution ticks]
    fills: list[dict] = []
    marks: list[dict] = []

    def position() -> int:
        return sum(qty for qty, _ in lots)

    def execute(at: datetime, bar: Bar, desired: int) -> None:
        nonlocal balance, lots
        current = position()
        delta = desired - current
        if delta == 0:
            return
        side = 1 if delta > 0 else -1
        half_spread = (spread_ticks + 1) // 2
        execution_ticks = bar.open_ticks + side * (slippage_ticks + half_spread)
        if execution_ticks <= 0:
            raise ValueError("cost-adjusted fill price must be positive")

        remaining = min(abs(delta), abs(current)) if current * delta < 0 else 0
        opening_qty = abs(delta) - remaining
        realized = 0
        while remaining:
            lot_qty, entry_ticks = lots[0]
            closing = min(remaining, abs(lot_qty))
            # Long lots close with a sell; short lots close with a buy.
            realized += (execution_ticks - entry_ticks) * instrument.tick_cents * closing * (1 if lot_qty > 0 else -1)
            leftover = abs(lot_qty) - closing
            if leftover:
                lots[0][0] = (1 if lot_qty > 0 else -1) * leftover
            else:
                lots.pop(0)
            remaining -= closing

        total_fee = abs(delta) * fee_cents
        next_balance = balance + realized - total_fee
        if next_balance < 0:
            raise ValueError("fill costs exceed available cash")
        if abs(desired) * margin_cents > next_balance:
            raise ValueError("insufficient cash for post-fill initial margin")
        if opening_qty:
            lots.append([side * opening_qty, execution_ticks])
        balance = next_balance
        fills.append({
            "at": at.isoformat(),
            "symbol": symbol,
            "quantity": delta,
            "price_ticks": execution_ticks,
            "fee_cents": total_fee,
            "balance_cents": balance,
        })

    # Open-time transition applies only a target decided at the preceding close.
    for i, bar in enumerate(rows):
        if i == cutoff_index:
            execute(bar.at, bar, 0)
        elif i > 0:
            execute(bar.at, bar, targets[i - 1])

        open_pnl = sum((bar.close_ticks - entry_ticks) * instrument.tick_cents * qty
                       for qty, entry_ticks in lots)
        equity = balance + open_pnl
        required_margin = abs(position()) * margin_cents
        if required_margin > equity:
            raise ValueError("open equity fell below required margin")
        marks.append({
            "at": (bar.at + timedelta(minutes=1)).isoformat(),
            "equity_cents": equity,
            "margin_cents": required_margin,
            "available_cents": equity - required_margin,
            "position": position(),
        })

    if position() != 0:
        raise ValueError("unresolved position at cutoff")
    return {
        "fills": fills,
        "marks": marks,
        "ending_cents": balance,
        "net_cents": balance - starting_cents,
    }
