"""Frozen futures development study, cumulative trial count and the evidence ladder.

Nothing here opens locked data, connects to a feed or routes orders.
"""
from collections import namedtuple
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
from statistics import median

from . import history, ideas as rules
from .contracts import contract
from .risk import run_session
from .validation import _max_drawdown, validate

CAPITAL = 500_000
RISK = 5_000
DRAWDOWN = 100_000
WARMUP = 20
TRAIN = 504
TEST = 63
PURGE = 1
MIN_TRADES = 100
MIN_PAPER = 60
# Spread is measured over one year. Fees and margin are rounded up from public broker pages. Slippage is a guess.
COSTS = {"MNQ": dict(margin_cents=485_000, fee_cents=100, slippage_ticks=1, spread_ticks=2),
         "MGC": dict(margin_cents=250_000, fee_cents=130, slippage_ticks=1, spread_ticks=2)}
ENGINE = ("study", "ideas", "history", "risk", "validation", "replay", "contracts")
SKIPPED = "risk_or_capital_limit"
SCHEMA = """
CREATE TABLE IF NOT EXISTS studies (id TEXT PRIMARY KEY, root TEXT NOT NULL, registration TEXT NOT NULL,
    attempted INTEGER NOT NULL, report TEXT);
CREATE TABLE IF NOT EXISTS trials (root TEXT NOT NULL, key TEXT NOT NULL, label TEXT NOT NULL,
    spec TEXT NOT NULL, study TEXT NOT NULL, PRIMARY KEY(root,key));
CREATE TABLE IF NOT EXISTS stages (root TEXT NOT NULL, key TEXT NOT NULL, stage TEXT NOT NULL,
    evidence TEXT NOT NULL, PRIMARY KEY(root,key,stage));
CREATE TABLE IF NOT EXISTS sweeps (id TEXT PRIMARY KEY, root TEXT NOT NULL, registration TEXT NOT NULL,
    heartbeat REAL NOT NULL DEFAULT 0, began REAL NOT NULL DEFAULT 0, base INTEGER NOT NULL DEFAULT 0, pid INTEGER,
    stop INTEGER NOT NULL DEFAULT 0, shortlist TEXT, checked TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS sweep_ideas (sweep TEXT NOT NULL, root TEXT NOT NULL, key TEXT NOT NULL,
    outcome TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(sweep,key));
CREATE TRIGGER IF NOT EXISTS sweep_ideas_lock BEFORE UPDATE ON sweep_ideas
BEGIN SELECT RAISE(ABORT,'immutable sweep'); END;
CREATE TRIGGER IF NOT EXISTS sweep_ideas_keep BEFORE DELETE ON sweep_ideas
BEGIN SELECT RAISE(ABORT,'immutable sweep'); END;
CREATE TRIGGER IF NOT EXISTS sweeps_lock BEFORE UPDATE ON sweeps
WHEN NEW.id IS NOT OLD.id OR NEW.root IS NOT OLD.root OR NEW.registration IS NOT OLD.registration
  OR (OLD.shortlist IS NOT NULL AND NEW.shortlist IS NOT OLD.shortlist)
  OR (OLD.checked IS NOT NULL AND NEW.checked IS NOT OLD.checked)
BEGIN SELECT RAISE(ABORT,'immutable sweep'); END;
CREATE TRIGGER IF NOT EXISTS sweeps_keep BEFORE DELETE ON sweeps
BEGIN SELECT RAISE(ABORT,'immutable sweep'); END;
CREATE TRIGGER IF NOT EXISTS trials_lock BEFORE UPDATE ON trials
BEGIN SELECT RAISE(ABORT,'immutable trials'); END;
CREATE TRIGGER IF NOT EXISTS trials_keep BEFORE DELETE ON trials
BEGIN SELECT RAISE(ABORT,'immutable trials'); END;
CREATE TRIGGER IF NOT EXISTS stages_lock BEFORE UPDATE ON stages
BEGIN SELECT RAISE(ABORT,'immutable stages'); END;
CREATE TRIGGER IF NOT EXISTS stages_keep BEFORE DELETE ON stages
BEGIN SELECT RAISE(ABORT,'immutable stages'); END;
CREATE TRIGGER IF NOT EXISTS studies_lock BEFORE UPDATE ON studies
WHEN OLD.report IS NOT NULL OR NEW.id IS NOT OLD.id OR NEW.registration IS NOT OLD.registration
  OR NEW.attempted IS NOT OLD.attempted OR NEW.root IS NOT OLD.root
BEGIN SELECT RAISE(ABORT,'immutable study'); END;
CREATE TRIGGER IF NOT EXISTS studies_keep BEFORE DELETE ON studies
BEGIN SELECT RAISE(ABORT,'immutable study'); END;
"""


