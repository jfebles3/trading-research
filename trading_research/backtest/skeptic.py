"""Try to break one strategy before trusting it. Every check must beat SPY's Sharpe ratio over the same days.

Training must cover at least 3 years after warmup. Settings sweep: nearby periods (±20%) must work too, not just
the chosen ones. Then held-out years (up to lockbox_start), another group, 20bp costs, without the best stock, one
more day of delay, and the conservative drawdown pause. The locked years are checked once, by locked().
Results go to research.md (for you) and logs/research.jsonl (for the app).
"""
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import math
import random
import sqlite3
from statistics import NormalDist
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

from trading_research import config, data
from trading_research.backtest import forward, study
from trading_research.backtest.research import metrics, replay, validate
from trading_research.strategies import daily

LOG = config.ROOT / "logs" / "research.jsonl"
NOTES = config.ROOT / "research.md"
STEPS = (0.8, 0.9, 1, 1.1, 1.2)
LIMIT = 125  # replays per sweep
PLATEAU = 0.6  # share of nearby settings that must keep 80% of the chosen Sharpe
YEARS = 3  # shortest training window; a long warmup must not leave a year or two that passes by luck


def history():
    path = LOG.with_suffix(".sqlite3")
    if path.exists():
        with closing(sqlite3.connect(path, timeout=30)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='attempts'").fetchone():
                return [json.loads(row[0]) for row in db.execute("SELECT entry FROM attempts ORDER BY id")]
    return legacy_history()


def legacy_history():
    if not LOG.exists():
        return []
    return [json.loads(line) for line in LOG.read_text(encoding="utf8").splitlines() if line.strip()]


def tried():
    return {s for entry in history() for s in entry["settings"]}


def grid(spec):
    """The chosen settings first, then up to LIMIT - 1 neighbours with each period scaled by STEPS."""
    keys = [k for k in daily.periods(spec) if k != "formula"]
    values = [sorted({max(1, round(spec[k] * f)) for f in STEPS}) for k in keys]
    # Sample mixed-radix indices, so memory never scales with the Cartesian product.
    total, chosen = 1, 0
    for k, axis in zip(keys, values):
        total *= len(axis)
        chosen = chosen * len(axis) + axis.index(spec[k])
    rng = random.Random(0)
    indices = {chosen}
    while len(indices) < min(total, LIMIT):
        indices.add(rng.randrange(total))
    result = [spec]
    for index in sorted(indices - {chosen}):
        item = dict(spec)
        for k, axis in reversed(list(zip(keys, values))):
            index, digit = divmod(index, len(axis))
            item[k] = axis[digit]
        result.append(item)
    return result


def confidence(curve, initial):
    """Approximate one-sided paired Sharpe test with a Bartlett HAC variance (10 lags)."""
    def influence(equity):
        values = np.r_[initial, equity]
        r = np.diff(values) / values[:-1]
        if len(r) < 30 or r.std() < 1e-12:
            return None
        z, ratio = (r - r.mean()) / r.std(), r.mean() / r.std()
        return ratio, z - 0.5 * ratio * (z ** 2 - 1)
    a, b = influence(curve.equity), influence(curve.spy)
    if a is None or b is None:
        return 1.
    x = a[1] - b[1]
    variance = x @ x + 2 * sum((1 - k / 11) * (x[k:] @ x[:-k]) for k in range(1, 11))
    if variance <= 1e-15:
        return 1.
    return NormalDist().cdf((b[0] - a[0]) * len(x) / math.sqrt(variance))


def snapshot(cfg, spec, group, panels):
    settings = {k: cfg[k] for k in ("study", "drawdown", "limits", "groups")}
    settings["group"] = group
    settings["spec"] = spec
    h = hashlib.sha256(json.dumps(settings, sort_keys=True).encode())
    h.update(study.engine_hash({"candidate": spec}).encode())
    h.update(Path(__file__).read_bytes())
    h.update(Path(forward.__file__).read_bytes())
    for key, frame in sorted(panels.items()):
        h.update(key.encode())
        h.update(frame.to_csv(index=False, lineterminator="\n").encode())
    return dict(digest=h.hexdigest(), ends={k: str(v.date.max().date()) for k, v in panels.items()})


def verify(cfg, entry, group):
    frozen = entry["snapshot"]
    panels = {k: prices(cfg["groups"][k]) for k in frozen["ends"]}
    panels = {k: v[v.date <= pd.Timestamp(frozen["ends"][k])] for k, v in panels.items()}
    if group != entry["group"] or snapshot(cfg, entry["spec"], group, panels) != frozen:
        raise ValueError("Research settings, engine or historical prices changed. Retest before approval.")
    panel = panels[group]
    if panel.date.max() < pd.Timestamp(cfg["study"]["lockbox_start"]):
        raise ValueError("No locked sessions available in this snapshot.")
    return panel


def valid(spec):
    try:
        daily.warmup(spec)
        return True
    except ValueError:  # a variant the type rejects, such as fast >= slow
        return False


def prices(symbols):
    raw = data.source(data.DATA, "history", symbols)
    return validate(raw[raw.date >= raw.groupby("symbol").date.min().max()])


def sharpe(panel, plan, name, start, end=None, fresh=False):
    """Strategy and SPY Sharpe ratios over the same sessions, plus the replay."""
    stats, curve, trades = replay(panel, name, start, plan, end, fresh_signals=fresh)
    if fresh:
        stats["p"] = confidence(curve, plan.starting_cash)
    spy = metrics(curve.spy, plan.starting_cash)["sharpe"]
    return stats["sharpe"] or 0., spy or 0., stats, trades


def check(cfg, name, spec=None, group=None, note=""):
    spec = dict(spec or cfg["strategies"][name])
    group = group or cfg["study"]["default_group"]
    holdout, lockbox = (pd.Timestamp(cfg["study"][k]) for k in ("holdout_start", "lockbox_start"))
    plan = replace(study.study_plan(cfg, cfg["study"]["default_risk"]), strategies={name: spec})
    panel = prices(cfg["groups"][group])
    panels = {group: panel}
    dates = panel.date.drop_duplicates().reset_index(drop=True)
    daily.warmup(spec)  # the chosen settings must be valid
    combos = [c for c in grid(spec) if valid(c)]
    warm = max(daily.warmup(c) for c in combos) + plan.delay + 1  # one start for every variant
    start, end = dates.iloc[warm], dates[dates < holdout].iloc[-1]
    held, held_end = dates[dates >= holdout].iloc[0], dates[dates < lockbox].iloc[-1]
    rows = []

    def add(label, ours, spy, extra=""):
        rows.append(dict(check=label, passed=bool(ours > spy),
                         detail=f"Sharpe {ours:.2f} vs SPY {spy:.2f}" + (f" · {extra}" if extra else "")))

    years = (end - start).days / 365.25
    rows.append(dict(check="Training length", passed=years >= YEARS,
                     detail=f"{years:.1f} years from {start.date()} after warmup (need {YEARS})"))
    ours, spy, stats, trades = sharpe(panel, plan, name, start, end)
    add("Training years", ours, spy, f"{stats['completed']} trades, net {stats['return_pct']:.1f}%")

    minimum = spec.get("min_trades", 10)
    training_count = forward.independent(trades)
    scores = [sharpe(panel, replace(plan, strategies={name: c}), name, start, end)[0] for c in combos[1:]]
    axes = [k for k in daily.periods(spec) if k != "formula"]
    sweep = [dict(settings={k: c[k] for k in axes}, sharpe=float(s) if math.isfinite(s) else None)
             for c, s in zip(combos, [ours, *scores])]
    near = np.mean([s >= 0.8 * ours for s in scores]) if scores and ours > 0 else 0.
    rows.append(dict(check="Settings sweep", passed=bool(near >= PLATEAU),
                     detail=f"{near:.0%} of {len(scores)} nearby settings keep 80% of the Sharpe (need {PLATEAU:.0%})"))

    test, benchmark, held_stats, orders = sharpe(panel, plan, name, held, held_end, fresh=True)
    held_count = forward.independent(orders)
    rows.append(dict(check="Separate trades", passed=min(training_count, held_count) >= minimum,
                     detail=f"{training_count} training, {held_count} held out (need {minimum} each)"))
    add("Held-out years", test, benchmark,
        f"{held.date()} to {held_end.date()}")

    others = [g for g in cfg["groups"] if g != group and g not in cfg["study"]["hindsight_groups"]]
    others += [g for g in cfg["groups"] if g != group and g not in others]
    if group in cfg["study"].get("other_group", {}):
        others = [cfg["study"]["other_group"][group]]
    if others:
        other = prices(cfg["groups"][others[0]])
        panels[others[0]] = other
        o_dates = other.date.drop_duplicates()
        o_end = o_dates[o_dates < holdout].iloc[-1]
        add("Other group", *sharpe(other, plan, name, o_dates.iloc[warm], o_end)[:2], others[0])

    add("20bp costs", *sharpe(panel, replace(plan, bps=20), name, start, end)[:2])

    pnl = trades.dropna(subset=["pnl"]).groupby("symbol").pnl.sum()
    if len(pnl) and panel.symbol.nunique() > 3:
        best = pnl.idxmax()
        add("Without best stock", *sharpe(panel[panel.symbol != best], plan, name, start, end)[:2], f"dropped {best}")

    add("One more day of delay", *sharpe(panel, replace(plan, delay=plan.delay + 1), name, start, end)[:2])

    safe = sharpe(panel, replace(plan, **cfg["drawdown"]["conservative"]), name, start, end)[2]
    rows.append(dict(check="Conservative drawdown", passed=not safe["paused"],
                     detail=f"worst drop {safe['drawdown_pct']:.1f}%" + (", paused" if safe["paused"] else "")))

    passed = {r["check"]: r["passed"] for r in rows}
    verdict = ("Failed" if not (passed["Training length"] and passed["Training years"] and passed["Held-out years"])
               else "Robust" if all(passed.values()) else "Fragile")
    entry = dict(time=datetime.now(timezone.utc).isoformat(), name=name, spec=spec, group=group, verdict=verdict,
                 snapshot=snapshot(cfg, spec, group, panels), p_value=held_stats["p"],
                 checks=rows, note=note, settings=sorted({study.setting(c) for c in combos}), sweep=sweep, axes=axes)
    save(entry)
    return entry


def locked(cfg, name, spec, group, panel=None):
    """The one look at the locked years, with fresh signals from lockbox_start to the last cached session."""
    plan = replace(study.study_plan(cfg, cfg["study"]["default_risk"]), strategies={name: spec})
    if panel is None:
        panel = prices(cfg["groups"][group])
    dates = panel.date.drop_duplicates()
    first = dates[dates >= pd.Timestamp(cfg["study"]["lockbox_start"])].iloc[0]
    ours, spy, _, orders = sharpe(panel, plan, name, first, fresh=True)
    count, minimum = forward.independent(orders), spec.get("min_trades", 10)
    return dict(check="Locked years", passed=bool(ours > spy and count >= minimum),
                detail=f"Sharpe {ours:.2f} vs SPY {spy:.2f} · {first.date()} to {dates.iloc[-1].date()}, {count} separate trades (need {minimum})")


def save(entry):
    # Serialize journal appends from the scheduler and dashboard.
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(LOG.with_suffix(".sqlite3"), timeout=30)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='attempts'").fetchone():
            db.execute("CREATE TABLE attempts(id INTEGER PRIMARY KEY, entry TEXT)")
            db.executemany("INSERT INTO attempts(entry) VALUES (?)", ((json.dumps(e),) for e in legacy_history()))
        db.execute("INSERT INTO attempts(entry) VALUES (?)", (json.dumps(entry),))
        append(entry)


def append(entry):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf8") as f:
        f.write(json.dumps(entry) + "\n")
    periods = " ".join(f"{k}={v}" for k, v in daily.periods(entry["spec"]).items())
    lines = [f"\n## {entry['time'][:10]} · {entry['name']} ({entry['spec']['type']} {periods}) · {entry['verdict']}\n"]
    if entry["note"]:
        lines.append(f"\n{entry['note']}\n")
    lines.append(f"\nGroup: {entry['group']}\n\n| Check | Passed | Detail |\n|---|---|---|\n")
    lines += [f"| {r['check']} | {'yes' if r['passed'] else 'no'} | {r['detail']} |\n" for r in entry["checks"]]
    new = not NOTES.exists()
    with NOTES.open("a", encoding="utf8") as f:
        if new:
            f.write("# Research log\n\nEvery strategy the skeptic checked, pass or fail. Newest at the bottom.\n")
        f.writelines(lines)


if __name__ == "__main__":
    result = check(config.load(), sys.argv[1])
    print(result["verdict"])
    for r in result["checks"]:
        print(f"  {'pass' if r['passed'] else 'FAIL'}  {r['check']}: {r['detail']}")
