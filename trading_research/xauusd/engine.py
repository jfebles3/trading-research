"""Single-position simulation. Signed prices make short rules symmetric."""
from dataclasses import dataclass, asdict
from math import isfinite

from .market import M5


@dataclass(frozen=True)
class Settings:
    cash: float = 10000
    risk: float = 100
    tick: float = .01
    buffer_ticks: int = 1
    width: int = 2
    retrace: float = .5
    expiry: int = 24
    target: float = 2.5
    comparison: float = 5
    spread: float = .20
    slip: float = .03
    fee: float = .02

    def __post_init__(self):
        for k, v in asdict(self).items():
            if type(v) not in (int, float) or not isfinite(v) or v < 0:
                raise ValueError(f"Invalid {k}")
            if k not in ("spread", "slip", "fee") and not v:
                raise ValueError(f"Expected positive {k}")
            if k in ("width", "expiry", "buffer_ticks") and type(v) != int:
                raise ValueError(f"Expected integer {k}")
        if self.retrace > 1:
            raise ValueError("Retracement exceeds 100%")


@dataclass
class Setup:
    side: int
    first: int
    origin: float
    peak: float
    pull: int | None = None
    extreme: float | None = None
    second: int | None = None


@dataclass
class Trade:
    side: int
    first: int
    pull: int
    second: int
    entry_bar: int
    entry: float
    stop: float
    target: float
    ounces: float
    exit_bar: int
    exit: float
    reason: str
    ambiguous: bool
    commission: float
    net: float
    r: float


def enter(q, i, price, cfg):
    s = q.side
    entry = price + s * (cfg.spread / 2 + cfg.slip)
    stop = s * (q.extreme - cfg.tick * cfg.buffer_ticks)
    distance = s * (entry - stop)
    target = entry + s * cfg.target * distance
    if (min(entry, stop, target) <= 0 or distance <= 0 or
            s * (price - stop) <= cfg.spread / 2 or s * price <= q.origin):
        return None
    return Trade(s, q.first, q.pull, q.second, i, entry, stop, target,
                 cfg.risk / distance, -1, 0, "", False, 0, 0, 0)


def settle(t, i, bar, cfg, last):
    s = t.side
    half = cfg.spread / 2
    opening = s * bar.open - half
    worst, best = sorted((s * bar.low - half, s * bar.high - half))
    stop, target = s * t.stop, s * t.target
    if opening <= stop:
        fill, reason = opening - cfg.slip, "gap_stop"
    elif opening >= target:
        fill, reason = target, "target"
    elif worst <= stop:
        fill, reason = stop - cfg.slip, "stop"
        t.ambiguous = best >= target
    elif best >= target:
        fill, reason = target, "target"
    elif last:
        fill, reason = s * bar.close - half - cfg.slip, "forced"
    else:
        return False
    t.exit_bar, t.exit, t.reason = i, s * fill, reason
    t.commission = 2 * cfg.fee * t.ounces
    t.net = (fill - s * t.entry) * t.ounces - t.commission
    t.r = t.net / cfg.risk
    return True


def simulate(bars, frames, start, end, cfg, require_gap=False):
    trades = []
    q = position = None
    balance = cfg.cash
    for i in range(start, end):
        b, ctx = bars[i], frames[i]
        contiguous = i > 0 and bars[i-1].time + M5 == b.time
        if not contiguous:
            q = None
        if q and q.second is not None:
            # Only the previous close is known at this open.
            position = enter(q, i, b.open, cfg)
            q = None
            if not position:
                continue
        if position:
            if settle(position, i, b, cfg, i == end - 1):
                trades.append(position)
                balance += position.net
                position = None
                if balance < cfg.risk:
                    break
            continue
        s = ctx.bias
        if q and (q.side != s or i - q.first > cfg.expiry):
            q = None
            continue
        if not s or not contiguous or balance < cfg.risk:
            continue
        bottom, top = sorted((s * b.low, s * b.high))
        prev, close = s * bars[i-1].close, s * b.close
        if not q:
            level, origin = (ctx.high, ctx.low) if s == 1 else (ctx.low, ctx.high)
            if level is not None and origin is not None and (
                prev <= s * level < close and bottom > s * origin and s * origin < s * level
            ):
                q = Setup(s, i, s * origin, top)
        elif bottom <= q.origin:
            q = None
        elif q.pull is None:
            threshold = q.peak - cfg.retrace * (q.peak - q.origin)
            if bottom <= threshold:
                if top > q.peak or (require_gap and not ctx.overlap):
                    q = None
                else:
                    q.pull, q.extreme = i, bottom
            else:
                q.peak = max(q.peak, top)
        else:
            q.extreme = min(q.extreme, bottom)
            if prev <= q.peak < close:
                q.second = i
    return trades
