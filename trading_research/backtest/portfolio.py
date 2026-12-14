"""Equal-allocation portfolio replay: the [paper] strategies split one budget, each in its own sub-account."""
from dataclasses import replace

import pandas as pd

from trading_research.backtest.research import metrics, replay


def equal(raw, plan, names, start=None):
    """Sum of each strategy's replay on budget / N. Starts once every strategy has warmed up."""
    if not names:
        raise ValueError("List at least one strategy under [paper] strategies in config.toml.")
    dates = raw.date.drop_duplicates().sort_values()
    start = start or dates.iloc[min(plan.warmup, len(dates) - 1)]
    share = replace(plan, starting_cash=plan.starting_cash / len(names))
    # shortcut: no portfolio-wide drawdown pause here (the paper runner applies one), add it if results diverge
    curves = {name: replay(raw, name, start, share)[1] for name in names}
    equity = sum(c.equity for c in curves.values())
    spy = next(iter(curves.values())).spy * len(names)
    rows = [dict(rule="Equal portfolio", **metrics(equity, plan.starting_cash)),
            dict(rule="SPY", **metrics(spy, plan.starting_cash))]
    curve = pd.DataFrame({"Equal portfolio": equity, "SPY": spy, **{n: c.equity for n, c in curves.items()}})
    return pd.DataFrame(rows), curve
