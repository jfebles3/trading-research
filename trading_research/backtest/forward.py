"""Prospective daily trials. Append-only local records, separate from historical runs."""
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from uuid import uuid4
from zoneinfo import ZoneInfo

import exchange_calendars as xc
import pandas as pd

from trading_research.backtest import study
from trading_research.config import ROOT

DB = ROOT / "logs" / "trials.sqlite3"
NY = ZoneInfo("America/New_York")


def now():
    return datetime.now(timezone.utc)


def fingerprint(strategies):
    return hashlib.sha256(Path(__file__).read_bytes() + study.engine_hash(strategies).encode()).hexdigest()


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=30)
    db.execute("""CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY, trial TEXT, created TEXT, kind TEXT, payload TEXT)""")
    return db


def record(db, trial, kind, payload):
    db.execute("INSERT INTO events(trial,created,kind,payload) VALUES(?,?,?,?)",
               (trial, now().isoformat(), kind, json.dumps(payload, allow_nan=False)))


def register(plan, symbols, universe, risk, sessions=252, benchmarks=study.BENCHMARKS):
    """Freeze the plan, its strategies' controls and minimum trades, and the benchmarks every strategy must beat."""
    trial = uuid4().hex
    with closing(connect()) as db, db:
        try:
            if type(sessions) is not int or not 1 <= sessions <= 1260:
                raise ValueError("Use a whole number of sessions from 1 to 1,260.")
            if len(set(benchmarks)) != len(benchmarks) or not set(benchmarks) <= set(study.BENCHMARKS):
                raise ValueError("Benchmarks must be unique and from: " + ", ".join(study.BENCHMARKS))
            for name, spec in plan.strategies.items():
                control = spec.get("control")
                if type(spec.get("min_trades")) is not int or spec["min_trades"] < 1:
                    raise ValueError(f"Set min_trades for {name} in config.toml to a whole number of at least 1.")
                if control is not None and (control == name or control not in plan.strategies):
                    raise ValueError(f"The control for {name} must be another listed strategy.")
                if control is None and not benchmarks:
                    raise ValueError(f"{name} needs a control or at least one benchmark.")
            if len(set(symbols)) != len(symbols) or "SPY" not in symbols or len(symbols) < 2:
                raise ValueError("Include unique holdings and SPY.")
            if plan.pause is None:
                raise ValueError("Select a drawdown profile.")
            stamp = now()
            day = pd.Timestamp(stamp.astimezone(NY).date())
            warm = plan.warmup
            calendar = xc.get_calendar("XNYS", start=day - pd.Timedelta(days=warm*2+30),
                                       end=day + pd.Timedelta(days=sessions*2+30))
            split = calendar.sessions.searchsorted(day, side="right")
            dates = calendar.sessions[split-warm:split+sessions].strftime("%Y-%m-%d").tolist()
            if len(dates) != warm + sessions:
                raise ValueError("Incomplete exchange calendar.")
            spec = dict(registered=stamp.isoformat(), universe=universe, risk=risk, symbols=symbols,
                        plan=asdict(plan), engine=fingerprint(plan.strategies), dates=dates, sessions=sessions,
                        minimum={k: s["min_trades"] for k, s in plan.strategies.items()},
                        control={k: s.get("control") for k, s in plan.strategies.items()},
                        benchmarks=list(benchmarks), criteria="Beat every benchmark and the control on net "
                        "return without a drawdown pause. Count non-overlapping closed positions.")
            record(db, trial, "Registered", spec)
        except Exception as exc:
            record(db, trial, "Registration failed", {"error": str(exc)})
            db.commit()
            raise
    return trial


def trials():
    if not DB.exists():
        return {}
    with closing(connect()) as db:
        return {key: json.loads(payload) for key, payload in db.execute(
            "SELECT trial,payload FROM events WHERE kind='Registered' ORDER BY id DESC")}


def history(trial=None):
    if not DB.exists():
        return []
    with closing(connect()) as db:
        return [dict(time=t, trial=k, event=e, detail=d) for t,k,e,d in db.execute(
            """SELECT created,trial,kind,coalesce(json_extract(payload,'$.error'),
               json_extract(payload,'$.end'),'') FROM events
               WHERE ? IS NULL OR trial=? ORDER BY id DESC""", (trial, trial))]


