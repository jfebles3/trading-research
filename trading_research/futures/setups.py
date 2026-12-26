"""Price setups for Nasdaq micro futures, found bar by bar using only what was known at each close.

A detector returns the first setup of a session or None. It never looks past the bar it signals on, and the
trade starts at the next open. Every setup here is an untested idea until the lab says otherwise.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import namedtuple
from dataclasses import dataclass
from functools import lru_cache
from statistics import median

from . import history

# unit: median day range of the last 20 sessions, in ticks. Levels are ticks, or None when unknown.
Context = namedtuple("Context", "unit length jump drift prior_high prior_low prior_close night_high night_low")
QUIET = 30  # no new setups in the last 30 minutes
OPENING = 15
FAMILIES = {"continuation": "Continuation", "ict": "ICT setups", "session": "Session setups"}


@dataclass(frozen=True)
class Setup:
    at: int  # index of the bar whose close confirms it
    side: int
    stop_ticks: int
    title: str
    marks: tuple  # (kind, label, first bar, last bar, low, high) for the chart


Candle = namedtuple("Candle", "open_ticks high_ticks low_ticks close_ticks")


class View(list):
    """One session's candles, plus finished patterns remembered so they are not searched for again on every bar.

    Remembered lists cover the whole session, so readers must cut them at the bar they stand on.
    """

    def __init__(self, bars, side=1):
        super().__init__(Candle(b.open_ticks, b.high_ticks, b.low_ticks, b.close_ticks) if side > 0 else
                         Candle(-b.open_ticks, -b.low_ticks, -b.high_ticks, -b.close_ticks) for b in bars)
        self.memo = {}

    def keep(self, key, make):
        if key not in self.memo:
            self.memo[key] = make()
        return self.memo[key]


def _swings(bars, width):
    highs, lows = [], []
    for j in range(width, len(bars) - width):
        around = bars[j - width:j + width + 1]
        if bars[j].high_ticks > bars[j - 1].high_ticks and bars[j].high_ticks == max(b.high_ticks for b in around):
            highs.append((j, bars[j].high_ticks))
        if bars[j].low_ticks < bars[j - 1].low_ticks and bars[j].low_ticks == min(b.low_ticks for b in around):
            lows.append((j, bars[j].low_ticks))
    return highs, lows


def swings(bars, end, width):
    """Swing highs and lows as (index, price) that bars[:end] already confirm."""
    highs, lows = bars.keep(("swings", width), lambda: _swings(bars, width))
    return highs[:bisect_left(highs, (end - width,))], lows[:bisect_left(lows, (end - width,))]


_seen = (None, 0, None)


def _views(bars):
    """The session and the same session upside down, so every detector is written once, for longs."""
    global _seen
    last, size, made = _seen
    if last is not bars or size != len(bars):
        made = View(bars), View(bars, -1)
        _seen = bars, len(bars), made
    return made


def _flip_context(c):
    neg = lambda v: None if v is None else -v
    return c._replace(jump=neg(c.jump), drift=neg(c.drift), prior_high=neg(c.prior_low), prior_low=neg(c.prior_high),
                      prior_close=neg(c.prior_close), night_high=neg(c.night_low), night_low=neg(c.night_high))


def _gaps(bars, first, i, size):
    """Up gaps that finished forming from bar first to bar i: bar k's low sits above bar k-2's high."""
    return [(k, bars[k - 2].high_ticks, bars[k].low_ticks) for k in range(max(2, first), i + 1)
            if bars[k].low_ticks - bars[k - 2].high_ticks >= size]


def _down_gaps(bars, first, i, size):
    return [(k, bars[k].high_ticks, bars[k - 2].low_ticks) for k in range(max(2, first), i + 1)
            if bars[k - 2].low_ticks - bars[k].high_ticks >= size]


def _swept(bars, i, c, scale):
    """Bar i closes back above a low that this bar or the two before it pushed under."""
    first = max(0, i - 2)
    low = min(b.low_ticks for b in bars[first:i + 1])
    levels = [("Yesterday's low", 0, c.prior_low), ("Overnight low", 0, c.night_low)]
    levels += [("Low", j, p) for j, p in swings(bars, first, 5)[1][-4:]]
    if first > OPENING:
        levels.append(("Opening range low", 0, min(b.low_ticks for b in bars[:OPENING])))
    for name, j, price in levels:
        if price is None or low >= price - .01 * scale * c.unit or bars[i].close_ticks <= price:
            continue
        if min((b.low_ticks for b in bars[j + 1:first]), default=price) < price or (i and bars[i - 1].close_ticks > price):
            continue  # already taken out earlier, or this is not the reclaiming bar
        at = min(range(first, i + 1), key=lambda k: bars[k].low_ticks)
        return name, j, price, at, low
    return None


# Each detector below looks for a long. It returns (low that proves it wrong, marks) if bar i confirms it.

def _impulse(bars, i, c, scale, reach):
    if i < 5:
        return None
    move = bars[i].close_ticks - bars[i - 4].open_ticks
    if move < .1 * scale * c.unit:
        return None
    return bars[i].close_ticks - .1 * c.unit, [("zone", "Strong move", i - 4, i, bars[i - 4].open_ticks, bars[i].close_ticks)]


def _pullback(bars, i, c, scale, reach):
    for top in range(max(5, i - round(10 * reach)), i - 1):
        start, peak = bars[top - 4].open_ticks, bars[top].close_ticks
        if peak - start < .1 * scale * c.unit:
            continue
        low = min(b.low_ticks for b in bars[top + 1:i + 1])
        depth = (peak - low) / (peak - start)
        if .25 <= depth <= .6 and bars[i].close_ticks > bars[i - 1].high_ticks and bars[i - 1].close_ticks < peak:
            return low, [("zone", "Strong move", top - 4, top, start, peak), ("point", "Pullback", top + 1, i, low, low)]
    return None


def _structure(bars, i, c, scale, reach):
    highs, lows = swings(bars, i, 3)
    if len(highs) < 2 or not lows or highs[-1][1] >= highs[-2][1] or i - highs[-1][0] > 60 * reach:
        return None
    level = highs[-1][1]
    if bars[i].close_ticks <= level + .01 * scale * c.unit or max(b.close_ticks for b in bars[highs[-1][0] + 1:i]) > level:
        return None
    return lows[-1][1], [("line", "Last high broken", highs[-1][0], i, level, level), ("point", "Last low", lows[-1][0], lows[-1][0], lows[-1][1], lows[-1][1])]


def _sweep(bars, i, c, scale, reach):
    hit = _swept(bars, i, c, scale)
    if not hit:
        return None
    name, j, price, at, low = hit
    return low, [("line", name, j, i, price, price), ("point", "Sweep", at, at, low, low)]


def _sweep_gap(bars, i, c, scale, reach):
    for s in range(i, max(2, i - round(20 * reach)) - 1, -1):
        hit = bars.keep(("swept", s, scale, c), lambda: _swept(bars, s, c, scale))
        if not hit:
            continue
        name, j, price, at, low = hit
        if min(b.low_ticks for b in bars[at:i + 1]) < low:
            return None
        for k, bottom, top in reversed(_down_gaps(bars, at - 25, s, .015 * scale * c.unit)):
            # Closing above a down gap turns it into support. It must be the first close above it.
            if bars[i].close_ticks > top and i > k and max(b.close_ticks for b in bars[k:i]) <= top:
                return low, [("line", name, j, s, price, price), ("point", "Sweep", at, at, low, low),
                             ("zone", "Gap", k - 2, i, bottom, top)]
        return None
    return None


def _gap_return(bars, i, c, scale, reach):
    for k, bottom, top in reversed(_gaps(bars, i - int(30 * reach), i - 1, .02 * scale * c.unit)):
        body = bars[k - 1].close_ticks - bars[k - 1].open_ticks
        if body < .05 * scale * c.unit or min((b.low_ticks for b in bars[k + 1:i]), default=top + 1) <= top:
            continue
        if bars[i].low_ticks <= top and bars[i].close_ticks >= (top + bottom) / 2:
            return min(bottom, bars[i].low_ticks), [("zone", "Gap", k - 2, i, bottom, top)]
    return None


def _blocks(bars, c, scale):
    """Last down candles before a strong push to a new high, as (index, low, high). Each is known 5 bars later."""
    out = []
    for k in range(6, len(bars) - 5):
        if bars[k].close_ticks >= bars[k].open_ticks:
            continue
        bottom, top, after = bars[k].low_ticks, bars[k].high_ticks, bars[k + 1:k + 6]
        push = max(b.close_ticks for b in after)
        before = swings(bars, k + 1, 3)[0]
        if push - top >= .1 * scale * c.unit and before and push > before[-1][1] and min(b.low_ticks for b in after) >= bottom:
            out.append((k, bottom, top))
    return out


def _order_block(bars, i, c, scale, reach):
    for k, bottom, top in reversed(bars.keep(("blocks", scale, c), lambda: _blocks(bars, c, scale))):
        if k > i - 6:
            continue
        if k <= i - round(60 * reach):
            return None
        if min((b.low_ticks for b in bars[k + 6:i]), default=top + 1) <= top:
            continue
        if bars[i].low_ticks <= top and bars[i].close_ticks >= bottom:
            return min(bottom, bars[i].low_ticks), [("zone", "Order block", k, i, bottom, top)]
        return None
    return None


def _opening_range(bars):
    return min(b.low_ticks for b in bars[:OPENING]), max(b.high_ticks for b in bars[:OPENING])


def _opening_break(bars, i, c, scale, reach):
    if i < OPENING or i > 120 * reach:
        return None
    low, high = _opening_range(bars)
    if bars[i].close_ticks <= high + .01 * scale * c.unit or bars[i - 1].close_ticks > high + .01 * scale * c.unit:
        return None
    return low, [("zone", "Opening range", 0, OPENING - 1, low, high)]


def _failed_break(bars, i, c, scale, reach):
    """Long version: price closes under the opening range, then closes back inside."""
    if i <= OPENING:
        return None
    low, high = _opening_range(bars)
    if bars[i].close_ticks <= low or bars[i - 1].close_ticks >= low:
        return None
    first = i - 1
    while first > OPENING and bars[first - 1].close_ticks < low:
        first -= 1
    worst = min(b.low_ticks for b in bars[first:i + 1])
    if i - first > 15 * reach or low - worst < .02 * scale * c.unit:
        return None
    return worst, [("zone", "Opening range", 0, OPENING - 1, low, high), ("point", "Failed break", first, i, worst, worst)]


def _night_break(bars, i, c, scale, reach):
    level = c.night_high
    if level is None or i < 1 or i > 180 * reach:
        return None
    edge = level + .01 * scale * c.unit
    if bars[i].close_ticks <= edge or bars[i - 1].close_ticks > edge or bars[0].open_ticks > level:
        return None
    return bars[i].close_ticks - .1 * c.unit, [("line", "Overnight high", 0, i, level, level)]


def _night_reject(bars, i, c, scale, reach):
    """Long version: price dips under the overnight low, then closes back above."""
    level = c.night_low
    if level is None or i < 1 or i > 180 * reach or bars[0].open_ticks < level:
        return None
    low = min(b.low_ticks for b in bars[:i + 1])
    if low >= level - .01 * scale * c.unit or bars[i].close_ticks <= level or bars[i - 1].close_ticks > level:
        return None
    return low, [("line", "Overnight low", 0, i, level, level), ("point", "Rejected", i, i, low, low)]


def _gap_fill(bars, i, c, scale, reach):
    """Long version: opened well below yesterday's close and the first minutes push back up."""
    if c.prior_close is None or c.jump is None or i != round(5 * reach) - 1 or c.jump > -.15 * scale * c.unit:
        return None
    if bars[i].close_ticks <= bars[0].open_ticks:
        return None
    return min(b.low_ticks for b in bars[:i + 1]), [("line", "Yesterday's close", 0, i, c.prior_close, c.prior_close)]


