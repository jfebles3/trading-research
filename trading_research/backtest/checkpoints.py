"""Read-only progress checkpoints for registered forward trials. Progress reporting only, never a new verdict.

Everything here derives from the frozen registration and the latest saved evaluation. Nothing is graded again,
registered, accelerated or written to a trial journal. Statuses follow forward.grade exactly: a strategy is
`pending` until the frozen window is complete AND its minimum independent trades are met (forward.py:136-137), and
only then `failed` (paused, or not ahead of every benchmark and the control; forward.py:138) or `passed`
(forward.py:140). forward.grade never fails a trial early, so neither does this module: a drawdown pause or a
negative lead before the window ends is reported as a warning on a pending trial.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import math
from io import StringIO
import json
from pathlib import Path

import pandas as pd

from trading_research.backtest import forward
from trading_research.config import ROOT

LOGS = ROOT / "logs"
FROZEN = ("engine", "plan", "dates", "sessions", "minimum", "control", "benchmarks", "criteria", "symbols")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def table(text, columns):
    try:
        return pd.read_csv(StringIO(text))
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=columns)


def settle(statuses):
    """One trial status from its strategies' statuses. Passed only when every strategy passed."""
    if "pending" in statuses:
        return "pending"
    return "passed" if all(s == "passed" for s in statuses) else "failed"


def curve(equity, names, capital=None):
    """Registered trials use frozen starting capital, including the first session return."""
    frame = equity.set_index("date")[[n for n in names if n in equity.columns]]
    pct = (100 * (frame / (frame.iloc[0] if capital is None else capital) - 1)).round(6)
    return [dict(date=str(d), **{k: float(v) for k, v in row.items()}) for d, row in pct.iterrows()]


def behind(dates, last, through):
    """Frozen-window sessions after `last` up to `through`. Both come from data, never from the clock."""
    return sum(1 for d in dates if (last is None or d > last) and through is not None and d <= through)


def trial_checkpoint(trial, spec, evaluation, through=None, synthetic=False):
    start, end, window = spec["dates"][-spec["sessions"]], spec["dates"][-1], spec["sessions"]
    names = list(spec["minimum"])
    done = evaluation["sessions"] if evaluation else 0
    rows, reasons, curves = [], [], []
    if evaluation:
        summary = table(evaluation["summary"], ["rule", "return_pct", "paused"])
        orders = table(evaluation["orders"], ["rule", "status", "side", "symbol", "session"])
        equity = table(evaluation["equity"], ["date"])
        expected = spec["dates"][-window:][:done]
        if (not 1 <= done <= window or evaluation["end"] != expected[-1]
                or equity.date.tolist() != expected
                or not orders.loc[orders.status == "filled", "session"].isin(expected).all()):
            item = trial_checkpoint(trial, spec, None, through, synthetic)
            item["reason"] = "Saved dates disagree with the frozen window. No progress or verdict is trusted."
            for strategy in item["strategies"]:
                strategy["reasons"] = [item["reason"]]
            return item
        saved = {v["Strategy"]: v for v in evaluation["verdicts"]}
        paused = summary.set_index("rule").paused
        returns = summary.set_index("rule").return_pct
        curves = curve(equity, [*names, *spec["benchmarks"]], spec["plan"]["starting_cash"])
    for name in names:
        minimum, control = spec["minimum"][name], spec["control"][name]
        row = dict(name=name, minimum=minimum, control=control, trades=0, return_pct=None, lead_pp=None,
                   paused=False, comparisons=[], warnings=[], saved_result=None)
        why = []
        if not evaluation:
            status = "pending"
            why.append("No evaluation saved yet.")
        else:
            v = saved[name]
            status = dict(Inconclusive="pending", Failed="failed", Passed="passed")[v["Result"]]
            row.update(trades=v["Separate trades"], return_pct=float(returns[name]), lead_pp=v["Lead (pp)"],
                       paused=v["Paused"], saved_result=saved.get(name, {}).get("Result"),
                       comparisons=[dict(name=t, kind="control" if t == control else "benchmark",
                                         return_pct=float(returns[t]), lead_pp=float(returns[name] - returns[t]),
                                         ahead=bool(returns[name] > returns[t]))
                                    for t in [*spec["benchmarks"], *([control] if control else [])]])
            # A discrepancy can suppress a verdict, never create or upgrade one.
            incomplete = done < window or v["Separate trades"] < minimum
            if (v["Separate trades"] != forward.independent(orders[orders.rule == name])
                    or not math.isclose(v["Lead (pp)"], min(c["lead_pp"] for c in row["comparisons"]), abs_tol=1e-8)
                    or bool(paused[name]) != v["Paused"]
                    or incomplete != (status == "pending")
                    or (status == "passed" and (v["Paused"] or not all(c["ahead"] for c in row["comparisons"])))):
                status = "pending"
                why.append("Saved verdict disagrees with the saved orders and summary, so it is not trusted.")
            if done < window:
                why.append(f"{done} of {window} sessions graded.")
            if v["Separate trades"] < minimum:
                why.append(f"{v['Separate trades']} of {minimum} independent trades."
                           + (" The window has ended, so this stays Inconclusive." if done >= window else ""))
            if v["Paused"]:
                row["warnings"].append("Drawdown pause triggered. Fails once the window and minimum trades are reached.")
            if v["Lead (pp)"] <= 0:
                row["warnings"].append("Not ahead of every benchmark and the control yet.")
        row.update(status=status, reasons=why)
        rows.append(row)
        reasons += [f"{name}: {w}" for w in why]
    late = behind(spec["dates"][-window:], evaluation["end"] if evaluation else None, through)
    return dict(id=trial, kind="frozen equity trial", synthetic=synthetic, frozen=True,
                universe=spec["universe"], risk=spec["risk"], registered=spec["registered"],
                rule_hash=digest({k: spec[k] for k in FROZEN}), engine=spec["engine"],
                window=dict(start=start, end=end, sessions=window, done=done,
                            closed=done >= window), as_of=evaluation["end"] if evaluation else None,
                stale=late > 0, sessions_behind=late, status=settle([r["status"] for r in rows]),
                reason=" ".join(reasons) or "Window complete and every minimum met. " + ", ".join(f"{r['name']} {r['status']}" for r in rows) + ".",
                benchmarks=list(spec["benchmarks"]), strategies=rows, curve=curves, criteria=spec["criteria"])


