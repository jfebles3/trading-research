"""Run a matched daily comparison, independent of UI and broker state."""
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pandas as pd

from trading_research.backtest.research import BENCHMARKS, PORTFOLIO, Plan, metrics, portfolio, replay, validate
from trading_research.config import ROOT
from trading_research.strategies import daily

APP_ONLY = ("default_risk", "default_group", "hindsight_groups", "holdout_start", "lockbox_start", "other_group")  # [study] keys outside Plan


def study_plan(cfg, risk):
    settings = {k: v for k, v in cfg["study"].items() if k not in APP_ONLY}
    limits = cfg["limits"]
    return Plan(**settings, **cfg["drawdown"][risk], combined=cfg["drawdown"]["combined"]["pause"], strategies=deepcopy(cfg["strategies"]), cap=limits["max_position_pct"],
                max_orders=limits["max_orders_per_run"], loss_limit=limits["daily_loss_limit_pct"])


def engine_hash(strategies):
    """Shared replay code plus only the strategy files in use, so adding a strategy never changes old trials."""
    engine = hashlib.sha256()
    for name in ("backtest/research.py", "backtest/study.py", "strategies/daily.py"):
        engine.update((ROOT / "trading_research" / name).read_bytes())
    for kind in sorted({spec["type"] for spec in strategies.values()}):
        engine.update(kind.encode() + Path(daily.module(dict(type=kind)).__file__).read_bytes())
    for spec in strategies.values():
        if spec["type"] == "formula":
            engine.update(setting(spec).encode())
    return engine.hexdigest()


def compare(raw, plan, symbols, *, forward_start=None, members=None, holdout=None, final=False):
    """Every strategy on the full starting cash, then `members` splitting it as one portfolio, then benchmarks.
    With `holdout`, sessions from that date on stay unseen, unless `final` runs only those held-out sessions."""
    if not isinstance(symbols, list) or not all(isinstance(s, str) for s in symbols):
        raise ValueError("Expected a list of symbols")
    if len(set(symbols)) != len(symbols) or "SPY" not in symbols:
        raise ValueError("Use unique symbols and include SPY for comparison")
    if "symbol" not in raw:
        raise ValueError("Missing symbol column")
    missing = set(symbols) - set(raw.symbol)
    if missing:
        raise ValueError("Missing symbols: " + ", ".join(sorted(missing)))
    data = validate(raw[raw.symbol.isin(symbols)])
    dates = data.date.drop_duplicates()
    warmup = plan.warmup
    if len(dates) <= warmup:
        raise ValueError(f"Provide at least {warmup + 1} shared daily sessions")
    end = None
    if holdout:
        held = dates >= pd.Timestamp(holdout)
        if not held.any() or held.all():
            raise ValueError(f"Prices must run from before to after the held-out start {holdout}.")
        if final:
            forward_start = dates[held].iloc[0]
        else:
            end = dates[~held].iloc[-1]
    start = dates.iloc[warmup] if forward_start is None else pd.Timestamp(forward_start)
    if start not in dates.values:
        raise ValueError("Missing first session")
    rows, curves, journals = [], {}, []
    for rule in plan.strategies:
        stats, daily, trades = replay(data, rule, start, plan, end, fresh_signals=forward_start is not None)
        rows.append({"rule": rule, **stats})
        curves[rule] = daily.equity
        journals.append(trades.assign(rule=rule))
    if members:
        stats, curves[PORTFOLIO], trades = portfolio(data, members, start, plan, end,
                                                     fresh_signals=forward_start is not None)
        rows.append({"rule": PORTFOLIO, **stats})
        journals.append(trades.assign(rule=PORTFOLIO))
    curves.update({"SPY": daily.spy, "Equal basket": daily.basket,
                   "Cash": pd.Series(plan.starting_cash, index=daily.index)})
    for key in BENCHMARKS:
        rows.append({"rule": key, **metrics(curves[key], plan.starting_cash)})
    scored = data if end is None else data[data.date <= end]
    digest = hashlib.sha256(scored.to_csv(index=False, lineterminator="\n").encode()).hexdigest()
    snapshot = {"engine_sha256": engine_hash(plan.strategies),
                "plan": asdict(plan), "symbols": symbols, "rules": list(plan.strategies), "portfolio": members or [],
                "start": str(start.date()), "end": str(daily.index[-1].date()), "data_sha256": digest,
                "holdout": holdout, "final_check": final}
    return snapshot, pd.DataFrame(rows), pd.DataFrame(curves), pd.concat(journals, ignore_index=True)


def setting(spec):
    """A strategy's type and periods as one comparable string. Trial grading settings are left out."""
    return json.dumps(dict(type=spec["type"], **daily.periods(spec)), sort_keys=True)


def tried(metas):
    """Distinct strategy settings ever backtested. The more tried, the likelier a winner is luck."""
    return {setting(spec) for meta in metas for spec in strategies(meta["plan"]).values()}


def strategies(plan):
    """A saved plan's strategies. Runs saved before strategies were configurable kept the periods flat."""
    if "strategies" in plan:
        return plan["strategies"]
    return {"Crossover": dict(type="crossover", fast=plan["fast"], slow=plan["slow"]),
            "Relative strength": dict(type="relative_strength", fast=plan["fast"], slow=plan["slow"],
                                      period=plan["relative_period"]),
            "Breakout": dict(type="breakout", entry=plan["breakout"], exit=plan["exit_days"])}


def save_run(result, root=ROOT / "logs" / "runs"):
    snapshot, summary, equity, orders = result
    root.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    target = root / (now.strftime("%Y%m%dT%H%M%SZ-") + uuid4().hex[:10])
    with TemporaryDirectory(dir=root) as temp:
        folder = Path(temp)
        metadata = dict(snapshot, created_utc=now.isoformat())
        (folder / "settings.json").write_text(json.dumps(metadata, indent=2, allow_nan=False), encoding="utf8")
        summary.to_csv(folder / "summary.csv", index=False)
        equity.to_csv(folder / "equity.csv", index_label="date")
        orders.to_csv(folder / "orders.csv", index=False)
        folder.rename(target)
    return target
