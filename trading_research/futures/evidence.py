"""Read-only pictures of tests that already ran, plus chart review. Runs no strategy tests and writes only your marks."""
from __future__ import annotations

from collections import defaultdict
from contextlib import closing
from functools import lru_cache
import json
import math
from pathlib import Path
import random
import sqlite3
from threading import Lock
import time

from . import history, ideas, lab, setups, study, sweep, validation

_loading = Lock()


def search(directory=history.DIRECTORY):
    """The finished Big Search, every idea included."""
    stamp = study._read(directory, "SELECT COUNT(*) FROM sweep_ideas UNION ALL SELECT COUNT(checked) FROM sweeps", ()) \
        if study._read(directory, "SELECT name FROM sqlite_master WHERE name='sweeps'", ()) else []
    return _search(str(directory), tuple(n for n, in stamp))


@lru_cache(maxsize=2)
def _search(directory, stamp):
    if not stamp or not stamp[0]:
        return dict(ready=False, routing=False)
    saved = {(r, k): json.loads(x) for r, k, x in study._read(directory, "SELECT root,key,result FROM sweep_ideas", ())}
    listed = sweep.catalogue()
    place = {ideas.key(i): n for n, i in enumerate(listed)}
    markets = {}
    for root in history.SOURCES:
        rows = [saved.get((root, ideas.key(i))) for i in listed]
        done = [m for m in rows if m]
        if not done:
            continue
        checked = study._read(directory, "SELECT checked FROM sweeps WHERE root=? AND checked IS NOT NULL ORDER BY rowid DESC LIMIT 1", (root,))
        finalists = [dict(at=place[ideas.key(r["idea"])], text=sweep.describe(r["idea"]).rstrip("."), search=round(r["search"]["net_cents"] / 100),
                          check=round(r["check"]["net_cents"] / 100), trades=r["check"]["trades"], sure=r["confidence"], passed=r["passed"])
                     for r in json.loads(checked[0][0])] if checked else []
        times, share = ("any", "morning", "midday", "afternoon"), defaultdict(list)
        for i, m in zip(listed, rows):
            if m:
                share[i["family"], i["window"], i["time_of_day"]].append(m["net_cents"] > 0)
        markets[root] = dict(
            nets=[None if m is None else round(m["net_cents"] / 100) for m in rows],  # catalogue order, 40 filters per entry rule
            good="".join("1" if m and sweep._good(m, sweep.MIN_SEARCH_TRADES) else "0" for m in rows),
            won=sum(m["net_cents"] > 0 for m in done), solid=sum(sweep._good(m, sweep.MIN_SEARCH_TRADES) for m in done),
            finalists=finalists, passed=sum(f["passed"] for f in finalists),
            heat=[[f, w, [sum(c) / len(c) if (c := share[f, w, t]) else 0 for t in times]]
                  for f in ("breakout", "trend", "reversal") for w in (15, 30, 60)])
    size = len(listed) // len(ideas.catalogue())  # filters tried on each entry rule
    exits = lambda i: f"{'small' if i['stop'] < .15 else 'large'} stop, {i['reward_r']:g}x target"
    plain = sweep.describe(listed[0]).rstrip(".")
    return dict(ready=True, markets=markets, routing=False,
                rules=[f"{sweep.describe(i).rstrip('.')}, {exits(i)}" for i in listed[::size]],
                filters=[sweep.describe(i).rstrip(".")[len(plain):].strip(", ") or "no filter" for i in listed[:size]])


def weekly(directory=history.DIRECTORY):
    """The best idea of the latest weekly study, in the same shape as a lab report."""
    rows = study._read(directory, "SELECT rowid FROM studies WHERE root='MNQ' AND report IS NOT NULL ORDER BY rowid DESC LIMIT 1", ())
    if not rows:
        raise ValueError("No finished weekly study yet")
    return _weekly(str(directory), rows[0][0])