def ai_checkpoint(cfg, saved, graded):
    """AI forward trial. It has no registration record, so its rules come from config.toml and are marked unfrozen."""
    rules = dict(sessions=cfg["trials"]["sessions"], min_trades=cfg["ai"]["min_trades"],
                 benchmarks=list(cfg["trials"]["benchmarks"]))
    base = dict(id="ai-trial", kind="AI forward trial", synthetic=False, frozen=False, universe=cfg["ai"]["group"],
                risk=None, registered=saved[0]["created"] if saved else None, rule_hash=digest(rules), engine=None,
                benchmarks=rules["benchmarks"], criteria="Beat every benchmark after the minimum separate trades. "
                "Rules are read from config.toml, not frozen at registration.")
    window = dict(start=saved[0]["session"] if saved else None, end=None, sessions=rules["sessions"],
                  done=0, closed=False)
    row = dict(name="AI", minimum=rules["min_trades"], control=None, trades=0, return_pct=None, lead_pp=None,
               paused=False, comparisons=[], warnings=[], saved_result=None, status="pending",
               reasons=[f"{len(saved)} pick(s) saved. Grading starts once prices cover the session after the first pick."
                        if saved else "No picks saved yet."])
    out = dict(base, window=window, as_of=None, stale=False, sessions_behind=0, curve=[], strategies=[row])
    if graded:
        done = graded["sessions"]
        row.update(trades=graded["trades"], return_pct=graded["ai_pct"], saved_result=graded["result"],
                   lead_pp=graded["ai_pct"] - max(graded["benchmarks"].values()),
                   comparisons=[dict(name=k, kind="benchmark", return_pct=v, lead_pp=graded["ai_pct"] - v,
                                     ahead=graded["ai_pct"] > v) for k, v in graded["benchmarks"].items()])
        row["status"] = dict(Inconclusive="pending", Failed="failed", Passed="passed")[graded["result"]]
        row["reasons"] = ([f"{done} of {rules['sessions']} sessions graded."] if done < rules["sessions"] else []) + \
            ([f"{graded['trades']} of {rules['min_trades']} independent trades."] if graded["trades"] < rules["min_trades"] else [])
        if row["lead_pp"] <= 0:
            row["warnings"].append("Not ahead of every benchmark yet.")
        eq = graded["equity"]
        eq = eq.assign(date=eq.date.astype(str).str[:10])
        out.update(window=dict(window, done=done, closed=done >= rules["sessions"]), as_of=eq.date.iloc[-1],
                   curve=curve(eq.drop(columns="valued_at", errors="ignore"), ["AI", *rules["benchmarks"]]))
    out.update(status=row["status"], reason=" ".join(row["reasons"]) or "Window complete and the minimum is met.")
    return out


def collect(through=None, extra=()):
    """Every registered trial, newest first, from saved records only. `extra` are prebuilt items such as the AI trial."""
    return [trial_checkpoint(k, s, forward.latest(k), through) for k, s in forward.trials().items()] + list(extra)


def ai_item(cfg):
    """Show registration metadata only. AI grades are computed on demand elsewhere."""
    from trading_research.ai import picks
    try:
        saved = picks.picks()
        item = ai_checkpoint(cfg, saved, None)
        if saved:
            item["reason"] = item["strategies"][0]["reasons"][0] = (
                f"{len(saved)} pick(s) saved. No saved grade available. Checkpoints do not regrade picks.")
        return item
    except Exception as exc:
        item = ai_checkpoint(cfg, [], None)
        item["reason"] = item["strategies"][0]["reasons"][0] = f"AI trial unavailable: {exc}"
        return item


