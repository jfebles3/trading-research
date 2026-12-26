"""Descriptive, past-only diagnostics for completed lab trade logs. No selection or orders."""
from collections import defaultdict


def score(log, bucket):
    """Compare target-first probability forecasts on the same trades, one session at a time.

    A lab idea can enter only once per day. Shrink sparse groups toward the running
    base rate with 20 pseudo-observations. Never fit that weight on observed returns.
    """
    groups = defaultdict(lambda: [0, 0])
    hits = evaluated = 0
    base_error = group_error = 0.0
    previous = None
    for n, (date, side, minute, _, _, reason) in enumerate(log):
        if previous is not None and date <= previous:
            raise ValueError("Expected one trade per session in chronological order.")
        previous = date
        group = groups[bucket(minute), side]
        base = (hits + 1) / (n + 2)
        conditional = (group[0] + 20 * base) / (group[1] + 20)
        target = int(reason == "target")
        if n >= 20:
            evaluated += 1
            base_error += (base - target) ** 2
            group_error += (conditional - target) ** 2
        group[0] += target
        group[1] += 1
        hits += target
    return dict(n=evaluated, baseline=base_error / evaluated if evaluated else None,
                conditional=group_error / evaluated if evaluated else None)
