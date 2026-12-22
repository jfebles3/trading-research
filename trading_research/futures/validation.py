"""Offline walk-forward and path stress statistics for daily net cents.

Sharpe values are daily and unannualized. DSR uses the Bailey–López de Prado
zero-skill expected-maximum benchmark, scaled by the sample standard deviation
of finite supplied strategy trial scores. The nominal count of all candidates
is treated as the number of independent trials. Return skewness and Pearson
kurtosis are used in the PSR variance adjustment. Strategy variants are often
correlated, so this nominal-trial DSR can overstate the selection penalty or
confidence; fewer than two finite scores or zero trial-score spread yields null.
"""

from __future__ import annotations

import math
import random
from statistics import NormalDist, median
from typing import Sequence

_EULER = 0.5772156649015329


def _integer(value: object, label: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{label} must be an integer at least {minimum}")
    return value


def _sharpe(values: Sequence[int]) -> float | None:
    if len(values) < 2:
        return None
    # Scaling first avoids overflow when callers provide large integer cents.
    scale = max(abs(x) for x in values)
    if scale == 0:
        return None
    xs = [x / scale for x in values]
    avg = math.fsum(xs) / len(xs)
    var = math.fsum((x - avg) ** 2 for x in xs) / (len(xs) - 1)
    if var <= 0 or not math.isfinite(var):
        return None
    result = avg / math.sqrt(var)
    return result if math.isfinite(result) else None


def _moments(values: Sequence[int]) -> tuple[float, float] | None:
    if len(values) < 3:
        return None
    scale = max(abs(x) for x in values)
    if scale == 0:
        return None
    xs = [x / scale for x in values]
    avg = math.fsum(xs) / len(xs)
    centered = [x - avg for x in xs]
    m2 = math.fsum(x * x for x in centered) / len(xs)
    if m2 == 0 or not math.isfinite(m2):
        return None
    skew = (math.fsum(x ** 3 for x in centered) / len(xs)) / (m2 ** 1.5)
    kurtosis = (math.fsum(x ** 4 for x in centered) / len(xs)) / (m2 * m2)
    if not math.isfinite(skew) or not math.isfinite(kurtosis):
        return None
    return skew, kurtosis


def _dsr(values: Sequence[int], score: float | None, trials: Sequence[float], *,
         attempted: int | None = None) -> float | None:
    moments = _moments(values)
    if score is None or moments is None or len(trials) < 2:
        return None
    avg = math.fsum(trials) / len(trials)
    variance = math.fsum((x - avg) ** 2 for x in trials) / (len(trials) - 1)
    if variance <= 0 or not math.isfinite(variance):
        return None
    # The null expected maximum assumes zero true Sharpe; the observed sample
    # standard deviation of the trial estimates scales its extreme-value term.
    n = len(trials) if attempted is None else attempted
    emax = ((1 - _EULER) * NormalDist().inv_cdf(1 - 1 / n)
            + _EULER * NormalDist().inv_cdf(1 - 1 / (n * math.e)))
    benchmark = math.sqrt(variance) * emax
    skew, kurtosis = moments
    adjustment = 1 - skew * score + ((kurtosis - 1) / 4) * score * score
    if adjustment <= 0 or not math.isfinite(adjustment):
        return None
    z = (score - benchmark) * math.sqrt(len(values) - 1) / math.sqrt(adjustment)
    result = NormalDist().cdf(z)
    return result if math.isfinite(result) else None


def _max_drawdown(values: Sequence[int]) -> int:
    equity = peak = drawdown = 0
    for value in values:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    return drawdown


def _losing_streak(values: Sequence[int]) -> int:
    best = current = 0
    for value in values:
        current = current + 1 if value < 0 else 0
        best = max(best, current)
    return best


def _rounded_median(values: Sequence[int]) -> int:
    value = median(values)
    # Deterministic nearest integer, with halves rounded away from zero.
    return math.floor(value + 0.5) if value >= 0 else math.ceil(value - 0.5)


def _path_summary(paths: Sequence[Sequence[int]]) -> dict[str, int]:
    dd = [_max_drawdown(path) for path in paths]
    nets = [sum(path) for path in paths]
    streaks = [_losing_streak(path) for path in paths]
    ordered = sorted(dd)
    p95 = ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]
    return {
        "p95_drawdown_cents": int(p95),
        "median_net_cents": _rounded_median(nets),
        "median_drawdown_cents": _rounded_median(dd),
        "p95_losing_streak_days": int(sorted(streaks)[max(0, math.ceil(0.95 * len(streaks)) - 1)]),
    }


