"""Versioned synthetic fixtures only. No market history or broker settings are read."""
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from .contracts import contract
from .qualification import opening_range_targets, qualify_csv
from .replay import replay

MINUTE = timedelta(minutes=1)
STARTING = 1_000_000
COSTS = dict(margin_cents=150_000, fee_cents=75, slippage_ticks=1, spread_ticks=2)


@dataclass(frozen=True)
class Session:
    """Explicit UTC window supplied by the calendar, including the flat-at open.

    A holiday has no window. An early close shortens cutoff. Both the exchange
    and broker restrictions must be known before the first simulated decision.
    """
    symbol: str
    start: datetime
    cutoff: datetime
    known_at: datetime
    exchange_stop: datetime
    broker_stop: datetime

    def validate(self):
        contract(self.symbol)
        for t in (self.start, self.cutoff, self.known_at, self.exchange_stop, self.broker_stop):
            if not isinstance(t, datetime) or t.utcoffset() != timedelta(0) or t.second or t.microsecond:
                raise ValueError("Missing or invalid UTC session metadata")
        if not self.known_at <= self.start < self.cutoff < min(self.exchange_stop, self.broker_stop):
            raise ValueError("Session outside known contract or broker limits")
        if self.cutoff - self.start >= timedelta(days=1):
            raise ValueError("Intraday windows only")


def replay_session(window, bars, targets, *, starting_cents=STARTING, costs=None):
    window.validate()
    if not bars or bars[0].at != window.start or bars[0].symbol != window.symbol:
        raise ValueError("Wrong session or contract")
    return replay(bars, targets, cutoff=window.cutoff, starting_cents=starting_cents,
                  **(COSTS if costs is None else costs))


def replay_schedule(sessions, *, starting_cents, costs):
    """Replay a preselected, chronological schedule. Only settled cash crosses a roll."""
    balance = starting_cents
    previous = None
    reports = []
    for window, bars, targets in sessions:
        window.validate()
        if previous and (window.start <= previous.cutoff or
                         contract(window.symbol).root != contract(previous.symbol).root):
            raise ValueError("Expected non-overlapping sessions for one product")
        result = replay_session(window, bars, targets, starting_cents=balance, costs=costs)
        balance = result["ending_cents"]
        reports.append(dict(symbol=window.symbol, rolled=bool(previous and previous.symbol != window.symbol),
                            **result))
        previous = window
    if not reports:
        raise ValueError("Empty schedule")
    return dict(sessions=reports, ending_cents=balance, net_cents=balance - starting_cents)


def combined_risk(markets, *, capital_cents, loss_limit_cents):
    """Check two synchronized synthetic books against one cash budget, without margin offsets."""
    if len(markets) != 2 or {m["root"] for m in markets} != {"MNQ", "MGC"}:
        raise ValueError("Expected both markets")
    if any(type(v) is not int or v <= 0 for v in (capital_cents, loss_limit_cents)):
        raise ValueError("Invalid shared limits")
    timeline = []
    for a, b in zip(*(m["marks"] for m in markets), strict=True):
        if a["at"] != b["at"]:
            raise ValueError("Mismatched valuation times")
        net = a["equity_cents"] + b["equity_cents"] - sum(m["starting_cents"] for m in markets)
        available = capital_cents + net - a["margin_cents"] - b["margin_cents"]
        if available < 0 or net <= -loss_limit_cents:
            raise ValueError("Shared margin or daily loss limit breached")
        timeline.append(dict(at=a["at"], net_cents=net, available_cents=available))
    if not timeline or timeline[-1]["net_cents"] != sum(m["net_cents"] for m in markets):
        raise ValueError("Unreconciled session")
    return timeline


def demo(symbol, name, base, moves):
    spec = contract(symbol)
    start = datetime(2027, 1, 12, 14, 30, tzinfo=UTC)
    cutoff = start + (len(moves) - 1) * MINUTE
    # Invented dates and prices, including both safety cutoffs.
    session = Session(symbol, start, cutoff, start - MINUTE,
                      start + timedelta(days=30), start + timedelta(days=25))
    rows = ["timestamp,symbol,open,high,low,close,volume"]
    previous = base
    for i, move in enumerate(moves):
        close = base + move
        ticks = (previous, max(previous, close) + 1, min(previous, close) - 1, close)
        prices = ",".join(str(Decimal(p) / spec.price_scale) for p in ticks)
        rows.append(f"{(start + i * MINUTE).isoformat()},{symbol},{prices},100")
        previous = close
    sample = qualify_csv("\n".join(rows).encode(), symbol=symbol, start=start, cutoff=cutoff,
                         protected_from=cutoff + MINUTE, source="synthetic", revision="fixture-v1")
    if not sample.accepted:
        raise ValueError(sample.quarantine_reason)
    bars = sample.bars
    targets = opening_range_targets(bars)
    report = replay_session(session, bars, targets)
    control = replay_session(session, bars, [0] * len(bars))
    # Same first eligible entry time, fixed long direction independent of price.
    baseline = replay_session(session, bars, [int(i >= 5) for i in range(len(bars))])
    stressed = replay_session(session, bars, targets, costs={**COSTS, "slippage_ticks": 2})
    peak = STARTING
    drawdown = 0
    for mark in report["marks"]:
        peak = max(peak, mark["equity_cents"])
        drawdown = max(drawdown, peak - mark["equity_cents"])
    return dict(root=spec.root, name=name, symbol=symbol, tick_cents=spec.tick_cents,
                starting_cents=STARTING, synthetic=True, provenance=sample.provenance,
                baseline_cents=baseline["net_cents"], drawdown_cents=drawdown,
                costs=COSTS.copy(), control_cents=control["net_cents"], stressed_cents=stressed["net_cents"],
                bars=[dict(at=b.at.isoformat(), close_ticks=b.close_ticks) for b in bars], **report)


def snapshot():
    markets = [
        demo("MNQH27", "Nasdaq-100", 80000, [0, 2, -1, 1, 0, 5, 8, 6, 9, 12, 14, 10, 18, 20, 19, 19]),
        demo("MGCJ27", "Gold", 30000, [0, -1, 1, 2, 0, -4, -6, -8, -3, -5, -1, 2, 3, 1, 4, 4]),
    ]
    return dict(profile="futures-only", synthetic=True, routing=False, markets=markets,
                combined=combined_risk(markets, capital_cents=STARTING, loss_limit_cents=20_000))
