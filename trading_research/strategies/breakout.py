"""Buy above the highest close of the prior `entry` sessions. Sell below the lowest of the prior `exit`."""


def warmup(entry, exit):
    return max(entry, exit)


def signals(close, spy, entry, exit):
    return close > close.rolling(entry).max().shift(1), close < close.rolling(exit).min().shift(1)
