RULES = ("Crossover", "Relative strength", "Breakout")


def signals(close, plan, rule):
    """Return event masks at the close. SPY supplies the benchmark only."""
    c = close.drop(columns="SPY")
    if rule == "Breakout":
        buy = c > c.rolling(plan.breakout).max().shift(1)
        sell = c < c.rolling(plan.exit_days).min().shift(1)
    elif rule in ("Crossover", "Relative strength"):
        spread = c.rolling(plan.fast).mean() - c.rolling(plan.slow).mean()
        buy = (spread > 0) & (spread.shift() <= 0)
        sell = (spread < 0) & (spread.shift() >= 0)
        if rule == "Relative strength":
            buy &= c.pct_change(plan.relative_period).gt(close.SPY.pct_change(plan.relative_period), axis=0)
    else:
        raise ValueError("Unknown rule")
    return buy, sell