# ---- Synthetic fixtures. Hand-built, deterministic, never market evidence. ----

def _dates(n):
    return [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2030-01-02", periods=n)]


def fixture(trades, returns, done, paused=(), window=20, minimum=None, spy=3.0):
    """A frozen spec and its saved evaluation. `trades` and `returns` map rule to closed trades and return pct."""
    minimum = minimum or dict(Crossover=2, Breakout=3)
    dates = _dates(window + 5)
    spec = dict(registered="2029-12-31T12:00:00+00:00", universe="Synthetic", risk="moderate", symbols=["AAA", "SPY"],
                plan=dict(pause=0.15, combined=None, starting_cash=100000), engine="synthetic-engine", dates=dates,
                sessions=window, minimum=minimum, control=dict(Crossover="Breakout", Breakout=None),
                benchmarks=["Cash", "SPY"], criteria="Beat every benchmark and the control on net return without "
                "a drawdown pause. Count non-overlapping closed positions.")
    if done is None:
        return spec, None
    days = dates[-window:][:done]
    orders = [dict(rule=r, status="filled", side=s, symbol="AAA", session=days[2 * i + j])
              for r, n in trades.items() for i in range(min(n, done // 2)) for j, s in enumerate(("buy", "sell"))]
    paths = {**returns, "SPY": spy, "Cash": 0.0}
    summary = pd.DataFrame([dict(rule=r, return_pct=p, paused=r in paused) for r, p in paths.items()])
    equity = pd.DataFrame({r: [100000 * (1 + p / 100 * i / max(done - 1, 1)) for i in range(done)]
                           for r, p in paths.items()}, index=pd.Index(days, name="date"))
    orders = pd.DataFrame(orders, columns=["rule", "status", "side", "symbol", "session"])
    verdicts = forward.grade(spec, summary, orders, done)
    return spec, dict(end=days[-1], sessions=done, digest="synthetic", verdicts=verdicts, summary=summary.to_csv(index=False),
                      orders=orders.to_csv(index=False), equity=equity.to_csv(index_label="date"))


SCENARIOS = {
    "Incomplete": dict(trades=dict(Crossover=1, Breakout=1), returns=dict(Crossover=4.0, Breakout=1.0), done=8),
    "Minimum met early": dict(trades=dict(Crossover=3, Breakout=4), returns=dict(Crossover=6.0, Breakout=2.0), done=8),
    "Early pause": dict(trades=dict(Crossover=1, Breakout=1), returns=dict(Crossover=-9.0, Breakout=1.0), done=8,
                        paused=("Crossover",)),
    "Window ended short": dict(trades=dict(Crossover=1, Breakout=1), returns=dict(Crossover=6.0, Breakout=2.0), done=20),
    "Failed": dict(trades=dict(Crossover=3, Breakout=4), returns=dict(Crossover=6.0, Breakout=-3.0), done=20,
                   paused=("Breakout",)),
    "Passed": dict(trades=dict(Crossover=3, Breakout=4), returns=dict(Crossover=8.0, Breakout=5.0), done=20),
    "No evaluation": dict(trades={}, returns={}, done=None),
}
SCENARIOS["Stale evaluation"] = SCENARIOS["Incomplete"]
LATE = {"Stale evaluation": 12}  # index in the window of the latest price session on hand, past the saved evaluation


def synthetic():
    items = []
    for name, kw in SCENARIOS.items():
        spec, ev = fixture(**kw)
        late = LATE.get(name)
        item = trial_checkpoint(name, spec, ev, spec["dates"][-spec["sessions"]:][late] if late else None, True)
        items.append(dict(item, label=name))
    return items


def save_synthetic(root=None):
    target = Path(root or LOGS) / "synthetic" / "checkpoints"
    target.mkdir(parents=True, exist_ok=True)
    items = synthetic()
    path = target / "demo.json"
    path.write_text(json.dumps(dict(id="demo", created_utc=datetime.now(timezone.utc).isoformat(), synthetic=True,
                                    label="Synthetic fixtures, not market evidence", items=items), indent=2,
                                allow_nan=False), encoding="utf8")
    return path


def load_synthetic(root=None):
    out = []
    for path in sorted((Path(root or LOGS) / "synthetic" / "checkpoints").glob("*.json")):
        try:
            run = json.loads(path.read_text(encoding="utf8"))
            if run["synthetic"] is True and isinstance(run["items"], list):
                out.append(run)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--synthetic", action="store_true", help="save labelled fixture checkpoints under logs/synthetic/checkpoints")
    if not parser.parse_args().synthetic:
        parser.error("pass --synthetic. Real checkpoints are read from the app and never saved.")
    print(save_synthetic())
