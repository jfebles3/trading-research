"""Local strategy profiles. Review notes have no effect on grading, admission or execution."""
from contextlib import closing
import csv
from io import StringIO
import json
import math
import sqlite3

from trading_research import config
from trading_research.discovery import memory, pipeline as research
from trading_research.backtest import forward, skeptic, study
from trading_research.paper import runner

REVIEWS = config.ROOT / "logs" / "strategy-reviews.sqlite3"
DECISIONS = ("Monitor", "Pause review", "Retire from review")


def reviews(restore=None):
    history = {}
    if REVIEWS.exists():
        with closing(sqlite3.connect(REVIEWS.as_uri() + "?mode=ro", uri=True)) as db:
            for key, date, decision, note, name, spec in db.execute(
                    "SELECT signal,created,decision,note,name,spec FROM reviews ORDER BY id DESC"):
                if restore and key not in history:
                    restore(name, json.loads(spec))
                history.setdefault(key, []).append(dict(time=date, decision=decision, note=note))
    return history


def annotate(profiles, payload):
    key, decision, note = (payload.get(k) for k in ("id", "decision", "note"))
    profile = next((p for p in profiles if p["id"] == key), None)
    if not profile:
        raise ValueError("Unknown strategy. Refresh the manager.")
    if decision not in DECISIONS or not isinstance(note, str) or not 1 <= len(note.strip()) <= 1200:
        raise ValueError("Choose a review decision and provide a note of up to 1,200 characters.")
    REVIEWS.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(REVIEWS)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY, signal TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP,
            decision TEXT NOT NULL, note TEXT NOT NULL, name TEXT NOT NULL, spec TEXT NOT NULL)""")
        db.execute("INSERT INTO reviews(signal,decision,note,name,spec) VALUES (?,?,?,?,?)",
                   (key, decision, note.strip(), profile["name"], json.dumps(profile["spec"])))
    return reviews()[key]


def paper_history():
    if not runner.RUNS.exists():
        return {}
    history = {}
    with closing(sqlite3.connect(runner.RUNS.as_uri() + "?mode=ro", uri=True)) as db:
        for name, day, equity, paused in db.execute(
                "SELECT strategy,session,equity,paused FROM runs ORDER BY session DESC"):
            item = history.setdefault(name, dict(date=day, equity=equity, sessions=0, paused=False))
            item["sessions"] += 1
            item["paused"] |= bool(paused)
    return history


def queue():
    path = config.ADDED.with_suffix(".sqlite3")
    if not path.exists():
        return [], [], []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        exits = []
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='exits'").fetchone():
            exits = db.execute("SELECT created,name,spec,action FROM exits ORDER BY id DESC").fetchall()
        return (db.execute("SELECT name,entry FROM candidates").fetchall(),
                db.execute("SELECT name,entry,result FROM claims").fetchall(), exits)


def metrics(rows):
    result = {}
    for row in rows:
        values = {}
        for field in ("return_pct", "drawdown_pct", "sharpe", "completed"):
            n = float(row[field]) if row.get(field) else None
            values[field] = n if n is not None and math.isfinite(n) else None
        result[row["rule"]] = values
    return result


def status(p):
    """Show operational state first. No inferred grade replaces an individual trial verdict."""
    if p["admitted"]:
        if p["portfolio_pause"] or any(r["paused"] for r in p["paper"] if r["name"] in p["admitted"]):
            return "Paper paused", "Review the drawdown pause and outstanding exits in Paper Execution."
        if not any(r["name"] in p["admitted"] for r in p["paper"]):
            return "Paper admitted", "Inspect the paper preview. No paper session is recorded yet."
        return "Paper monitoring", "Review fills, portfolio equity and risk limits in Paper Execution."
    if p["locked"] == "Reserved":
        return "Check reserved", "The one-time check was claimed. Inspect its outcome before proceeding. Do not retry."
    if p["waiting"]:
        return "Awaiting approval", "Review robustness in Shared Memory before opening the locked period once."
    trials = p["trials"]
    if trials:
        if any(t["sessions"] < t["target"] for t in trials):
            return "Forward testing", "Collect the remaining sessions and independent trades. Review each universe separately."
        outcomes = {t["result"] for t in trials}
        if outcomes == {"Passed"}:
            return "Forward passed", "Review costs and drawdowns before considering manual paper admission."
        if outcomes == {"Failed"}:
            return "Forward failed", "Inspect benchmark lead and pauses. Preserve the completed trial."
        if outcomes == {"Inconclusive"}:
            return "Inconclusive", "The trial ended without enough evidence. Preserve its original end date."
        return "Mixed results", "Review each trial separately. No combined pass was awarded."
    if p["approved"]:
        return "Approved for research", "Review the comparison and register a new forward trial."
    if p["locked"] == "Failed":
        return "Locked check failed", "The one-time check is consumed. Examine the failure before proposing a different rule."
    if p["locked"] == "Confirmed" and not p["configured"]:
        return "Removed", "Previously confirmed. The rule is no longer configured and the locked check remains consumed."
    if p["configured"]:
        if p["runs"]:
            return "Backtested", "Review the saved comparisons and freeze a prospective trial."
        return "Configured", "Run a daily comparison and review the risk settings."
    if p["exits"] and (not p["research"] or p["research"][0]["verdict"] == "Robust"):
        return p["exits"][0]["action"], "Review the recorded decision and earlier evidence. This rule is outside the active list."
    if p["research"]:
        verdict = p["research"][0]["verdict"]
        if verdict == "Robust":
            return "Outside queue", "No pending approval. Review the experiment history before considering a retest."
        return verdict, "Inspect the failed checks and record a hypothesis before changing the signal."
    return "Historical", "Review the saved settings. This signal is no longer configured."


def profiles(cfg, folders):
    items = {}

    def profile(name, spec):
        key = research.identity(spec)
        if key not in items:
            items[key] = dict(id=key, name=name, aliases=[], spec=spec, family=memory.family(spec),
                              configured=[], approved=False, waiting=False, locked=None,
                              research=[], trials=[], runs=[], admitted=[], paper=[], exits=[], portfolio_pause=False)
        p = items[key]
        if name != p["name"] and name not in p["aliases"]:
            p["aliases"].append(name)
        return p

    paper = paper_history()
    for name, spec in cfg["strategies"].items():
        p = profile(name, spec)
        p["configured"].append(name)
        p["approved"] |= name in cfg.get("added", [])
        if name in cfg.get("paper", {}).get("strategies", []):
            p["admitted"].append(name)
            p["portfolio_pause"] = paper.get(runner.PORTFOLIO, {}).get("paused", False)
        if name in paper:
            p["paper"].append(dict(name=name, **paper[name]))

    log = list(skeptic.history())
    waiting, claims, exits = queue()
    for created, name, spec, action in exits:
        profile(name, json.loads(spec))["exits"].append(dict(time=created, name=name, action=action))
    for name, entry in waiting:
        record = json.loads(entry)
        profile(name, record["spec"])["waiting"] = True
        if record not in log:
            log.append(record)
    for name, entry, result in claims:
        original = json.loads(entry)
        outcome = json.loads(result) if result else None
        p = profile(name, original["spec"])
        p["locked"] = outcome["verdict"] if outcome else "Reserved"
        for record in [original, outcome]:
            if record and record not in log:
                log.append(record)
    for e in sorted(log, key=lambda r: r.get("time", ""), reverse=True):
        p = profile(e["name"], e["spec"])
        locked = any(c["check"] == "Locked years" for c in e["checks"])
        if locked and not p["locked"]:
            p["locked"] = e["verdict"]
        p["research"].append(dict(name=e["name"], time=e.get("time"), group=e["group"], origin=research.origin(e),
                                  verdict=e["verdict"], checks=e["checks"], note=e.get("note"),
                                  locked=locked, settings=len(e["settings"]), spec=e["spec"]))

    for key, path in folders.items():
        meta = json.loads((path / "settings.json").read_text(encoding="utf8"))
        with (path / "summary.csv").open(encoding="utf-8-sig", newline="") as stream:
            scores = metrics(csv.DictReader(stream))
        for name, spec in study.strategies(meta["plan"]).items():
            if name in scores:
                profile(name, spec)["runs"].append(dict(id=key, name=name, universe=meta["universe"],
                    risk=meta["risk_profile"], start=meta["start"], end=meta["end"],
                    source=meta.get("csv_origin") or meta["price_source"], final=bool(meta.get("final_check")),
                    **scores[name]))

    for key, trial in forward.trials().items():
        latest = forward.latest(key) or {}
        grades = {v["Strategy"]: v for v in latest.get("verdicts", [])}
        scores = metrics(csv.DictReader(StringIO(latest.get("summary", ""))))
        for name, spec in study.strategies(trial["plan"]).items():
            grade = grades.get(name, {})
            n = trial["sessions"]
            profile(name, spec)["trials"].append(dict(id=key, name=name, universe=trial["universe"],
                risk=trial["risk"], start=trial["dates"][-n], end=trial["dates"][-1], through=latest.get("end"),
                target=n, sessions=latest.get("sessions", 0), trades=grade.get("Separate trades", 0),
                required=trial["minimum"][name], result=grade.get("Result", "Registered"),
                lead=grade.get("Lead (pp)"), paused=grade.get("Paused"), control=trial["control"].get(name),
                benchmarks=trial["benchmarks"], **scores.get(name, {})))

    notes = reviews(profile)
    for p in items.values():
        p["reviews"] = notes.get(p["id"], [])
        p["status"], p["next"] = status(p)
    return sorted(items.values(), key=lambda p: (not p["admitted"], not p["waiting"], not p["configured"],
                                                 not p["trials"], p["name"].casefold()))
