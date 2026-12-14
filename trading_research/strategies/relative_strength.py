"""A crossover buy that also needs a stronger return than SPY over `period` sessions.

Self-contained on purpose: a trial fingerprints only the strategy files it uses.
"""


def warmup(fast, slow, period):
    if fast >= slow:
        raise ValueError("relative strength needs fast < slow")
    return max(slow, period)


def signals(close, spy, fast, slow, period):
    spread = close.rolling(fast).mean() - close.rolling(slow).mean()
    buy = (spread > 0) & (spread.shift() <= 0) & close.pct_change(period).gt(spy.pct_change(period), axis=0)
    return buy, (spread < 0) & (spread.shift() >= 0)