def _gap_go(bars, i, c, scale, reach):
    if c.prior_close is None or c.jump is None or i != round(5 * reach) - 1 or c.jump < .15 * scale * c.unit:
        return None
    if bars[i].close_ticks <= bars[0].open_ticks:
        return None
    return min(b.low_ticks for b in bars[:i + 1]), [("line", "Yesterday's close", 0, i, c.prior_close, c.prior_close)]


# key: (family, name, plain-English rule, detector, target sizes to test as multiples of the risk)
SETUPS = {
    "odds": ("continuation", "Continuation odds", "After a strong move, trade only when a model says the odds of it continuing beat the costs.", _impulse, (1.0, 2.0)),
    "pullback": ("continuation", "Pullback", "Strong move, small pullback, then join the move.", _pullback, (1.0, 2.0)),
    "structure": ("continuation", "Market structure shift", "A run of lower highs ends when price closes above the last one.", _structure, (1.0, 2.0)),
    "sweep_gap": ("ict", "Sweep then gap", "Price sweeps a key low, then closes back through a gap.", _sweep_gap, (1.0, 2.0)),
    "sweep": ("ict", "Sweep alone", "Price sweeps a key low and closes back above it.", _sweep, (1.0, 2.0)),
    "gap": ("ict", "Fair value gap", "Price returns to a gap left by a strong bar and holds.", _gap_return, (1.0, 2.0)),
    "block": ("ict", "Order block", "Price returns to the last down candle before a strong push up.", _order_block, (1.0, 2.0)),
    "opening": ("session", "Opening range breakout", "Close outside the first 15 minutes' range.", _opening_break, (0.5, 1.0)),
    "failed": ("session", "Failed breakout", "Opening range breaks, then price closes back inside.", _failed_break, (1.0, 2.0)),
    "night_break": ("session", "Overnight breakout", "Close beyond the overnight high or low.", _night_break, (1.0, 2.0)),
    "night_reject": ("session", "Overnight rejection", "Pokes past the overnight high or low and closes back.", _night_reject, (1.0, 2.0)),
    "gap_fill": ("session", "Opening gap fill", "Opens away from yesterday's close and turns back toward it.", _gap_fill, (1.0, 2.0)),
    "gap_go": ("session", "Opening gap run", "Opens away from yesterday's close and keeps going.", _gap_go, (1.0, 2.0)),
}


