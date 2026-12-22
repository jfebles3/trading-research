"""Bounded synthetic research feed and signal catalogue. All times and prices invented."""
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from random import Random

from .contracts import contract
from .qualification import opening_range_targets, qualify_csv
from .workspace import MINUTE, Session

ROOTS = ("MNQ", "MGC")
CALIBRATION, DEVELOPMENT, FINAL, FORWARD = 12, 81, 10, 10
TOTAL = CALIBRATION + DEVELOPMENT + FINAL + FORWARD


@dataclass(frozen=True)
class Idea:
    direction: str
    minutes: int
    stop: int
    mode: str
    reward: int = 2

    @property
    def name(self):
        return f"{self.direction} · {self.minutes}m · {self.stop}t · {self.mode} · {self.reward}R"


def catalogue():
    # A local classifier proposes follow/fade by opening volatility. Include both
    # deterministic alternatives so learning can lose to a simple baseline.
    ideas = []
    for direction in ("Breakout", "Reversal", "Learned"):
        for minutes in (4, 5, 6):
            for stop in (8, 10, 12):
                ideas.append(Idea(direction, minutes, stop, "fixed"))
            for mode in ("volatility", "structure", "trailing", "breakeven"):
                ideas.append(Idea(direction, minutes, 10, mode))
            for reward in (1, 3):
                ideas.append(Idea(direction, minutes, 10, "fixed", reward))
    return {idea.name: idea for idea in ideas}


def window_for(root, index):
    """Illustrative session table only. No exchange or broker calendar is implied."""
    if root not in ROOTS or not 0 <= index < TOTAL:
        raise ValueError("Unknown fixture session")
    # Use two expiries, never price a return across the roll.
    rolled = index >= 55
    symbol = (("MNQM27" if rolled else "MNQH27") if root == "MNQ"
              else ("MGCM27" if rolled else "MGCG27"))
    start = datetime(2026, 11, 2, 14, 30, tzinfo=UTC) + timedelta(days=index + 2 * (index // 5))
    cutoff = start + 24 * MINUTE
    # Synthetic restrictions only. No inference about real product calendars.
    stop = datetime(2027, 1, 29, tzinfo=UTC) if not rolled else datetime(2027, 5, 1, tzinfo=UTC)
    window = Session(symbol, start, cutoff, start - MINUTE, stop, stop - timedelta(days=5))
    window.validate()
    return window


def session(root, index, batch):
    """Return one independently reproducible, qualified session in a toy calendar."""
    window = window_for(root, index)
    symbol, start, cutoff = window.symbol, window.start, window.cutoff
    rng = Random(f"micro-v1/{batch}/{root}/{index}")
    spec = contract(symbol)
    rolled = index >= 55
    price = (80000 if root == "MNQ" else 30000) + 500 * rolled + rng.randint(-120, 120)
    sign = rng.choice((-1, 1))
    # Purposefully contrasting regimes exercise acceptance and rejection paths.
    trend = sign if root == "MNQ" else rng.choice((-1, 0, 1))
    rows = ["timestamp,symbol,open,high,low,close,volume"]
    for i in range(25):
        drift = 0 if i < 5 else (sign * 7 if i == 5 else trend * 3)
        close = price + rng.randint(-3, 3) + drift
        ticks = (price, max(price, close) + 1, min(price, close) - 1, close)
        prices = ",".join(str(Decimal(p) / spec.price_scale) for p in ticks)
        rows.append(f"{(start + i * MINUTE).isoformat()},{symbol},{prices},{rng.randint(10, 200)}")
        price = close
    result = qualify_csv("\n".join(rows).encode(), symbol=symbol, start=start, cutoff=cutoff,
                         protected_from=cutoff + MINUTE, source="synthetic-only", revision=f"micro-v1/{batch}")
    if not result.accepted:
        raise ValueError(result.quarantine_reason)
    return result


def forward_sample(root, index, batch):
    """Reject stale, out-of-order or revised samples before a simulated forward decision."""
    if index < CALIBRATION + DEVELOPMENT + FINAL:
        raise ValueError("Forward session overlaps earlier evidence")
    window = window_for(root, index)
    sample = session(root, index, batch)
    if (not sample.accepted or not sample.bars or sample.provenance["source"] != "synthetic-only"
            or sample.provenance["revision"] != f"micro-v1/{batch}"
            or sample.bars[-1].at != window.cutoff):
        raise ValueError("Incomplete or unapproved forward sample")
    for i, bar in enumerate(sample.bars):
        if bar.symbol != window.symbol or bar.at != window.start + i * MINUTE:
            raise ValueError("Stale or inconsistent forward bar")
    return sample


def regime(bars, minutes):
    opening = bars[:minutes]
    width = max(b.high_ticks for b in opening) - min(b.low_ticks for b in opening)
    return "wide" if width >= 10 else "narrow"


def learn(calibration):
    """Fit a two-leaf direction classifier only on the separate calibration prefix."""
    votes = {}
    for minutes in (4, 5, 6):
        for sample in calibration:
            bars = sample.bars
            signals = opening_range_targets(bars, minutes)
            i = next((i for i, value in enumerate(signals[:-2]) if value), None)
            if i is None:
                continue
            label = signals[i] * (bars[-1].open_ticks - bars[i + 1].open_ticks)
            key = f"{minutes}/{regime(bars, minutes)}"
            votes[key] = votes.get(key, 0) + (label > 0) - (label < 0)
    return {key: 1 if value >= 0 else -1 for key, value in votes.items()}


def targets(idea, bars, model):
    raw = opening_range_targets(bars, idea.minutes)
    if idea.direction == "Learned":
        side = model.get(f"{idea.minutes}/{regime(bars, idea.minutes)}", 0)
    else:
        side = 1 if idea.direction == "Breakout" else -1
    return [side * signal for signal in raw]
