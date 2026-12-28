"""The lab: a fixed list of setups, tested once on development history after the owner approves the exact plan.

Approval is tied to the plan's fingerprint, so any change to the list, the rules or the code needs a new one.
Results are saved as they finish and never replaced. Protected days, orders and purchases are out of reach here.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from contextlib import closing
import hashlib
import json
import math
import os
from pathlib import Path
import random
import sqlite3
from statistics import NormalDist, stdev
import subprocess
import sys
import time

from . import history, ideas, prop, setups, study, sweep, validation
from .risk import run_session
from .validation import _dsr, _max_drawdown, _path_summary, _sharpe

ROOT = Path(__file__).resolve().parents[2]
RISK = 30_000  # cents a trade may lose. Chosen from firm rules and made-up records, before any setup was tested.
MOST = 20  # micros a new funded account may hold at Lucid and Topstep
LIMIT = study.DRAWDOWN * RISK // study.RISK  # the same limit as earlier studies: 20 full losses
# Intraday margin never binds at this size. The commission is the main firm's own.
COSTS = dict(study.COSTS["MNQ"], margin_cents=10_000, fee_cents=prop.PRESETS[prop.FIRM].fee_cents)
CAPITAL = 5_000_000
MIN_TRADES = 100
CONTROL = 20  # random entries drawn for each real trade
PATHS = 1000
RETRAIN = 63
FIRST_TRAIN = 252
MARGIN = .03  # the odds model must beat break-even by this much
NEARBY = (dict(scale=.8), dict(scale=1.25), dict(reach=.7), dict(reach=1.4), dict(reward=.75), dict(reward=1.25))
EXTRA_TRIALS = 1  # the separate continuation study, which has its own record
STALE = 180
FINALISTS = ("breakout-w60-t0.05-s0.2-r3-fixed-time_of_day:midday-overnight_jump:with",
             "trend-w15-t0.3-s0.2-r1.5-fixed-time_of_day:midday-yesterday:calm",
             "breakout-w60-t0.05-s0.2-r3-fixed-time_of_day:morning-overnight_jump:with")
CHECKS = ("Enough trades", "Profit after costs", "Profit with higher costs", "Nearby settings work",
          "Holds up in later years", "More than luck", "Beats random entries", "Survives bad order", "Survives remixed history",
          "Pays after firm fees")
SCHEMA = """
CREATE TABLE IF NOT EXISTS plans (id TEXT PRIMARY KEY, plan TEXT NOT NULL, approved REAL NOT NULL, heartbeat REAL NOT NULL DEFAULT 0,
    pid INTEGER, stop INTEGER NOT NULL DEFAULT 0, error TEXT);
