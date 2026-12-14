"""Buy when the fast moving average crosses above the slow one. Sell when it crosses back below."""


def warmup(fast, slow):
    if fast >= slow:
        raise ValueError("crossover needs fast < slow")
    return slow


def signals(close, spy, fast, slow):
    spread = close.rolling(fast).mean() - close.rolling(slow).mean()
    return (spread > 0) & (spread.shift() <= 0), (spread < 0) & (spread.shift() >= 0)
