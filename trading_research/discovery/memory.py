"""Rebuild research feedback from the local journal. No broker, model or network calls."""
import ast
from collections import Counter, defaultdict
from functools import lru_cache
import math
from zipfile import BadZipFile

import numpy as np
import pandas as pd

from trading_research import data
from trading_research.strategies import formula


QUESTIONS = {
    "Held-out years": "Does a different signal work across both rising and falling markets without tuning to the held-out period?",
    "Without best stock": "Can a signal avoid relying on one asset when the other holdings move together?",
    "20bp costs": "Would fewer position changes preserve the signal after higher costs?",
    "One more day of delay": "Does the signal persist for more than one trading session?",
    "Conservative drawdown": "Can a volatility filter reduce exposure during turbulent sessions?",
    "Settings sweep": "Does the mechanism survive small changes in its lookback window?",
    "Separate trades": "Can the signal produce more independent opportunities without excessive turnover?",
    "Training length": "Can a shorter warmup leave enough training history for evaluation?",
    "Training years": "What observable price behavior could justify taking risk instead of holding SPY?",
    "Other group": "Does the same mechanism apply to a different set of assets?",
}


def public(log):
    # Locked evaluations copy all the original checks. Exclude the entire copy before aggregating.
    return [e for e in log if e.get("spec") and e.get("group")
            and e.get("verdict") in ("Failed", "Fragile", "Robust")
            and not any(c["check"] == "Locked years" for c in e["checks"])]


def family(spec):
    kind = spec["type"]
    if kind == "formula":
        calls = {n.func.id for tree in formula.parse(spec["formula"]) for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        if "std" in calls:
            return "Volatility"
        if calls & {"highest", "lowest"}:
            return "Price extremes"
        if "change" in calls:
            return "Price changes"
        if calls & {"mean", "ema"}:
            return "Moving averages"
        return "Other formulas"
    for label, tokens in (
        ("Calendar", ("season", "turn_of_month", "halloween")),
        ("Reversal", ("pullback", "reversal", "double_seven")),
        ("Volatility", ("vol_", "beta", "correlation", "skewness")),
        ("Momentum", ("momentum", "relative_strength", "acceleration", "frog_in_pan")),
        ("Trend", ("trend", "crossover", "breakout", "high_", "sma_", "clenow")),
    ):
        if any(token in kind for token in tokens):
            return label
    return "Other rules"


def structure(spec):
    """Ignore numeric values and period names while preserving operators, inputs and direction."""
    if spec["type"] != "formula":
        return spec["type"]

    class Mask(ast.NodeTransformer):
        def visit_Name(self, node):
            return ast.Constant(0) if type(spec.get(node.id)) is int else node

        def visit_Constant(self, node):
            return ast.Constant(0)

    return tuple(ast.dump(Mask().visit(t)) for t in formula.parse(spec["formula"]))


def summarize(entries):
    failed, tested = Counter(), Counter()
    families = defaultdict(Counter)
    for e in entries:
        bucket = families[family(e["spec"])]
        bucket["attempts"] += 1
        bucket[e["verdict"]] += 1
        for c in e["checks"]:
            check = c["check"]
            tested[check] += 1
            if not c["passed"]:
                failed[check] += 1
            if check == "Held-out years":
                bucket["tested"] += 1
                bucket["passed"] += int(c["passed"])
    checks = [dict(check=k, failed=failed[k], tested=tested[k])
              for k in sorted(tested, key=lambda k: (-failed[k], k))]
    groups = [dict(family=k, attempts=v["attempts"], held_passes=v["passed"], held_tests=v["tested"],
                   robust=v["Robust"], fragile=v["Fragile"])
              for k, v in sorted(families.items(), key=lambda item: (-item[1]["attempts"], item[0]))]
    questions = [dict(check=c["check"], question=QUESTIONS[c["check"]]) for c in checks
                 if c["failed"] and c["check"] in QUESTIONS][:3]
    return dict(attempts=len(entries), checks=checks, families=groups, questions=questions)


def regimes(panel, cutoff):
    """Descriptive training sample only. Classify each return by the previous close."""
    train = panel.loc[panel.date < pd.Timestamp(cutoff)]
    prices = train.pivot(index="date", columns="symbol", values="close").sort_index().dropna()
    returns = prices.pct_change(fill_method=None)
    trend = (prices.SPY / prices.SPY.rolling(200).mean()).shift()
    vol = returns.SPY.rolling(21).std().shift() * math.sqrt(252)
    rows = []
    for rising in (True, False):
        for high in (True, False):
            mask = trend.notna() & vol.notna() & ((trend >= 1) == rising) & ((vol >= .20) == high)
            sample = returns.loc[mask].drop(columns="SPY")
            if len(sample) < 21:
                continue
            corr = sample.corr().to_numpy()
            pairs = corr[np.triu_indices(len(corr), 1)]
            pairs = pairs[np.isfinite(pairs)]
            rows.append(dict(spy_vs_200d="At or above" if rising else "Below",
                             volatility="High" if high else "Low", sessions=len(sample),
                             mean_correlation=round(float(pairs.mean()), 3) if len(pairs) else None))
    return rows


@lru_cache(maxsize=4)
def _market(folder, modified, symbols, cutoff):
    return regimes(data.source(folder, "history", list(symbols)), cutoff)


def build(cfg, group, entries):
    local = [e for e in entries if e["group"] == group]
    cutoff = cfg["study"]["holdout_start"]
    try:
        stamp = data.cache_path(data.DATA).stat().st_mtime_ns
        market = _market(data.DATA, stamp, tuple(cfg["groups"][group]), cutoff)
    except (OSError, BadZipFile, ValueError, KeyError, pd.errors.ParserError):
        market = []
    return dict(group=group, before=cutoff, market=market, current=summarize(local), all=summarize(entries))
