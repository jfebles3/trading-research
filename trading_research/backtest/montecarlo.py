"""Monte Carlo and stress tests: resample daily returns in blocks and price explicit stress scenarios.

A stationary block bootstrap (Politis and Romano) redraws a horizon of daily returns from history. Blocks keep short-run
autocorrelation; several return columns share the same indices, so their correlation survives. Each scenario then
subtracts an explicit, recorded cost from every resampled return. Results show what history allows, not what will happen.
Offline: no broker or model access. Results go to logs/montecarlo/ (logs/synthetic/montecarlo/ for generated returns).
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd

from trading_research import config

LOGS = config.ROOT / "logs"
BLOCKS = (1, 5, 10, 20, 60)
MIN_OBSERVATIONS = 30
TURNOVER = 0.10  # assumed share of equity traded per session when no turnover series is supplied
RESAMPLES = 200  # histories redrawn for the standard error of the 5th percentile
SE_PATHS = 300
SCENARIOS = (
    ("Base", "Resampled history with no extra cost.", dict(spread_bps=0)),
    ("Spread widening", "Every traded dollar pays extra spread: cost = extra bps x turnover.",
     dict(spread_bps=10)),
    ("Gap shocks", "Rare overnight gaps against a fully invested account, always adverse.",
     dict(gap_prob_per_session=0.01, gap_loss_pct=4)),
    ("Latency", "Late fills: each traded dollar loses a share of that session's absolute move of {move}.",
     dict(latency_share_of_move=0.25)),
    ("Thin liquidity", "Only the first 5% of equity can trade at the usual price. Excess notional pays "
     "50 bps extra impact. This assumes completion, without modelling individual fills.",
     dict(depth_fraction=0.05, excess_impact_bps=50)),
    ("Joint crash", "One shock hits every holding together: rare multi-session crashes that also widen spreads.",
     dict(crash_prob_per_session=0.004, crash_sessions=5, crash_loss_pct_per_session=1.5, crash_spread_bps=25)),
)


def indices(rng, n, paths, horizon, block):
    """Stationary bootstrap positions (paths x horizon): each step continues the block or, with chance 1/block, jumps."""
    jump = rng.random((paths, horizon)) < 1 / block
    jump[:, 0] = True
    start = rng.integers(0, n, (paths, horizon))
    step = np.arange(horizon)
    since = step - np.maximum.accumulate(np.where(jump, step, 0), axis=1)
    return (np.take_along_axis(start, step - since, axis=1) + since) % n


def costs(raw, turnover, params, seed, move=None):
    """Extra cost per step, as a share of equity. Each random stream has its own seed, so raising a size never moves an event.

    move: absolute market move per step that latency prices. Defaults to the strategy's own move."""
    out = np.zeros_like(raw)
    out += params.get("spread_bps", 0) / 1e4 * turnover
    if "depth_fraction" in params:
        out += np.maximum(turnover - params["depth_fraction"], 0) * params["excess_impact_bps"] / 1e4
    if params.get("gap_prob_per_session"):
        draw = np.random.default_rng([seed, 1]).random(raw.shape)
        out += params["gap_loss_pct"] / 100 * (draw < params["gap_prob_per_session"])
    out += params.get("latency_share_of_move", 0) * (np.abs(raw) if move is None else move) * turnover
    if params.get("crash_prob_per_session"):
        draw = np.random.default_rng([seed, 2]).random(raw.shape)
        n = params["crash_sessions"]
        started = np.cumsum(draw < params["crash_prob_per_session"], axis=1)
        inside = started - np.pad(started, ((0, 0), (n, 0)))[:, :raw.shape[1]] > 0  # a start within the last n sessions
        out += inside * (params["crash_loss_pct_per_session"] / 100 + params["crash_spread_bps"] / 1e4 * turnover)
    return out


