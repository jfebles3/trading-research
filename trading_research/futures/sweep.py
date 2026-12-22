"""Big search: test a wide fixed rule list on early years, then check a short list once on later years.

The app starts one background worker per market. Every result is saved, so a stopped search continues
where it left off. Nothing here opens protected data, calls an AI, buys data or places orders.
"""
from contextlib import closing
from datetime import date
import hashlib
from itertools import combinations
import json
import math
import os
from pathlib import Path
from statistics import NormalDist
import subprocess
import sys
import time

from . import history, ideas as rules, study
from .validation import _max_drawdown, _moments, _sharpe

CHECK_FROM = date(2021, 12, 21)  # search uses earlier days, the check uses this day up to history.PROTECTED
SHORTLIST = 5
PROBES = 50  # only this many of the best rules are considered for the short list
MIN_SEARCH_TRADES = 60
MIN_CHECK_TRADES = 30
CONFIDENCE = 0.95  # chance the check result is not luck, shared across the short list
STALE = 120  # seconds without a heartbeat before a worker counts as gone
ROOT = Path(__file__).resolve().parents[2]


class Stopped(Exception):
    pass


def catalogue():
    """The 72 starting rules, each with no filter, every single filter and every pair of filters."""
    options = [{}]
    for size in (1, 2):
        for names in combinations(rules.FILTERS, size):
            picks = [{}]
            for name in names:
                picks = [{**p, name: v} for p in picks for v in rules.FILTERS[name] if v != "any"]
            options += picks
    return [rules.check({**base, **extra}) for base in rules.catalogue() for extra in options]