@lru_cache(maxsize=1)
def _weekly(directory, row):
    report = json.loads(study._read(directory, "SELECT report FROM studies WHERE rowid=?", (row,))[0][0])
    s, u, n = report["stats"], report["unseen"], report["neighbors"]
    series, folds, win = report["series"], s["folds"], report["series"][report["winner"]]
    oos = [v for f in folds for v in series[f["chosen"]][f["test_start"]:f["test_end"] + 1]]
    # Same seeds and order as validation.validate, so these are the exact paths it scored.
    rng, slots = random.Random(41), [i for i, v in enumerate(win) if v]
    trades, shuffled = [win[i] for i in slots], []
    for _ in range(1000):
        rng.shuffle(trades)
        path = [0] * len(win)
        for i, v in zip(slots, trades):
            path[i] = v
        shuffled.append(path)
    rng, block, remixed = random.Random(41 ^ 0x5EED5EED), math.ceil(math.sqrt(len(win))), []
    for _ in range(1000):
        path = []
        while len(path) < len(win):
            start = rng.randrange(len(win))
            path.extend(win[(start + o) % len(win)] for o in range(block))
        remixed.append(path[:len(win)])
    drops = sorted(validation._max_drawdown(p) for p in remixed)
    bad = sorted(validation._max_drawdown(p) for p in shuffled)[949]
    if (sum(oos), bad, drops[949]) != (u["net_cents"], s["shuffle"]["p95_drawdown_cents"], s["bootstrap"]["p95_drawdown_cents"]):
        raise ValueError("The saved study does not match its own numbers")
    dates, by_year = [str(d.date) for d in _market(directory)[0]], defaultdict(int)
    log = [[dates[i], None, None, None, series[f["chosen"]][i], None] for f in folds for i in range(f["test_start"], f["test_end"] + 1)
           if series[f["chosen"]][i]] if len(dates) == len(win) else []
    for row in log:
        by_year[row[0][:4]] += row[4]
    if any(by_year[y] != r["net_cents"] for y, r in u["by_year"].items()):
        raise ValueError("The saved study does not match the price history")
    usd = lambda c: f"{'-' if c < 0 else ''}${abs(c) / 100:,.0f}"
    limit, strength, dsr = study.DRAWDOWN, s["efficiency"], s["dsr"]
    checks = (
        ("Enough trades", u["trades"] >= study.MIN_TRADES, f"{u['trades']} trades, needs {study.MIN_TRADES}"),
        ("Profit after costs", u["net_cents"] > 0, f"{usd(u['net_cents'])} on days it was not picked on"),
        ("Profit with higher costs", u["stressed_net_cents"] > 0, f"{usd(u['stressed_net_cents'])} with one extra tick per fill"),
        ("Nearby settings work", n["positive"] * 2 > n["count"], f"{n['positive']} of {n['count']} made money"),
        ("Keeps its strength", strength is not None and strength >= .5,
         "No score" if strength is None else f"Kept {strength:.0%} on new days, needs 50%"),
        ("More than luck", dsr is not None and dsr >= .95, "No score" if dsr is None else f"{dsr:.1%} sure, needs 95%"),
        ("Survives bad order", bad < limit, f"The winner alone: bad run {usd(bad)}, limit {usd(limit)}"),
        ("Survives remixed history", drops[949] < limit, f"The winner alone: bad run {usd(drops[949])}, limit {usd(limit)}"))
    scores = [v for v in s["trial_scores"].values() if v is not None]
    return dict(
        key="weekly", name=f"Best of {len(series)} weekly ideas", rule=sweep.describe(report["idea"]), family="retest", checks=[
            dict(name=a, passed=bool(b), detail=c) for a, b, c in checks],
        curve=lab.thin(oos, 260), split=None, net=u["net_cents"], stressed=u["stressed_net_cents"], trades=u["trades"],
        years=[[y, r["trades"], r["skipped"], r["net_cents"]] for y, r in u["by_year"].items()],
        nearby=[1] * n["positive"] + [-1] * (n["count"] - n["positive"]), folds=[[f["is_sharpe"], f["oos_sharpe"]] for f in folds],
        scores=scores, sharpe=s["winner_sharpe"], luck=lab.luck(scores, report["attempted"]), attempted=report["attempted"],
        paths=[lab.thin(p, 90) for p in shuffled[:60]], drops=[round(v / 100) for v in drops], limit=limit, log=log, idea=report["idea"],
        routing=False)