def simulate(returns, *, seed, paths, block, horizon, starting_cash, turnover=None, benchmark=None, params=None):
    """Resample paths. Equity (paths x horizon+1) is starting_cash x cumulative product of 1 + resampled return - cost.

    returns: (n,) or (n, k). Several columns are resampled with the same indices and averaged (equal weights, daily rebalance).
    turnover: optional (n,) share of equity traded each session, resampled with the same indices.
    benchmark: optional (n,) benchmark daily moves, resampled with the same indices; latency prices their absolute value.
    """
    r = np.asarray(returns, dtype=float)
    r = r[:, None] if r.ndim == 1 else r
    if len(r) < MIN_OBSERVATIONS or not np.isfinite(r).all():
        raise ValueError(f"Need at least {MIN_OBSERVATIONS} finite daily returns.")
    if not (1 <= block and 1 <= paths <= 20000 and 1 <= horizon <= 2520 and starting_cash > 0):
        raise ValueError("Use block >= 1, 1 to 20000 paths, 1 to 2520 sessions and positive starting cash.")
    idx = indices(np.random.default_rng([seed, 0]), len(r), paths, horizon, block)
    raw = r[idx].mean(axis=2)
    t = np.full(raw.shape, TURNOVER) if turnover is None else np.asarray(turnover, dtype=float)[idx]
    move = None if benchmark is None else np.abs(np.asarray(benchmark, dtype=float))[idx]
    cost = costs(raw, t, params or {}, seed, move)
    step = np.maximum(raw - cost, -1)  # a path cannot lose more than everything
    equity = starting_cash * np.concatenate([np.ones((paths, 1)), np.cumprod(1 + step, axis=1)], axis=1)
    return dict(raw=raw, cost=cost, equity=equity)


def drawdown(equity):
    """Largest peak-to-trough fall per path, in percent (positive)."""
    return 100 * (1 - equity / np.maximum.accumulate(equity, axis=1)).max(axis=1)


def summary(equity):
    ret = 100 * (equity[:, -1] / equity[:, 0] - 1)
    p5, p50, p95 = (float(x) for x in np.percentile(ret, [5, 50, 95]))
    return dict(p5_return=p5, p50_return=p50, p95_return=p95, p95_drawdown=float(np.percentile(drawdown(equity), 95)))


def rounded(x, d=4):
    return {k: round(float(v), d) for k, v in x.items()}


def digest(*parts):
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def standard_error(r, turnover, benchmark, *, seed, block, horizon, starting_cash):
    """Spread of the 5th percentile return when the history itself is redrawn, which also carries path noise."""
    rng = np.random.default_rng([seed, 3])
    m = r if r.ndim == 2 else r[:, None]
    p5 = []
    for k in range(RESAMPLES):
        h = indices(rng, len(m), 1, len(m), block)[0]
        sim = simulate(m[h], seed=seed + 1 + k, paths=SE_PATHS, block=block, horizon=horizon, starting_cash=starting_cash,
                       turnover=None if turnover is None else turnover[h],
                       benchmark=None if benchmark is None else benchmark[h])
        p5.append(summary(sim["equity"])["p5_return"])
    return float(np.std(p5, ddof=1))


def check_index(index):
    if not (isinstance(index, pd.DatetimeIndex) and not index.hasnans and index.is_unique and index.is_monotonic_increasing):
        raise ValueError("Dates must be valid, unique and strictly increasing.")