CREATE TABLE IF NOT EXISTS results (plan TEXT NOT NULL, key TEXT NOT NULL, report TEXT NOT NULL, PRIMARY KEY(plan,key));
CREATE TRIGGER IF NOT EXISTS results_lock BEFORE UPDATE ON results BEGIN SELECT RAISE(ABORT,'immutable result'); END;
CREATE TRIGGER IF NOT EXISTS results_keep BEFORE DELETE ON results BEGIN SELECT RAISE(ABORT,'immutable result'); END;
CREATE TRIGGER IF NOT EXISTS plans_keep BEFORE DELETE ON plans BEGIN SELECT RAISE(ABORT,'immutable plan'); END;
CREATE TRIGGER IF NOT EXISTS plans_lock BEFORE UPDATE ON plans WHEN NEW.id IS NOT OLD.id OR NEW.plan IS NOT OLD.plan
BEGIN SELECT RAISE(ABORT,'immutable plan'); END;
"""


def entries():
    """Every idea the lab has code for. Saved runs, replays and reviews look their ideas up here."""
    out = [dict(key=f"{key}-{reward:g}", setup=key, reward=reward, family=family, name=name, rule=rule)
           for key, (family, name, rule, _, rewards) in setups.SETUPS.items() for reward in rewards]
    known = {ideas.label(i): i for i in sweep.catalogue()}
    out += [dict(key=f"finalist-{n}", setup=None, idea=known[label], reward=known[label]["reward_r"], family="retest",
                 name=f"Big Search finalist {n}", rule=sweep.describe(known[label]))
            for n, label in enumerate(FINALISTS, 1)]
    return out


def listed():
    """The ideas in the next plan. All of them count toward the luck test, whatever happens.

    Empty since 2026-12-28. The 29 above were tested, none passed, and the owner retired them.
    """
    return []


def _prior(directory, current):
    """Nasdaq ideas already tried, so new ones face a higher bar. Results of other approved plans count too.

    current is this plan without its own count. Leaving its own results out keeps its fingerprint fixed while it runs.
    """
    rows = study._read(directory, "SELECT COUNT(*) FROM (SELECT key FROM trials WHERE root='MNQ' UNION "
                                  "SELECT key FROM sweep_ideas WHERE root='MNQ')", ())
    total = (rows[0][0] if rows else 0) + EXTRA_TRIALS
    for text, done in _read(directory, "SELECT plan,(SELECT COUNT(*) FROM results WHERE plan=plans.id) FROM plans"):
        other = json.loads(text)
        other.pop("prior", None)
        if other != current:
            total += done
    return total


def plan(directory=history.DIRECTORY):
    here = Path(__file__).parent
    code = {n: hashlib.sha256((here / f"{n}.py").read_bytes()).hexdigest()
            for n in ("lab", "setups", "prop", "risk", "validation", "ideas", "history", "replay", "contracts", "study")}
    chosen = listed()
    current = json.loads(study.encode(dict(ideas=chosen, code=code, firm=prop.FIRM, archive=history.fingerprint("MNQ", directory),
                                           risk=RISK, costs=COSTS, limit=LIMIT, checks=CHECKS)))
    text = study.encode(current | dict(prior=_prior(directory, current)))
    return study.digest(text), text, chosen


# Trading one idea

def _run(bars, setup, reward, costs=COSTS):
    bars = bars[setup.at:]  # the replay checks every bar it is given, so skip the ones before the signal
    targets = [setup.side] + [0] * (len(bars) - 1)
    return run_session(bars, targets, stop_ticks=setup.stop_ticks, reward_r=reward, risk_cents=RISK, capital_cents=CAPITAL,
                       max_contracts=MOST, max_hold=len(bars), **costs)


def _find(entry, day, context, nudge, model=None):
    if entry["setup"] is None:
        # The three finalists keep their own rules. Only the risk limit is new. Nudges change their stop size.
        idea, unit = entry["idea"], context.unit
        calm = context.prior_high is not None and context.prior_high - context.prior_low <= unit
        found = ideas.signals(idea, day.bars, unit, ideas.sides(idea, unit=unit, jump=context.jump, drift=context.drift, calm=calm))
        at = next((i for i, s in enumerate(found) if s), None)
        stop = max(1, round(idea["stop"] * unit * nudge.get("scale", 1) * nudge.get("reach", 1)))
        return None if at is None else setups.Setup(at, found[at], stop, entry["name"], ())
    accept = None
    if entry["setup"] == "odds":
        if model is None:
            return None
        accept = lambda side, i: model(features(day.bars, context, side, i)) >= breakeven(context, entry["reward"]) + MARGIN
    return setups.find(entry["setup"], day.bars, context, scale=nudge.get("scale", 1.0), reach=nudge.get("reach", 1.0), accept=accept)


# The odds model: plain logistic regression, refitted every quarter on earlier days only

def features(bars, c, side, i):
    seen = bars[:i + 1]
    high, low, now = max(b.high_ticks for b in seen), min(b.low_ticks for b in seen), bars[i].close_ticks
    recent = bars[max(0, i - 19):i + 1]
    return (1.0, i / c.length, abs(now - bars[max(0, i - 4)].open_ticks) / c.unit, (high - low) / c.unit,
            side * (now - bars[0].open_ticks) / c.unit, side * (2 * (now - low) / max(1, high - low) - 1),
            (max(b.high_ticks for b in recent) - min(b.low_ticks for b in recent)) / c.unit,
            side * (c.jump or 0) / c.unit, side * c.drift / (c.unit * 5))


def breakeven(c, reward):
    """Win rate that only covers costs. run_session sizes its target after costs, so this is the same for every stop."""
    return 1 / (1 + reward)


def _fit(rows, wins):
    import numpy as np
    x, y = np.array(rows, float), np.array(wins, float)
    spread = x.std(0)
    spread[spread == 0] = 1
    mean = x.mean(0)
    mean[0], spread[0] = 0, 1
    x = (x - mean) / spread
    w = np.zeros(x.shape[1])
    for _ in range(25):
        p = 1 / (1 + np.exp(-(x @ w)))
        grad = x.T @ (y - p) - w * 5
        w += np.linalg.solve((x.T * (p * (1 - p))) @ x + np.eye(len(w)) * 5, grad)
    return lambda row: float(1 / (1 + np.exp(-(((np.array(row) - mean) / spread) @ w))))


def models(days, contexts, reward):
    """One model per session, trained only on sessions that ended before it. None until there is enough history."""
    rows, wins, ends = [], [], []
    for day, c in zip(days, contexts):
        start = 0
        while (hit := setups.find("odds", day.bars, c, start=start)):  # every strong move is a lesson, traded or not
            result = _run(day.bars, hit, reward)
            if result["fills"]:
                rows.append(features(day.bars, c, hit.side, hit.at))
                wins.append(result["net_cents"] > 0)
            start = hit.at + 15
        ends.append(len(rows))
    out, model = [], None
    for i in range(len(days)):
        if i >= FIRST_TRAIN and (i - FIRST_TRAIN) % RETRAIN == 0:
            n = ends[i - 1]
            model = _fit(rows[:n], wins[:n]) if n >= 200 and 0 < sum(wins[:n]) < n else None
        out.append(model)
    return out


# Judging it

def _measure(entry, days, contexts, nudge, fitted):
    reward = entry["reward"] * nudge.get("reward", 1)
    out = []
    for i, (day, c) in enumerate(zip(days, contexts)):
        hit = _find(entry, day, c, nudge, fitted[i] if fitted else None)
        out.append((hit, _run(day.bars, hit, reward)) if hit else (None, None))
    return out


def _random_entries(rows, days, contexts, reward, seed):
    """Total profit of 1,000 copies that trade as often, at the same time of day and with the same stop size, but at random."""
    rng = random.Random(seed)
    draws = []
    for i, (hit, result) in enumerate(rows):
        if not result or not result["fills"]:
            continue
        nets = []
        for _ in range(CONTROL):
            j = rng.randrange(max(0, i - 60), min(len(days), i + 61))
            at = min(hit.at, len(days[j].bars) - 3)
            stop = max(1, round(hit.stop_ticks / contexts[i].unit * contexts[j].unit))
            nets.append(_run(days[j].bars, setups.Setup(at, rng.choice((1, -1)), stop, "", ()), reward)["net_cents"])
        draws.append(nets)
    return sorted(sum(rng.choice(d) for d in draws) for _ in range(PATHS))


def _resample(nets, seed):
    rng, n = random.Random(seed), len(nets)
    slots, values = [i for i, v in enumerate(nets) if v], [v for v in nets if v]
    shuffled, block, remixed = [], max(1, math.ceil(math.sqrt(n))), []
    for _ in range(PATHS):
        rng.shuffle(values)
        path = [0] * n
        for i, v in zip(slots, values):
            path[i] = v
        shuffled.append(path)
    for _ in range(PATHS):
        path = []
        while len(path) < n:
            start = rng.randrange(n)
            path.extend(nets[(start + o) % n] for o in range(block))
        remixed.append(path[:n])
    return shuffled, remixed


def thin(values, points):
    """Running total in dollars at evenly spaced points, for drawing."""
    total = [0]
    for v in values:
        total.append(total[-1] + v)
    return [round(total[round(i * (len(total) - 1) / points)] / 100) for i in range(points + 1)]


def measure(entry, days, contexts):
    """Everything about one idea except the luck test, which needs the whole list."""
    fitted = models(days, contexts, entry["reward"]) if entry["setup"] == "odds" else None
    rows = _measure(entry, days, contexts, {}, fitted)
    nets = [r["net_cents"] if r else 0 for _, r in rows]
    trades = [(i, h, r) for i, (h, r) in enumerate(rows) if r and r["fills"]]
    stressed = sum(nets) - sum(study._extra_tick(r) for _, _, r in trades)
    nearby = [sum(r["net_cents"] for _, r in _measure(entry, days, contexts, nudge, fitted) if r) for nudge in NEARBY]
    # Compare the two halves of the days it could trade in. The odds model sits out its first training year.
    begin = FIRST_TRAIN if fitted else 0
    middle = begin + (len(nets) - begin) // 2
    seed = int(hashlib.sha256(entry["key"].encode()).hexdigest()[:8], 16)
    control = _random_entries(rows, days, contexts, entry["reward"], seed)
    shuffled, remixed = _resample(nets, seed)
    drops = lambda paths: [round(_max_drawdown(p) / 100) for p in paths]
    years = defaultdict(lambda: [0, 0, 0])
    for day, (hit, r) in zip(days, rows):
        if hit:
            y = years[str(day.date.year)]
            y[0 if r["fills"] else 1] += 1
            y[2] += r["net_cents"]
    record = [prop.from_result(r, d.bars) if r else prop.Day(0, 0, 0, 0) for d, (_, r) in zip(days, rows)]
    firms = {k: prop.compare(record, prop.PRESETS[k]) for f in prop.FIRMS for k in f["paths"][:1]}
    # How long the main firm's evaluation takes when it starts on every fifth day of the real record.
    evals = [prop._evaluate(record, i, prop.PRESETS[prop.FIRM], 1)[:2] for i in range(begin, len(record), 5)]
    log = [[str(days[i].date), h.side, h.at + 1, abs(r["fills"][0]["quantity"]), r["net_cents"], r["reason"]] for i, h, r in trades]
    calibration = []
    if fitted:
        sure = [(fitted[i](features(days[i].bars, contexts[i], h.side, h.at)), r["net_cents"] > 0) for i, h, r in trades]
        sure.sort()
        size = max(1, len(sure) // 6)
        calibration = [[sum(p for p, _ in g) / len(g), sum(w for _, w in g) / len(g), len(g)]
                       for g in (sure[k:k + size] for k in range(0, len(sure), size)) if len(g) >= size / 2]
    return dict(
        key=entry["key"], nets=nets, trades=len(trades), skipped=sum(1 for h, r in rows if h and not r["fills"]),
        wins=sum(r["net_cents"] > 0 for _, _, r in trades), net=sum(nets), stressed=stressed, sharpe=_sharpe(nets),
        first=_sharpe(nets[begin:middle]), second=_sharpe(nets[middle:]), drawdown=_max_drawdown(nets), nearby=nearby,
        random_beaten=bisect_left(control, sum(nets)) / len(control), control=[round(v / 100) for v in control[::5]],
        years=[[y, *v] for y, v in sorted(years.items())], curve=thin(nets, 260), split=round(260 * middle / len(nets)),
        shuffle=_path_summary(shuffled), bootstrap=_path_summary(remixed),
        paths=[thin(p, 90) for p in shuffled[:60]], drops=sorted(drops(remixed)), calibration=calibration, firms=firms,
        evals=evals, log=log, later=str(days[middle].date))


def _noise(days):
    """Two scores spread as widely as worthless ideas would be over this many days.

    The owner fixed this on 2026-12-28 and it is not to be loosened again. The spread of real ideas is wider because
    some are plainly bad, which raised the bar for the rest.
    """
    edge = 1 / math.sqrt(2 * (days - 1))
    return [edge, -edge]


def luck(scores, attempted):
    """The score the best of this many lucky guesses would reach, as used by the luck test."""
    e, normal = validation._EULER, NormalDist()
    return stdev(scores) * ((1 - e) * normal.inv_cdf(1 - 1 / attempted) + e * normal.inv_cdf(1 - 1 / (attempted * math.e)))


def judge(row, attempted):
    """The ten tests. All must pass."""
    dsr = _dsr(row["nets"], row["sharpe"], _noise(len(row["nets"])), attempted=attempted)
    first, second = row["first"], row["second"]
    keeps = second / first if first and first > 0 and second is not None else None
    good = sum(n > 0 for n in row["nearby"])
    firm = row["firms"][prop.FIRM]["result"]  # one firm, fixed in advance, so the best of three is never picked
    name = next(f["name"] for f in prop.FIRMS if prop.FIRM in f["paths"])
    dollars = lambda c: f"{'-' if c < 0 else ''}${abs(c) / 100:,.0f}"
    values = (
        (row["trades"] >= MIN_TRADES, f"{row['trades']} trades, needs {MIN_TRADES}"),
        (row["net"] > 0, dollars(row["net"])),
        (row["stressed"] > 0, f"{dollars(row['stressed'])} with one extra tick per fill"),
        (good * 2 > len(row["nearby"]), f"{good} of {len(row['nearby'])} made money"),
        (keeps is not None and keeps >= .5, "Weak from the start" if keeps is None else f"Kept {keeps:.0%} of its strength, needs 50%"),
        (dsr is not None and dsr >= .95, "No score" if dsr is None else f"{dsr:.0%} sure after {attempted:,} tries, needs 95%"),
        (row["random_beaten"] >= .95, f"Beat {row['random_beaten']:.0%} of random copies, needs 95%"),
        (row["shuffle"]["p95_drawdown_cents"] < LIMIT, f"Bad run {dollars(row['shuffle']['p95_drawdown_cents'])}, limit {dollars(LIMIT)}"),
        (row["bootstrap"]["p95_drawdown_cents"] < LIMIT, f"Bad run {dollars(row['bootstrap']['p95_drawdown_cents'])}, limit {dollars(LIMIT)}"),
        (firm["mean_net_cents"] > 0 and firm["profit_chance"] >= .5,
         f"{firm['profit_chance']:.0%} of simulated {name} years end ahead, needs 50%"),
    )
    return [dict(name=n, passed=bool(ok), detail=text) for n, (ok, text) in zip(CHECKS, values, strict=True)]


# Running it

def _connect(directory):
    db = sqlite3.connect(Path(directory) / "lab.sqlite3", timeout=10)
    db.executescript(SCHEMA)
    return db


def _read(directory, sql, values=()):
    path = Path(directory) / "lab.sqlite3"
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
        return db.execute(sql, values).fetchall()


_loaded = None


def _job(args):
    """Runs in a pool process. Each process loads the history once."""
    global _loaded
    entry, directory = args
    if _loaded is None:
        _loaded = setups.market("MNQ", directory)
    return measure(entry, *_loaded)


def work(run, directory=history.DIRECTORY):
    from concurrent.futures import ProcessPoolExecutor, as_completed
    me = os.getpid()
    with closing(_connect(directory)) as db:
        with db:
            if not db.execute("UPDATE plans SET pid=?, heartbeat=? WHERE id=? AND pid IS NULL AND stop=0", (me, time.time(), run)).rowcount:
                return
        error, pool = None, None
        try:
            now, _, chosen = plan(directory)
            if now != run:
                raise ValueError("The plan changed after it was approved.")
            have = {k for (k,) in db.execute("SELECT key FROM results WHERE plan=?", (run,))}
            pool = ProcessPoolExecutor(max(1, min(8, (os.cpu_count() or 2) // 2)))
            jobs = {pool.submit(_job, (e, directory)): e["key"] for e in chosen if e["key"] not in have}
            while jobs:
                with db:
                    if not db.execute("UPDATE plans SET heartbeat=? WHERE id=? AND pid=? AND stop=0", (time.time(), run, me)).rowcount:
                        return
                try:
                    done = next(as_completed(jobs, timeout=5))
                except TimeoutError:
                    continue
                key = jobs.pop(done)
                try:
                    report = done.result()
                except Exception as exc:  # one broken idea must not stop the ones after it
                    error = f"{key} could not be tested: {type(exc).__name__}"
                    continue
                with db:
                    db.execute("INSERT OR IGNORE INTO results VALUES (?,?,?)", (run, report["key"], study.encode(report)))
        except Exception as exc:  # shown in the app, since the worker has no window
            error = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        finally:
            if pool:
                pool.shutdown(wait=False, cancel_futures=True)
            with db:
                db.execute("UPDATE plans SET pid=NULL, heartbeat=0, error=? WHERE id=? AND pid=?", (error, run, me))


def _spawn(run):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    subprocess.Popen([sys.executable, "-m", "trading_research.futures.lab", run], cwd=ROOT, creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def approve(run, directory=history.DIRECTORY, spawn=_spawn):
    """The owner's go-ahead for one exact plan. The app sends back the fingerprint it showed."""
    now, text, chosen = plan(directory)
    if run != now:
        raise ValueError("The plan has changed. Reload the page and read it again.")
    if not chosen:
        raise ValueError("The plan has no ideas to test.")
    moment = time.time()
    with closing(_connect(directory)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT OR IGNORE INTO plans (id,plan,approved) VALUES (?,?,?)", (run, text, moment))
        ready = db.execute("UPDATE plans SET heartbeat=?, pid=NULL, stop=0, error=NULL WHERE id=? AND heartbeat<?",
                           (moment, run, moment - STALE)).rowcount
    if ready:
        spawn(run)
    return status(directory)


def stop(directory=history.DIRECTORY):
    if _read(directory, "SELECT 1 FROM plans"):
        with closing(_connect(directory)) as db, db:
            db.execute("UPDATE plans SET stop=1, heartbeat=0")
    return status(directory)


def status(directory=history.DIRECTORY):
    """The plan and whatever has finished. Read only."""
    try:
        run, text, chosen = plan(directory)
    except (ValueError, OSError, sqlite3.Error):
        return dict(ready=False, state="no data", ideas=[], routing=False)
    row = _read(directory, "SELECT approved,heartbeat,stop,error FROM plans WHERE id=?", (run,))
    reports = {k: json.loads(r) for k, r in _read(directory, "SELECT key,report FROM results WHERE plan=?", (run,))}
    prior = json.loads(text)["prior"]
    finished = len(reports) == len(chosen)
    state = "empty" if not chosen else "waiting" if not row else "finished" if finished else "running" if row[0][1] > time.time() - STALE else "stopped"
    out = []
    for e in chosen:
        item = {k: e[k] for k in ("key", "family", "name", "rule", "reward")}
        r = reports.get(e["key"])
        if r:
            item |= dict(net=r["net"], trades=r["trades"], wins=r["wins"])
            if finished:
                checks = judge(r, prior + len(chosen))
                item |= dict(checks=[c["passed"] for c in checks], passed=all(c["passed"] for c in checks))
        out.append(item)
    return dict(ready=True, id=run, state=state, error=row[0][3] if row else None, done=len(reports), total=len(chosen), prior=prior,
                risk=RISK, limit=LIMIT, checks=CHECKS, ideas=out, routing=False)


def report(key, directory=history.DIRECTORY):
    """One finished idea with everything its page draws."""
    run, text, chosen = plan(directory)
    rows = {k: json.loads(r) for k, r in _read(directory, "SELECT key,report FROM results WHERE plan=?", (run,))}
    entry = next((e for e in chosen if e["key"] == key), None)
    if entry is None or key not in rows or len(rows) < len(chosen):
        raise ValueError("That idea has no finished report yet")
    scores = [r["sharpe"] for r in rows.values()]
    row = rows[key]
    attempted, known = json.loads(text)["prior"] + len(chosen), [s for s in scores if s is not None]
    row["checks"] = judge(row, attempted)
    row["luck"] = luck(_noise(len(row["nets"])), attempted)
    del row["nets"]
    return row | dict(name=entry["name"], rule=entry["rule"], family=entry["family"], reward=entry["reward"],
                      idea=entry.get("idea"), scores=known, attempted=attempted, limit=LIMIT,
                      firm_limit=prop.PRESETS[prop.FIRM].max_loss, routing=False)


if __name__ == "__main__":
    work(sys.argv[1])