def encode(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def units(days):
    """Median day range in ticks over the previous WARMUP days, for days[WARMUP:]."""
    spans = [max(b.high_ticks for b in d.bars) - min(b.low_ticks for b in d.bars) for d in days]
    return [median(spans[i - WARMUP:i]) for i in range(WARMUP, len(days))]


Context = namedtuple("Context", "unit jump drift calm")


def contexts(days):
    """What is known at each open for days[WARMUP:]. A contract change is never read as a price move."""
    bars = [d.bars for d in days]
    joined = [i > 0 and bars[i][0].symbol == bars[i - 1][0].symbol for i in range(len(days))]
    steps = [b[-1].close_ticks - (bars[i - 1][-1].close_ticks if joined[i] else b[0].open_ticks)
             for i, b in enumerate(bars)]
    out = []
    for i, unit in enumerate(units(days), WARMUP):
        before = bars[i - 1]
        span = max(b.high_ticks for b in before) - min(b.low_ticks for b in before)
        jump = bars[i][0].open_ticks - before[-1].close_ticks if joined[i] else None
        out.append(Context(unit, jump, sum(steps[i - WARMUP:i]), span <= unit))
    return out


def trade(day, idea, at):
    unit = at.unit
    signals = rules.signals(idea, day.bars, unit, rules.sides(idea, **at._asdict()))
    if not any(signals):
        return {"net_cents": 0, "fills": [], "reason": "no_signal"}
    return run_session(day.bars, signals, stop_ticks=max(1, round(idea["stop"] * unit)),
                       reward_r=idea["reward_r"], mode=idea["mode"], capital_cents=CAPITAL,
                       risk_cents=RISK, max_hold=len(day.bars), **COSTS[contract(day.bars[0].symbol).root])


def _extra_tick(result):
    return sum(abs(f["quantity"]) * contract(f["symbol"]).tick_cents for f in result["fills"])


def _costs(result):
    total = 0
    for f in result["fills"]:
        market = contract(f["symbol"])
        c = COSTS[market.root]
        ticks = c["slippage_ticks"] + (c["spread_ticks"] + 1) // 2
        total += f["fee_cents"] + abs(f["quantity"]) * ticks * market.tick_cents
    return total


def _outcome(results):
    """Coarse lesson only. Exact results never go back to the idea maker."""
    net = sum(r["net_cents"] for r in results)
    if sum(bool(r["fills"]) for r in results) < MIN_TRADES:
        return "too few trades"
    if net > 0:
        return "made money after costs"
    return "made money before costs only" if net + sum(map(_costs, results)) > 0 else "lost money before costs"


def _constants():
    return dict(CAPITAL=CAPITAL, RISK=RISK, DRAWDOWN=DRAWDOWN, WARMUP=WARMUP, TRAIN=TRAIN, TEST=TEST,
                PURGE=PURGE, MIN_TRADES=MIN_TRADES, MIN_PAPER=MIN_PAPER, COSTS=COSTS)


def evaluate(root, days, all_ideas, *, attempted):
    days = list(days)
    for before, day in zip([None] + days, days):
        if day.date >= history.PROTECTED:
            raise ValueError("Protected day refused")
        if before is not None and day.date <= before.date:
            raise ValueError("Days must be strictly increasing")
    labels = {rules.label(i): i for i in all_ideas}
    if len(labels) != len(all_ideas):
        raise ValueError("Idea labels must be unique")
    scale, used = contexts(days), days[WARMUP:]
    series, outcomes = {}, {}
    for name, idea in sorted(labels.items()):
        results = [trade(d, idea, c) for d, c in zip(used, scale)]
        series[name], outcomes[name] = [r["net_cents"] for r in results], _outcome(results)
    stats = validate(series, train=TRAIN, test=TEST, purge=PURGE, attempted=attempted)
    winner = stats["winner"]
    unseen, oos, stressed, signals, skipped, trades, by_year = [], [], 0, 0, 0, 0, {}
    for fold in stats["folds"]:
        window = range(fold["test_start"], fold["test_end"] + 1)
        unseen.extend(window)
        for i in window:
            r = trade(used[i], labels[fold["chosen"]], scale[i])
            oos.append(r["net_cents"])
            stressed += r["net_cents"] - _extra_tick(r)
            row = by_year.setdefault(str(used[i].date.year), dict(net_cents=0, trades=0, skipped=0))
            row["net_cents"] += r["net_cents"]
            row["trades"] += bool(r["fills"])
            row["skipped"] += r["reason"] == SKIPPED
            trades += bool(r["fills"])
            skipped += r["reason"] == SKIPPED
            signals += r["reason"] != "no_signal"
    if oos != stats["oos"]:
        raise ValueError("Unseen replay does not reconcile with validation")
    near = rules.neighbors(labels[winner])
    positive = sum(sum(trade(used[i], n, scale[i])["net_cents"] for i in unseen) > 0 for n in near)
    net, reasons = sum(oos), []
    for ok, text in (
        (trades >= MIN_TRADES, f"Only {trades} unseen trades, need {MIN_TRADES}."),
        (net > 0, "Unseen result is not positive."),
        (stressed > 0, "Result is not positive with one extra tick of cost per fill."),
        (positive * 2 > len(near), f"Only {positive} of {len(near)} nearby settings are positive."),
        (stats["efficiency"] is not None and stats["efficiency"] >= 0.5,
         "Walk-forward efficiency is below 0.5 or missing."),
        (stats["dsr"] is not None and stats["dsr"] >= 0.95, "Deflated Sharpe probability is below 0.95 or missing."),
        (stats["shuffle"]["p95_drawdown_cents"] < DRAWDOWN, "Shuffled drawdown is not below the limit."),
        (stats["bootstrap"]["p95_drawdown_cents"] < DRAWDOWN, "Bootstrap drawdown is not below the limit."),
    ):
        if not ok:
            reasons.append(text)
    folds = [{k: v for k, v in f.items() if k not in ("trial_scores", "selection")} for f in stats["folds"]]
    report = dict(
        verdict="Rejected" if reasons else "Passed development", reasons=reasons, root=root,
        winner=winner, winner_key=rules.key(labels[winner]), idea=labels[winner], attempted=attempted,
        days=len(days), first=str(days[0].date), last=str(days[-1].date),
        unseen=dict(net_cents=net, stressed_net_cents=stressed, trades=trades, skipped=skipped,
                    signals=signals, drawdown_cents=_max_drawdown(oos), by_year=by_year),
        neighbors=dict(count=len(near), positive=positive),
        stats={k: v for k, v in stats.items() if k not in ("folds", "oos")} | dict(folds=folds),
        series=series, outcomes=outcomes, constants=_constants(), synthetic=False, routing=False)
    return json.loads(encode(report))


def _engine():
    here = Path(__file__).parent
    return {n: hashlib.sha256((here / f"{n}.py").read_bytes()).hexdigest() for n in ENGINE}


def _connect(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(directory / "studies.sqlite3", timeout=10)
    try:
        db.executescript(SCHEMA)
        return db
    except Exception:
        db.close()
        raise


def _read(directory, sql, values):
    path = Path(directory) / "studies.sqlite3"
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
        return db.execute(sql, values).fetchall()


def tested(root, directory):
    return {label for (label,) in _read(directory, "SELECT label FROM trials WHERE root=?", (root,))}


def trials(root, directory):
    """Every logged idea for a market, as {key: idea}."""
    return {key: rules.check(json.loads(spec))
            for key, spec in _read(directory, "SELECT key,spec FROM trials WHERE root=?", (root,))}


def lessons(root, directory):
    """Tested labels with the coarse outcome from the latest report, or None."""
    latest = _read(directory, "SELECT report FROM studies WHERE root=? AND report IS NOT NULL "
                              "ORDER BY rowid DESC LIMIT 1", (root,))
    outcomes = json.loads(latest[0][0]).get("outcomes", {}) if latest else {}
    return {label: outcomes.get(label) for label in tested(root, directory)}


def run(root, *, proposals=None, directory=history.DIRECTORY):
    """Test every idea ever logged for this market plus the new ones, so old tries stay in the selection."""
    pool = {rules.key(i): i for i in rules.merge(proposals)} | trials(root, directory)
    checked = [pool[k] for k in sorted(pool)]
    frozen = encode(dict(root=root, archive=history.fingerprint(root, directory), ideas=checked,
                         constants=_constants(), engine=_engine()))
    study = digest(frozen)
    with closing(_connect(directory)) as db:
        saved = db.execute("SELECT report FROM studies WHERE id=?", (study,)).fetchone()
        if saved and saved[0]:
            return json.loads(saved[0])
        with db:
            db.execute("BEGIN IMMEDIATE")
            for idea in checked:
                db.execute("INSERT OR IGNORE INTO trials VALUES (?,?,?,?,?)",
                           (root, rules.key(idea), rules.label(idea), encode(idea), study))
            (count,) = db.execute("SELECT COUNT(*) FROM (SELECT key FROM trials WHERE root=? UNION "
                                  "SELECT key FROM sweep_ideas WHERE root=?)", (root, root)).fetchone()
            db.execute("INSERT OR IGNORE INTO studies VALUES (?,?,?,?,NULL)", (study, root, frozen, count))
        (attempted,) = db.execute("SELECT attempted FROM studies WHERE id=?", (study,)).fetchone()
        days, rejected = history.load(root, directory)
        report = evaluate(root, days, checked, attempted=attempted)
        report.update(id=study, rejected=[[str(d), why] for d, why in rejected])
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE studies SET report=? WHERE id=? AND report IS NULL", (encode(report), study))
            return json.loads(db.execute("SELECT report FROM studies WHERE id=?", (study,)).fetchone()[0])


def _verdicts(db, root, key):
    rows = db.execute("SELECT report FROM studies WHERE root=? AND report IS NOT NULL", (root,))
    return [r["verdict"] for r in map(json.loads, (t for (t,) in rows)) if r.get("winner_key") == key]


def _stage(db, root, key, stage):
    row = db.execute("SELECT evidence FROM stages WHERE root=? AND key=? AND stage=?", (root, key, stage)).fetchone()
    return json.loads(row[0]) if row else None


def _put(db, root, key, stage, evidence):
    try:
        with db:
            db.execute("INSERT INTO stages VALUES (?,?,?,?)", (root, key, stage, encode(evidence)))
    except sqlite3.IntegrityError:
        raise ValueError(f"The {stage} stage is already recorded") from None


def record_final(directory, root, key, *, passed, evidence):
    if type(passed) is not bool:
        raise ValueError("passed must be a boolean")
    with closing(_connect(directory)) as db:
        if "Passed development" not in _verdicts(db, root, key):
            raise ValueError("Only an idea that passed development may take the final exam")
        _put(db, root, key, "final", dict(passed=passed, evidence=evidence))


def record_paper(directory, root, key, *, sessions, net_cents):
    if type(sessions) is not int or type(net_cents) is not int or sessions < MIN_PAPER or net_cents <= 0:
        raise ValueError(f"Pretend trading needs at least {MIN_PAPER} sessions and a positive net")
    with closing(_connect(directory)) as db:
        final = _stage(db, root, key, "final")
        if not final or not final["passed"]:
            raise ValueError("A passed final exam is required first")
        _put(db, root, key, "paper", dict(sessions=sessions, net_cents=net_cents))


def next_step(directory, root, key):
    with closing(_connect(directory)) as db:
        verdicts = _verdicts(db, root, key)
        if "Passed development" not in verdicts:
            return "rejected" if verdicts else "development"
        final = _stage(db, root, key, "final")
        if final is None:
            return "final exam"
        if not final["passed"]:
            return "rejected"
        return "owner review" if _stage(db, root, key, "paper") else "pretend trading"