def run(returns, *, synthetic, label, source_kind, source_id=None, seed=11, paths=2000, block=20, horizon=252,
        starting_cash=5000, turnover=None, turnover_note=None, benchmark=None):
    """returns: DataFrame of daily returns (fractions) indexed by session date, one column per strategy.

    turnover: optional measured share of equity traded per session, one value per row of returns.
    benchmark: optional Series of daily benchmark returns on the same dates; latency is priced on its absolute move."""
    check_index(returns.index)
    if returns.isna().any().any():
        raise ValueError("Returns have gaps. Fix the source instead of dropping dates.")
    r = returns.to_numpy(dtype=float)
    t = None if turnover is None else np.asarray(turnover, dtype=float)
    if t is not None and not (t.shape == (len(r),) and np.isfinite(t).all() and ((t >= 0) & (t <= 10)).all()):
        raise ValueError("Turnover needs one finite value from 0 to 10 for every return.")
    b = None
    if benchmark is not None:
        if not benchmark.index.equals(returns.index) or not np.isfinite(benchmark.to_numpy(dtype=float)).all():
            raise ValueError("Benchmark returns must be finite and share the return dates.")
        b = np.abs(benchmark.to_numpy(dtype=float))
    move = f"the {benchmark.name} benchmark" if b is not None else "the strategy itself"
    kw = dict(seed=seed, paths=paths, block=block, horizon=horizon, starting_cash=starting_cash)
    base = simulate(r, turnover=t, benchmark=b, **kw)
    rows = []
    for name, description, params in SCENARIOS:
        sim = base if name == "Base" else simulate(r, turnover=t, benchmark=b, params=params, **kw)
        uses = name != "Base" and name != "Gap shocks"  # gaps hit equity directly, so turnover does not enter
        used = dict(params, turnover_per_session=TURNOVER if t is None else "measured") if uses else dict(params)
        if name == "Latency":
            used["priced_on"] = move
        rows.append(dict(name=name, description=description.format(move=move), assumptions=used,
                         **rounded(summary(sim["equity"]))))
    equity = base["equity"]
    dd = drawdown(equity)
    worst = float(dd.max())
    counts, edges = np.histogram(dd, bins=20, range=(0, worst if worst > 0 else 1))
    fan = [dict(step=i, p5=round(float(a), 4), p50=round(float(b), 4), p95=round(float(c), 4))
           for i, (a, b, c) in enumerate(np.percentile(equity, [5, 50, 95], axis=0).T)]
    history = returns.mean(axis=1).to_numpy()[-horizon:]
    observed = None if len(history) < horizon else [
        dict(step=i, equity=round(float(v), 4)) for i, v in enumerate(starting_cash * np.r_[1, np.cumprod(1 + history)])]
    sensitivity = [dict(block=k, **rounded(summary(simulate(r, turnover=t, benchmark=b, **{**kw, "block": k})["equity"])))
                   for k in sorted(set(BLOCKS) | {block})]
    mean, vol = (float(f(returns.mean(axis=1))) for f in (np.mean, np.std))
    first, last = str(returns.index[0])[:10], str(returns.index[-1])[:10]
    observed_facts = [("Observations", f"{len(r)} daily returns"), ("Dates", f"{first} to {last}"),
                      ("Return columns", ", ".join(map(str, returns.columns))),
                      ("Mean daily return", f"{100 * mean:.4f}%"), ("Daily volatility", f"{100 * vol:.4f}%")]
    assumed = [("Resampling", "stationary block bootstrap: history is assumed to repeat in shuffled blocks"),
               ("Blocks", f"mean length {block} sessions"), ("Paths", str(paths)), ("Horizon", f"{horizon} sessions"),
               ("Starting cash", str(starting_cash)), ("Seed", str(seed)),
               ("Weights", "equal across return columns: their daily returns are averaged, as if rebalanced every session"),
               ("Correlation stress", "The joint crash applies the same adverse shock to every holding. "
                                      "Shared sample indices preserve historical co-movement across columns. "
                                      "No separate correlation matrix is estimated."),
               ("Latency basis", f"cost = share x absolute daily move of {move} x turnover" + (
                   "" if b is not None else " (assumption: this source has no benchmark, so the strategy's own move stands in)")),
               ("Historical costs", "already inside the returns; scenarios add cost on top"),
               ("Turnover", f"{TURNOVER:.0%} of equity traded per session (assumed, not measured)" if t is None
                else turnover_note or "measured series, resampled with the returns")]
    for name, _, params in SCENARIOS[1:]:
        assumed.append((name, ", ".join(f"{k} {v}" for k, v in params.items())))
    now = datetime.now(timezone.utc)
    config_id = digest(returns.to_csv(lineterminator="\n"), json.dumps(kw, sort_keys=True),
                       json.dumps(SCENARIOS, sort_keys=True), json.dumps(TURNOVER if t is None else t.tolist()),
                       json.dumps(None if b is None else b.tolist()), move)
    kind = "synthetic" if synthetic else "run"
    return dict(
        id=f"{now:%Y%m%dT%H%M%SZ}-{kind}-{config_id[:8]}", created_utc=now.isoformat(), synthetic=synthetic, label=label,
        fingerprint=config_id,
        source=dict(kind=source_kind, id=source_id, column=", ".join(map(str, returns.columns)), start=first, end=last,
                    observations=len(r)),
        method="stationary block bootstrap", seed=seed, paths=paths, block=block, horizon=horizon,
        starting_cash=starting_cash,
        assumptions=[dict(name=n, value=v, kind="observed") for n, v in observed_facts]
        + [dict(name=n, value=v, kind="assumption") for n, v in assumed],
        fan=fan, observed=observed,
        observed_note=None if observed is None else "In-sample: the observed sessions are in the pool the paths are "
                                                    "resampled from, so this is not an out-of-sample check.",
        drawdowns=dict(bins=[dict(lo=round(float(a), 4), hi=round(float(b), 4), count=int(c))
                             for a, b, c in zip(edges, edges[1:], counts)],
                       p50=round(float(np.percentile(dd, 50)), 4), p95=round(float(np.percentile(dd, 95)), 4),
                       worst=round(worst, 4)),
        scenarios=rows, block_sensitivity=sensitivity,
        uncertainty=dict(
            p5_return_se=round(standard_error(r, t, b, seed=seed, block=block, horizon=horizon, starting_cash=starting_cash), 4),
            note=f"Standard error of the 5th percentile return when the {len(r)}-session history is redrawn "
                 f"{RESAMPLES} times ({SE_PATHS} paths each). It includes path noise. It does not cover a different future."))