# Chart review: one real day at a time, the outcome hidden until you mark it. No totals, so it is not a strategy test.

def _marks(directory):
    db = sqlite3.connect(Path(directory) / "reviews.sqlite3", timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS marks (id TEXT PRIMARY KEY, mark TEXT NOT NULL, at REAL NOT NULL)")
    return db


def _reviewed(directory):
    if not (Path(directory) / "reviews.sqlite3").exists():
        return {}
    with closing(_marks(directory)) as db:
        return dict(db.execute("SELECT id,mark FROM marks"))


def _market(directory):
    with _loading:
        return setups.market("MNQ", directory)


def _card(day, context, key, directory):
    hit = setups.find(key, day.bars, context)
    if not hit:
        return None
    marks = _reviewed(directory)
    count = {m: sum(1 for i, v in marks.items() if v == m and i.endswith(":" + key)) for m in ("correct", "wrong", "unsure")}
    family, name, rule = setups.SETUPS[key][:3]
    bars = [[b.open_ticks, b.high_ticks, b.low_ticks, b.close_ticks] for b in day.bars]
    price, risk = day.bars[hit.at].close_ticks, hit.stop_ticks
    opened = day.bars[0].at
    return dict(id=f"{day.date}:{key}", setup=key, family=family, name=name, rule=rule, title=hit.title, side=hit.side, at=hit.at,
                bars=bars, marks=hit.marks, entry=price, stop=price - hit.side * risk, target=price + hit.side * 2 * risk,
                opened=opened.isoformat(), levels=[[label, level] for label, level in (
                    ("Yesterday's high", context.prior_high), ("Yesterday's low", context.prior_low), ("Overnight high", context.night_high),
                    ("Overnight low", context.night_low)) if level is not None],
                counts=count, total=len(marks), routing=False)


def next_review(setup="", directory=history.DIRECTORY, rng=random):
    """A random unmarked day where the setup appears. The bars stop at the signal and the date stays hidden."""
    choices = [k for k in setups.SETUPS if k != "odds"]  # that one needs a trained model, so there is nothing to judge by eye
    if setup and setup not in choices:
        raise ValueError("Unknown setup")
    days, contexts = _market(directory)
    done = _reviewed(directory)
    for _ in range(400):
        i, key = rng.randrange(len(days)), setup or rng.choice(choices)
        if f"{days[i].date}:{key}" in done:
            continue
        card = _card(days[i], contexts[i], key, directory)
        if card:
            card["bars"] = card["bars"][:card["at"] + 1]
            del card["opened"]
            return card
    raise ValueError("No unmarked example found")


def mark_review(day, mark, directory=history.DIRECTORY):
    """Save the mark once, then show the rest of that day."""
    if mark not in ("correct", "wrong", "unsure"):
        raise ValueError("Mark it correct, wrong or unsure")
    date, _, key = day.partition(":")
    days, contexts = _market(directory)
    i = next((i for i, d in enumerate(days) if str(d.date) == date), None)
    if i is None or key not in setups.SETUPS or not setups.find(key, days[i].bars, contexts[i]):
        raise ValueError("Unknown review")
    with closing(_marks(directory)) as db, db:
        db.execute("INSERT OR IGNORE INTO marks VALUES (?,?,?)", (day, mark, time.time()))
    return _card(days[i], contexts[i], key, directory)