def _registration(root, directory):
    engine = study._engine() | {"sweep": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    text = study.encode(dict(root=root, archive=history.fingerprint(root, directory), engine=engine,
                             constants=study._constants(), check_from=str(CHECK_FROM),
                             ideas=[rules.key(i) for i in catalogue()]))
    return study.digest(text), text


def _measure(days, contexts, idea):
    results = [study.trade(d, idea, c) for d, c in zip(days, contexts)]
    nets = [r["net_cents"] for r in results]
    return dict(net_cents=sum(nets), trades=sum(bool(r["fills"]) for r in results),
                stressed_net_cents=sum(nets) - sum(map(study._extra_tick, results)),
                sharpe=_sharpe(nets), drawdown_cents=_max_drawdown(nets), outcome=study._outcome(results)), nets


def _confidence(nets):
    """Probability that the true daily average is above zero, allowing for skew and fat tails."""
    score, moments = _sharpe(nets), _moments(nets)
    if score is None or moments is None:
        return 0.0
    skew, kurtosis = moments
    spread = 1 - skew * score + (kurtosis - 1) / 4 * score * score
    return NormalDist().cdf(score * math.sqrt(len(nets) - 1) / math.sqrt(spread)) if spread > 0 else 0.0


def _good(m, trades):
    return m["trades"] >= trades and m["net_cents"] > 0 and m["stressed_net_cents"] > 0


def shortlist(days, contexts, measured, beat):
    """Best rules whose nearby versions mostly made money too. One per kind of rule, so copies cannot fill it."""
    ranked = sorted((m for m in measured if _good(m[1], MIN_SEARCH_TRADES) and m[1]["sharpe"] is not None),
                    key=lambda m: (-m[1]["sharpe"], rules.label(m[0])))
    out, kinds = [], set()
    for idea, m in ranked[:PROBES]:
        kind = (idea["family"], *(idea[f] for f in rules.FILTERS))
        if kind in kinds:
            continue
        near = rules.neighbors(idea)
        positive = 0
        for other in near:
            beat()
            positive += _measure(days, contexts, other)[0]["net_cents"] > 0
        if positive * 2 > len(near):
            kinds.add(kind)
            out.append(dict(idea=idea, search=m, near=len(near), near_positive=positive))
        if len(out) == SHORTLIST:
            break
    return out


def check(days, contexts, short, beat=lambda: None):
    out = []
    for row in short:
        beat()
        m, nets = _measure(days, contexts, row["idea"])
        sure = _confidence(nets)
        need = 1 - (1 - CONFIDENCE) / len(short)
        reasons = [text for ok, text in (
            (m["trades"] >= MIN_CHECK_TRADES, f"only {m['trades']} trades, needs {MIN_CHECK_TRADES}"),
            (m["net_cents"] > 0, "lost money"),
            (m["stressed_net_cents"] > 0, "lost money with slightly higher costs"),
            (sure >= need, "too likely to be luck"),
            (m["drawdown_cents"] < study.DRAWDOWN, "losing stretch too deep"),
        ) if not ok]
        out.append(dict(**row, check=m, confidence=sure, needed=need, passed=not reasons, reasons=reasons))
    return out


def work(root, directory=history.DIRECTORY):
    """Run or continue one market. Exits quietly if stopped or replaced by a newer worker."""
    run, _ = _registration(root, directory)
    me = os.getpid()
    with closing(study._connect(directory)) as db:
        with db:
            if not db.execute("UPDATE sweeps SET pid=? WHERE id=? AND pid IS NULL AND stop=0", (me, run)).rowcount:
                return

        def beat():
            with db:
                if not db.execute("UPDATE sweeps SET heartbeat=? WHERE id=? AND pid=? AND stop=0",
                                  (time.time(), run, me)).rowcount:
                    raise Stopped

        error = None
        try:
            days, _ = history.load(root, directory)
            contexts, days = study.contexts(days), days[study.WARMUP:]
            split = sum(d.date < CHECK_FROM for d in days)
            pool = catalogue()
            saved = {k: json.loads(m) for k, m in db.execute("SELECT key,result FROM sweep_ideas WHERE sweep=?", (run,))}
            for idea in pool:
                key = rules.key(idea)
                if key not in saved:
                    beat()
                    saved[key] = _measure(days[:split], contexts[:split], idea)[0]
                    with db:
                        db.execute("INSERT OR IGNORE INTO sweep_ideas VALUES (?,?,?,?,?)",
                                   (run, root, key, saved[key]["outcome"], study.encode(saved[key])))
            (short,) = db.execute("SELECT shortlist FROM sweeps WHERE id=?", (run,)).fetchone()
            if short is None:
                short = study.encode(shortlist(days[:split], contexts[:split],
                                               [(i, saved[rules.key(i)]) for i in pool], beat))
                with db:
                    db.execute("UPDATE sweeps SET shortlist=? WHERE id=?", (short, run))
            beat()
            _refuse_reuse(db, root, run)
            checked = check(days[split:], contexts[split:], json.loads(short), beat)
            with db:
                db.execute("BEGIN IMMEDIATE")
                _refuse_reuse(db, root, run)  # another run may have finished while this one was checking
                db.execute("UPDATE sweeps SET checked=? WHERE id=? AND checked IS NULL", (study.encode(checked), run))
        except Stopped:
            pass
        except Exception as exc:  # shown in the app, since the worker has no window
            error = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        with db:
            db.execute("UPDATE sweeps SET heartbeat=0, pid=NULL, error=? WHERE id=? AND pid=?", (error, run, me))


def _refuse_reuse(db, root, run):
    if db.execute("SELECT 1 FROM sweeps WHERE root=? AND id<>? AND checked IS NOT NULL", (root, run)).fetchone():
        raise ValueError("The check years were already used by an earlier big search.")


def _spawn(root):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    subprocess.Popen([sys.executable, "-m", "trading_research.futures.sweep", root], cwd=ROOT, creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def start(directory=history.DIRECTORY, spawn=_spawn):
    spawns, refused = [], None
    for root in history.SOURCES:
        run, text = _registration(root, directory)
        now = time.time()
        try:
            with closing(study._connect(directory)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                _refuse_reuse(db, root, run)
                db.execute("UPDATE sweeps SET stop=1, heartbeat=0 WHERE root=? AND id<>? AND checked IS NULL", (root, run))
                db.execute("INSERT OR IGNORE INTO sweeps (id,root,registration) VALUES (?,?,?)", (run, root, text))
                (have,) = db.execute("SELECT COUNT(*) FROM sweep_ideas WHERE sweep=?", (run,)).fetchone()
                ready = db.execute("UPDATE sweeps SET heartbeat=?, began=?, base=?, pid=NULL, stop=0, error=NULL "
                                   "WHERE id=? AND checked IS NULL AND heartbeat<?", (now, now, have, run, now - STALE)).rowcount
        except ValueError as exc:  # one market refused must not block the other
            refused = refused or exc
            continue
        if ready:
            spawns.append(root)
    for root in spawns:
        spawn(root)
    if refused:
        raise refused
    return status(directory)


def stop(directory=history.DIRECTORY):
    if study._read(directory, "SELECT name FROM sqlite_master WHERE name='sweeps'", ()):
        with closing(study._connect(directory)) as db, db:
            db.execute("UPDATE sweeps SET stop=1, heartbeat=0 WHERE checked IS NULL")
    return status(directory)


def describe(idea):
    """Plain-English version of a rule for the app."""
    w = idea["window"]
    text = {"trend": f"Follow a strong {w}-minute move", "reversal": f"Bet against a stretch away from the {w}-minute average",
            "breakout": f"Follow a break out of the first {w} minutes' range"}[idea["family"]]
    text += {"any": "", "morning": ", first two hours only", "midday": ", midday only",
             "afternoon": ", afternoon only"}[idea["time_of_day"]]
    text += {"any": "", "with": ", same way as the overnight jump", "against": ", opposite to the overnight jump"}[idea["overnight_jump"]]
    text += {"any": "", "with": ", same way as the 20-day trend", "against": ", opposite to the 20-day trend"}[idea["bigger_trend"]]
    text += {"any": "", "calm": ", after a calm day", "wild": ", after a wild day"}[idea["yesterday"]]
    return text + "."


def status(directory=history.DIRECTORY):
    """Read-only progress and results. Never creates files or starts work."""
    markets, now = [], time.time()
    has = study._read(directory, "SELECT name FROM sqlite_master WHERE name='sweeps'", ())
    for root in history.SOURCES:
        rows = study._read(directory, "SELECT id,heartbeat,began,base,stop,shortlist,checked,error FROM sweeps "
                                      "WHERE root=? ORDER BY rowid DESC LIMIT 1", (root,)) if has else []
        out = dict(root=root, state="ready", done=0, total=len(rules.catalogue()) * 40, minutes_left=None,
                   outcomes={}, stage="search", results=[], error=None)
        if rows:
            run, heartbeat, began, base, stopped, short, checked, error = rows[0]
            out["outcomes"] = dict(study._read(directory, "SELECT outcome,COUNT(*) FROM sweep_ideas WHERE sweep=? "
                                                          "GROUP BY outcome", (run,)))
            out["done"], out["error"] = sum(out["outcomes"].values()), error
            alive = heartbeat > now - STALE
            out["state"] = "finished" if checked else "running" if alive else "stopped"
            out["stage"] = "check" if short or out["done"] >= out["total"] else "search"
            fresh = out["done"] - base
            if alive and fresh >= 20:
                out["minutes_left"] = math.ceil((now - began) / fresh * (out["total"] - out["done"]) / 60)
            out["results"] = [dict(text=describe(r["idea"]), label=rules.label(r["idea"]), passed=r["passed"],
                                   reasons=r["reasons"], search=r["search"]["net_cents"], check=r["check"]["net_cents"],
                                   search_trades=r["search"]["trades"], check_trades=r["check"]["trades"])
                              for r in json.loads(checked or "[]")]
        markets.append(out)
    return dict(routing=False, markets=markets)


if __name__ == "__main__":
    work(sys.argv[1])