def folder(synthetic, root=None):
    return Path(root or LOGS) / ("synthetic/montecarlo" if synthetic else "montecarlo")


def _check_source(result, key, synthetic):
    kind = "synthetic" if synthetic else "run"
    source = result["source"]
    if (type(synthetic) is not bool or result["synthetic"] is not synthetic
            or result["id"] != key or source["kind"] != kind
            or not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-" + kind + r"-[0-9a-f]{8}", key)
            or (not synthetic and not source["id"])
            or ("fingerprint" in result and not key.endswith(result["fingerprint"][:8]))):
        raise ValueError("Inconsistent Monte Carlo source, directory or ID.")


def _read(path, synthetic):
    result = json.loads(path.read_text(encoding="utf8"))
    _check_source(result, path.stem, synthetic)
    return result


def save(result, root=None):
    """Write once, atomically. Strict JSON, so a NaN fails here instead of in the browser."""
    _check_source(result, result["id"], result["synthetic"])
    target = folder(result["synthetic"], root)
    path = target / (result["id"] + ".json")
    text = json.dumps(result, indent=2, allow_nan=False)
    target.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile("w", encoding="utf8", dir=target, suffix=".tmp", delete=False) as f:
            tmp = f.name
            f.write(text)
        os.link(tmp, path)  # fails if the name exists, so a concurrent save cannot overwrite
    except FileExistsError:
        raise ValueError(f"Monte Carlo run {result['id']} is already saved.") from None
    finally:
        if tmp:
            Path(tmp).unlink(missing_ok=True)
    return path


def files(root=None):
    return [p for s in (False, True) for p in sorted(folder(s, root).glob("*.json"))]


def load(key, root=None):
    """A saved result. The id is matched against the listed files, never joined into a path."""
    match = [p for p in files(root) if p.stem == key]
    if len(match) != 1:
        raise ValueError("Unknown or ambiguous Monte Carlo run.")
    return _read(match[0], match[0].parent == folder(True, root))


def runs(root=None):
    """Real runs, then synthetic ones, newest first. A file that cannot be read is skipped and counted."""
    out, corrupt = [], 0
    counts = Counter(p.stem for p in files(root))
    for synthetic in (False, True):
        rows = []
        for p in folder(synthetic, root).glob("*.json"):
            try:
                if counts[p.stem] != 1:
                    raise ValueError("Ambiguous Monte Carlo run.")
                r = _read(p, synthetic)
                rows.append({k: r[k] for k in ("id", "created_utc", "synthetic", "label", "paths", "block", "horizon")})
            except (OSError, ValueError, KeyError, TypeError):
                corrupt += 1
        out += sorted(rows, key=lambda r: str(r["created_utc"]), reverse=True)
    return dict(runs=out, corrupt=corrupt)


def synthetic_returns(seed=11):
    """Fat-tailed generated daily returns and a generated benchmark that is partly correlated with them.

    Student t, 4 degrees of freedom, on business days. Not market data. Own streams, so the bootstrap never shares one."""
    dates = pd.bdate_range("2015-01-02", "2022-12-30")
    t, u = (np.random.default_rng([seed, k]).standard_t(4, len(dates)) / math.sqrt(2) for k in (9, 10))  # unit variance
    benchmark = pd.Series(0.0003 + 0.008 * (0.5 * t + math.sqrt(0.75) * u), index=dates, name="Synthetic benchmark")
    return pd.DataFrame({"Synthetic": 0.0004 + 0.01 * t}, index=dates), benchmark