def latest(trial):
    if not DB.exists():
        return None
    with closing(connect()) as db:
        row = db.execute("SELECT payload FROM events WHERE trial=? AND kind='Evaluated' ORDER BY id DESC LIMIT 1",
                         (trial,)).fetchone()
        return json.loads(row[0]) if row else None


def independent(orders):
    """Earliest-finishing disjoint intervals. Same-session reentry counts only once."""
    opened, last, count = {}, "", 0
    for row in orders.itertuples():
        if row.status != "filled":
            continue
        if row.side == "buy":
            opened[row.symbol] = row.session
        elif opened.pop(row.symbol) > last:
            count += 1
            last = row.session
    return count


def grade(spec, summary, orders, sessions):
    rows = summary.set_index("rule")
    verdicts = []
    for rule, minimum in spec["minimum"].items():
        count = independent(orders[orders.rule == rule])
        control = spec["control"][rule]
        target = rows.loc[[*spec["benchmarks"], *([control] if control else [])], "return_pct"].max()
        margin = float(rows.at[rule, "return_pct"] - target)
        if sessions < spec["sessions"] or count < minimum:
            status = "Inconclusive"
        elif rows.at[rule, "paused"] or margin <= 0:
            status = "Failed"
        else:
            status = "Passed"
        verdicts.append({"Strategy": rule, "Result": status, "Separate trades": count,
                         "Required": minimum, "Control": control, "Lead (pp)": margin,
                         "Paused": bool(rows.at[rule, "paused"])})
    return verdicts


def digest(data):
    """Hash traded (unadjusted) units so a later split re-adjusting old rows keeps the same digest."""
    raw = data[["date", "symbol"]].copy()
    for col in ("open", "high", "low", "close", "dividend"):
        raw[col] = (data[col] * data.lot).round(4)
    raw["volume"] = (data.volume / data.lot).round(2)
    return hashlib.sha256(raw.to_csv(index=False, lineterminator="\n").encode()).hexdigest()


def evaluate(trial, source):
    """Read prices inside the journal boundary so parsing errors are recorded too."""
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        try:
            spec = trials()[trial]
            previous = latest(trial)
            if spec["engine"] != fingerprint(spec["plan"]["strategies"]):
                from trading_research.backtest import frozen
                outcome = frozen.evaluate(spec, previous, source, now())
                record(db, trial, "Evaluated", outcome)
                db.commit()
                return outcome
            dates = pd.DatetimeIndex(spec["dates"])
            start = dates[-spec["sessions"]]
            today = pd.Timestamp(now().astimezone(NY).date())
            if today <= start:
                raise ValueError(f"Wait until after {start.date()} New York time.")
            raw = source()
            if "symbol" not in raw or "date" not in raw:
                raise ValueError("Supply date and symbol columns in the daily CSV.")
            cols = ["date", "symbol", "open", "high", "low", "close", "volume", "dividend", "lot"]
            panel = raw.loc[raw.symbol.isin(spec["symbols"]), raw.columns.intersection(cols)].copy()
            panel["date"] = pd.to_datetime(panel.date, format="%Y-%m-%d")
            if panel.date.isna().any() or (panel.date >= today).any():
                raise ValueError("Use completed dates through yesterday in New York.")
            panel = study.validate(panel[panel.date.between(dates[0], dates[-1])])[cols]
            observed = pd.DatetimeIndex(panel.date.unique())
            if observed[-1] < start or not observed.equals(dates[:len(observed)]):
                raise ValueError(f"Supply every exchange session from {dates[0].date()} through at least {start.date()}.")
            if previous:
                cutoff = pd.Timestamp(previous["end"])
                if observed[-1] <= cutoff:
                    raise ValueError("No new trial sessions.")
                if digest(panel[panel.date <= cutoff]) != previous["digest"]:
                    raise ValueError("Previously evaluated prices changed. Restore the original rows.")
            _, summary, equity, orders = study.compare(panel, study.Plan(**spec["plan"]), spec["symbols"],
                                                       forward_start=start)
            outcome = dict(end=str(observed[-1].date()), sessions=len(equity), digest=digest(panel),
                           verdicts=grade(spec, summary, orders, len(equity)),
                           summary=summary.to_csv(index=False), orders=orders.to_csv(index=False),
                           equity=equity.to_csv(index_label="date"))
            record(db, trial, "Evaluated", outcome)
        except Exception as exc:
            record(db, trial, "Update failed", {"error": str(exc)})
            db.commit()
            raise
    return outcome