def find(key, bars, context, *, scale=1.0, reach=1.0, accept=None, start=0):
    """First setup of the session, or None. scale and reach nudge its size and time limits to probe nearby settings.

    accept(side, i) can turn down a candidate, using only bars up to i. start skips bars already searched.
    """
    detector, name = SETUPS[key][3], SETUPS[key][1]
    up, down = _views(bars)
    views = ((1, up, context), (-1, down, _flip_context(context)))
    for i in range(start, min(len(bars), context.length - QUIET)):
        for side, view, c in views:
            hit = detector(view, i, c, scale, reach)
            if not hit or (accept and not accept(side, i)):
                continue
            wrong, marks = hit
            distance = max(round(.03 * c.unit), round(view[i].close_ticks - wrong) + 2, 1)
            if side < 0:
                marks = [(kind, _mirror(label), a, b, -hi, -lo) for kind, label, a, b, lo, hi in marks]
            return Setup(i, side, distance, f"{'Long' if side > 0 else 'Short'}, {name[0].lower() + name[1:]}", tuple(marks))
    return None


def _mirror(label):
    swap = {"low": "high", "high": "low", "Low": "High", "High": "Low"}
    return " ".join(swap.get(word, word) for word in label.split())


@lru_cache(maxsize=2)
def market(root="MNQ", directory=history.DIRECTORY):
    """(sessions, contexts) from the development history. Refuses protected days."""
    import numpy as np
    from .study import WARMUP
    days, _ = history.load(root, directory)
    if days[-1].date >= history.PROTECTED:
        raise ValueError("Protected day refused")
    stamp, _, _, high, low, _ = history._arrays(root, directory, history._ready(root, directory))
    tick = history.TICKS[history.SOURCES[root]]
    spans = [max(b.high_ticks for b in d.bars) - min(b.low_ticks for b in d.bars) for d in days]
    out = []
    for i in range(WARMUP, len(days)):
        bars, before = days[i].bars, days[i - 1].bars
        joined = bars[0].symbol == before[0].symbol  # a contract change is never read as a price move
        lo, hi = np.searchsorted(stamp, [int((before[-1].at.timestamp() + 60) * 1e9), int(bars[0].at.timestamp() * 1e9)])
        night = joined and hi > lo and (days[i].date - days[i - 1].date).days <= 4
        steps = [b.bars[-1].close_ticks - b.bars[0].open_ticks for b in days[i - WARMUP:i]]
        out.append(Context(median(spans[i - WARMUP:i]), len(bars),
                           bars[0].open_ticks - before[-1].close_ticks if joined else None, sum(steps),
                           max(b.high_ticks for b in before) if joined else None,
                           min(b.low_ticks for b in before) if joined else None,
                           before[-1].close_ticks if joined else None,
                           int(high[lo:hi].max() // tick) if night else None, int(low[lo:hi].min() // tick) if night else None))
    return days[WARMUP:], out
