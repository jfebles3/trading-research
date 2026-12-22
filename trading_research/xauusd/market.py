"""All bars are stamped at open. Context becomes available at close."""
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, UTC
from math import isfinite

M5 = timedelta(minutes=5)
H4 = timedelta(hours=4)


@dataclass(frozen=True, slots=True)
class Bar:
    time: datetime
    open: float
    high: float
    low: float
    close: float


def load(path):
    rows, holes = [], []
    with open(path, encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames or []
        required = {"timestamp", "open", "high", "low", "close"}
        if not required.issubset(fields) or len(set(fields)) != len(fields):
            raise ValueError("Require unique columns timestamp,open,high,low,close")
        for i, row in enumerate(reader, 2):
            try:
                t = datetime.fromisoformat(row["timestamp"])
                if t.utcoffset() != timedelta(0) or t.minute % 5 or t.second or t.microsecond:
                    raise ValueError("expected UTC five-minute grid with Z or +00:00")
                o, h, l, c = (float(row[k]) for k in ("open", "high", "low", "close"))
                if not (0 < l <= min(o, c) <= max(o, c) <= h and isfinite(h)
                        and isfinite(c) and isfinite(o)):
                    raise ValueError("invalid OHLC")
                if rows:
                    delta = t - rows[-1].time
                    if delta <= timedelta(0):
                        raise ValueError("duplicate or unordered time")
                    if delta > M5:
                        holes.append((rows[-1].time + M5, t, delta // M5 - 1))
                rows.append(Bar(t, o, h, l, c))
            except (ValueError, TypeError) as exc:
                raise ValueError(f"CSV row {i}: {exc}") from exc
    if len(rows) < 5:
        raise ValueError("Need at least five rows for chronological splits")
    return rows, holes


def aggregate(window):
    if len(window) != 48 or window[-1].time - window[0].time != H4 - M5:
        return None
    a = window[0]
    if a.time.hour % 4 or a.time.minute:
        return None
    return Bar(a.time, a.open, max(b.high for b in window),
               min(b.low for b in window), window[-1].close)


@dataclass(slots=True)
class Gap:
    created: datetime
    side: int
    lower: float
    upper: float
    filled: datetime | None = None


@dataclass(frozen=True, slots=True)
class Context:
    bias: int
    high: float | None
    low: float | None
    overlap: bool


def analyze(bars, width=2):
    frames, events, gaps, active = [], [], [], []
    small, large = [], []
    levels = {M5: {1: [], -1: []}, H4: {1: [], -1: []}}

    def update(b, step, window):
        if window and b.time != window[-1].time + step:
            window.clear()
        window.append(b)
        n = 2 * width + 1
        del window[:-max(n, 3)]
        if len(window) < n:
            return
        mid = window[-width-1]
        for side, key in ((1, "high"), (-1, "low")):
            price = getattr(mid, key)
            if all(side * (price - getattr(x, key)) > 0
                   for x in window[-n:] if x is not mid):
                events.append((step // M5 * 5, key, mid.time, b.time + step, price))
                history = levels[step][side]
                history.append(price)
                del history[:-2]

    for i, b in enumerate(bars):
        end = b.time + M5
        if i and b.time != bars[i-1].time + M5:
            levels[M5] = {1: [], -1: []}
        for g in active:
            if (b.low <= g.lower if g.side == 1 else b.high >= g.upper):
                g.filled = end
        active = [g for g in active if not g.filled]
        if end.hour % 4 == end.minute == 0 and i >= 47:
            four = aggregate(bars[i-47:i+1])
            if four:
                update(four, H4, large)
                if len(large) >= 3:
                    first = large[-3]
                    if four.low > first.high or four.high < first.low:
                        gap = (Gap(end, 1, first.high, four.low) if four.low > first.high
                               else Gap(end, -1, four.high, first.low))
                        gaps.append(gap)
                        active.append(gap)
        bias = next((s for s in (1, -1) if all(
            len(v) == 2 and s * (v[1] - v[0]) > 0 for v in levels[H4].values()
        )), 0)
        overlap = any(g.side == bias and g.created < end and
                      b.low <= g.upper and b.high >= g.lower for g in active)
        high, low = (levels[M5][s] for s in (1, -1))
        frames.append(Context(bias, high[-1] if high else None,
                              low[-1] if low else None, overlap))
        update(b, M5, small)
    return frames, events, gaps


def demo(path):
    """Synthetic mirrored staircases with an explicit two-break sequence."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["timestamp", "open", "high", "low", "close", "source"])
        t = datetime(2024, 1, 1, tzinfo=UTC)
        for cycle in range(10):
            sign = (-1) ** cycle
            for j, level in enumerate([0, 2, 10, 4, -4, 1, 6, 16, 10, 2, 8, 12, 12]):
                if cycle % 3 == 2 and j == 9:
                    level = 1  # Fully fill the older gap before this setup.
                sequence = [level] * 48
                if j == 12:
                    sequence = [12, 13, 15, 13, 11, 9, 11, 13, 16, 17, 12, 14,
                                18, 18, 20, 36] + [36] * 32
                    if cycle % 3 == 2:
                        sequence[10] = 12.5
                    if cycle % 3 == 1:
                        sequence[14:] = [10] * 34
                if j < 12:
                    sequence[20] += .1
                    sequence[25] -= .1
                for value in sequence:
                    p = 3000 + sign * value
                    writer.writerow([t.isoformat(), p, p+.25, p-.25, p, "SYNTHETIC"])
                    t += M5