def validate(
    series: dict[str, list[int]], *, train: int = 30, test: int = 10,
    purge: int = 1, expanding: bool = False, paths: int = 1000, seed: int = 41,
    attempted: int | None = None,
) -> dict:
    """Select on prior daily net cents, concatenate causal OOS folds, and stress paths.

    Fold indices are inclusive. ``shuffle`` permutes nonzero daily observations
    without replacement among the original nonzero slots; zero days stay fixed.
    ``bootstrap`` resamples contiguous daily blocks (block length ceil(sqrt(n)))
    until each path has the original number of sessions. Both use separate,
    deterministically seeded streams. Resampling stats are empirical summaries
    across ``paths`` draws; p95 uses nearest-rank convention.
    """
    if not isinstance(series, dict) or not series:
        raise ValueError("series must map at least one strategy ID to daily cents")
    train = _integer(train, "train", 1)
    test = _integer(test, "test", 1)
    purge = _integer(purge, "purge", 0)
    paths = _integer(paths, "paths", 1)
    seed = _integer(seed, "seed", 0)
    if type(expanding) is not bool:
        raise ValueError("expanding must be a boolean")
    checked: dict[str, list[int]] = {}
    for key, values in series.items():
        if not isinstance(key, str) or not key:
            raise ValueError("strategy IDs must be nonempty strings")
        if not isinstance(values, list) or any(isinstance(x, bool) or not isinstance(x, int) for x in values):
            raise ValueError(f"{key}: daily net cents must be a list of integers")
        checked[key] = values[:]
    lengths = {len(v) for v in checked.values()}
    if len(lengths) != 1:
        raise ValueError("strategy series must have equal lengths")
    n = lengths.pop()
    if n < train + purge + test:
        raise ValueError("series is too short for one train, purge, and test window")

    ids = sorted(checked)
    attempted = len(ids) if attempted is None else _integer(attempted, "attempted", len(ids))
    folds: list[dict] = []
    oos: list[int] = []
    def best(scores):
        # max retains the first ID on ties. A flat positive series has no finite Sharpe.
        return max(ids, key=lambda sid: scores[sid] if scores[sid] is not None else -math.inf)

    fold_number = 0
    while True:
        train_start = 0 if expanding else fold_number * test
        train_end = fold_number * test + train - 1
        test_start = train_end + purge + 1
        test_end = test_start + test - 1
        if test_end >= n:
            break
        scores = {sid: _sharpe(checked[sid][train_start:train_end + 1]) for sid in ids}
        chosen = best(scores)
        test_values = checked[chosen][test_start:test_end + 1]
        oos.extend(test_values)
        folds.append({
            "train_start": train_start, "train_end": train_end,
            "test_start": test_start, "test_end": test_end,
            "chosen": chosen, "is_sharpe": scores[chosen], "oos_sharpe": _sharpe(test_values),
            "trial_scores": scores,
            "selection": {"finite_trials": sum(score is not None for score in scores.values()),
                          "trial_count": len(ids), "tie_break": "lexicographically smallest strategy ID"},
        })
        fold_number += 1

    full_scores = {sid: _sharpe(checked[sid]) for sid in ids}
    winner = best(full_scores)
    paired = [(f["is_sharpe"], f["oos_sharpe"]) for f in folds
              if f["is_sharpe"] is not None and f["oos_sharpe"] is not None]
    mean_is = math.fsum(x for x, _ in paired) / len(paired) if paired else None
    mean_oos = math.fsum(y for _, y in paired) / len(paired) if paired else None
    efficiency = mean_oos / mean_is if mean_is not in (None, 0) and mean_is > 0 else None

    rng_shuffle = random.Random(seed)
    nonzero_slots = [i for i, x in enumerate(checked[winner]) if x != 0]
    trades = [checked[winner][i] for i in nonzero_slots]
    shuffled_paths = []
    for _ in range(paths):
        rng_shuffle.shuffle(trades)
        path = [0] * n
        for i, value in zip(nonzero_slots, trades):
            path[i] = value
        shuffled_paths.append(path)

    rng_bootstrap = random.Random(seed ^ 0x5EED5EED)
    block = max(1, math.ceil(math.sqrt(n)))
    boot_paths = []
    for _ in range(paths):
        sample: list[int] = []
        while len(sample) < n:
            start = rng_bootstrap.randrange(n)
            sample.extend(checked[winner][(start + offset) % n] for offset in range(block))
        boot_paths.append(sample[:n])

    finite_full = [score for score in full_scores.values() if score is not None]
    return {
        "folds": folds,
        "oos": oos,
        "efficiency": efficiency,
        "winner": winner,
        "winner_sharpe": full_scores[winner],
        "trial_scores": full_scores,
        "selection": {"trial_count": attempted, "finite_trials": len(finite_full),
                      "winner_reason": "highest finite full-development daily Sharpe; lexicographic tie break",
                      "dsr_trial_assumption": "nominal strategy IDs, treated as independent trials"},
        "dsr": _dsr(checked[winner], full_scores[winner], finite_full, attempted=attempted),
        "shuffle": _path_summary(shuffled_paths),
        "bootstrap": _path_summary(boot_paths),
    }