def curve_returns(curve, cash, name):
    """Daily returns of an equity curve that starts from cash. Refuses anything that would bend the result."""
    curve = np.asarray(curve, dtype=float)
    if not (np.isfinite(curve).all() and (curve > 0).all()):
        raise ValueError(f"equity.csv column {name} needs finite, positive equity on every date.")
    prior = np.r_[cash, curve][:-1]
    return curve / prior - 1, prior


def measured_turnover(path, column, index, prior):
    """Share of prior equity traded each session: filled order notional of this column's rule. None if the run has none."""
    file = path / "orders.csv"
    if not file.exists():
        return None
    orders = pd.read_csv(file)
    if not {"rule", "session", "open", "qty", "status"} <= set(orders.columns):
        raise ValueError("orders.csv is missing required columns.")
    if orders.rule.isna().any() or orders.status.isna().any():
        raise ValueError("orders.csv needs a rule and status for every row.")
    if column not in set(orders.rule):
        return None
    mine = orders[(orders.rule == column) & (orders.status == "filled")]
    amounts = mine[["open", "qty"]].astype(float)
    if mine.session.isna().any() or not np.isfinite(amounts).all().all() or (amounts <= 0).any().any():
        raise ValueError("Filled orders need dates and finite positive prices and quantities.")
    notional = (amounts.open * amounts.qty).groupby(pd.to_datetime(mine.session)).sum()
    if not notional.index.isin(index).all():
        raise ValueError("orders.csv has sessions that are not in equity.csv.")
    return notional.reindex(index, fill_value=0).to_numpy(dtype=float) / prior


def run_returns(path, column=None):
    """Daily returns from a saved backtest folder's equity.csv, plus what run() needs from the same folder.

    Returns (returns, extras). extras: starting_cash from settings.json, the SPY benchmark when equity.csv has one,
    and turnover measured from orders.csv when the folder has orders for this column."""
    equity = pd.read_csv(path / "equity.csv", index_col="date", parse_dates=True)
    check_index(equity.index)
    cash = float(json.loads((path / "settings.json").read_text(encoding="utf8"))["plan"]["starting_cash"])
    if not (math.isfinite(cash) and cash > 0):
        raise ValueError("settings.json needs a positive starting cash.")
    column = column or equity.columns[0]
    daily, prior = curve_returns(equity[column], cash, column)
    extras = dict(starting_cash=cash)
    if "SPY" in equity.columns:
        extras["benchmark"] = pd.Series(curve_returns(equity["SPY"], cash, "SPY")[0], index=equity.index, name="SPY")
    turnover = measured_turnover(path, column, equity.index, prior)
    if turnover is not None:
        extras.update(turnover=turnover, turnover_note="measured: filled order notional each session divided by prior "
                                                       "equity, from this run's orders.csv, resampled with the returns")
    return pd.DataFrame({column: daily}, index=equity.index), extras


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run", nargs="?", help="a folder name under logs/runs")
    parser.add_argument("--column", help="equity.csv column to use (default: the first)")
    parser.add_argument("--synthetic", action="store_true", help="save a demo on generated returns")
    parser.add_argument("--seed", type=int, default=11)
    parser.add_argument("--paths", type=int, default=2000)
    parser.add_argument("--block", type=int, default=20)
    parser.add_argument("--horizon", type=int, default=252)
    a = parser.parse_args()
    kw = dict(seed=a.seed, paths=a.paths, block=a.block, horizon=a.horizon)
    if a.synthetic:
        returns, benchmark = synthetic_returns(a.seed)
        result = run(returns, synthetic=True, label=f"Synthetic returns, seed {a.seed}", source_kind="synthetic",
                     benchmark=benchmark, **kw)
    elif a.run:
        from trading_research import data
        found = {p.name: p for p in data.sourced_runs(LOGS / "runs")}
        if a.run not in found:
            parser.error("unknown run folder")
        returns, extras = run_returns(found[a.run], a.column)
        result = run(returns, synthetic=False, label=f"Saved run {a.run}", source_kind="run", source_id=a.run,
                     **kw, **extras)
    else:
        parser.error("name a saved run or pass --synthetic")
    print(save(result))
    print(f"p5 return {result['scenarios'][0]['p5_return']}%, p95 drawdown {result['drawdowns']['p95']}%")
