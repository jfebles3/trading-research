"""Both daily-equity generators submit to this single validation and approval boundary."""
import ast
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import sqlite3
import subprocess
import sys
from threading import Event, Lock, Thread

from trading_research import config
from trading_research.discovery import memory, registry
from trading_research.backtest import skeptic, study
from trading_research.strategies import daily, formula

progress = {}
STOP = Event()
SOURCES = ("Local quant", "Claude")


def tag(source):
    return f"[Discovery v1 | {source}] "


def origin(entry):
    return next((s for s in SOURCES if (entry.get("note") or "").startswith(tag(s))), "Unattributed")


group = config.research_group


def state(cfg, passes, want):
    waiting = candidates()
    log = skeptic.history()
    count = sum(len(e["settings"]) for e in log if not any(r["check"] == "Locked years" for r in e["checks"]))
    for e in [*waiting.values(), *log]:
        e["origin"] = origin(e)
        if "p_value" in e:
            adjusted = min(1., e["p_value"] * max(1, count))
            e["confidence"] = f"Adjusted p = {adjusted:.4g} across {count} settings"
    return dict(memory=memory.build(cfg, group(cfg), memory.public(log)), settings_count=count,
                added={n: cfg["strategies"][n] for n in cfg.get("added", [])}, candidates=waiting,
                progress=dict(progress, results=progress.get("results", [])[::-1]), log=log[::-1],
                passes=passes, want=want, group=group(cfg), lockbox=cfg["study"]["lockbox_start"])


def identity(spec):
    """Ignore display names, whitespace, parameter names and grading criteria."""
    value = study.setting(spec)
    if spec["type"] == "formula":
        class Resolve(ast.NodeTransformer):
            def visit_Name(self, node):
                return ast.Constant(spec[node.id]) if type(spec.get(node.id)) is int else node
        value = json.dumps([ast.dump(Resolve().visit(t)) for t in formula.parse(spec["formula"])])
    return hashlib.sha256(value.encode()).hexdigest()


def trial(name, spec, note, origin="Claude"):
    """Limit each offline sweep to ten minutes. Only validated data goes to the worker."""
    try:
        done = subprocess.run([sys.executable, "-m", "trading_research.discovery.worker"],
                              input=json.dumps(dict(name=name, spec=spec, note=note, origin=origin)),
                              capture_output=True, text=True, encoding="utf8", timeout=600, cwd=config.ROOT,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise ValueError(f"Testing {name} took over 10 minutes.") from None
    if done.returncode:
        raise ValueError(f"Testing {name} failed: " + (done.stderr.strip().splitlines() or ["no output"])[-1])
    return json.loads(done.stdout.strip().splitlines()[-1])


def candidates():
    return registry.waiting()


def review(cfg, spec, hypothesis, history):
    """Check the entire group history before paying for another offline sweep."""
    key, shape = identity(spec), memory.structure(spec)
    related = None
    for e in reversed(memory.public(history)):
        if e["group"] != group(cfg):
            continue
        if identity(e["spec"]) == key:
            if e.get("snapshot"):
                try:
                    skeptic.verify(cfg, e, group(cfg))
                except ValueError as exc:
                    if "Retest before approval" in str(exc):
                        return "Retest after a change to the frozen inputs."
                    raise
            raise ValueError(f"Already tested as {e['name']} in {group(cfg)}. Propose a different signal.")
        if related is None and memory.structure(e["spec"]) == shape:
            related = e
    if related:
        prior = related["name"]
        if not hypothesis:
            raise ValueError(f"Same signal structure as {prior}. Change the signal or supply a testable hypothesis.")
        return f"Similar structure to {prior}."
    return ""


def submit(cfg, name, spec, note, hypothesis, evaluate):
    """Only server-side generators can supply rules. A robust result still needs human review."""
    # Serialize the history check through candidate publication across CLI and desktop.
    # A separate SQLite lock leaves the experiment journal readable and writable by the worker.
    lock = config.ADDED.parent / "discovery-lock.sqlite3"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(lock, timeout=0)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                raise
            raise RuntimeError("Another research process is evaluating a proposal.") from exc
        return _evaluate(cfg, name, spec, note, hypothesis, evaluate)


def _evaluate(cfg, name, spec, note, hypothesis, evaluate):
    if name in cfg["strategies"]:
        raise ValueError("Strategy name is already configured.")
    daily.warmup(spec)
    key = identity(spec)
    with registry.transaction() as db:
        registry.check_available(db, key, name)
    history = skeptic.history()
    if any(any(r["check"] == "Locked years" for r in e["checks"]) and identity(e["spec"]) == key
           for e in history):
        raise ValueError("This strategy already used its locked years.")
    relation = review(cfg, spec, hypothesis, history)
    if hypothesis:
        note += " Hypothesis: " + hypothesis
    if relation:
        note += " " + relation
    entry = evaluate(name, spec, note)
    if entry["verdict"] == "Robust":
        with registry.transaction() as db:
            registry.check_available(db, key, name)
            db.execute("INSERT INTO candidates VALUES (?,?,?)", (name, key, json.dumps(entry)))
    return entry


_launch = Lock()


def launch(source, task):
    with _launch:
        if progress.get("running"):
            raise ValueError("A research run is already going.")
        STOP.clear()
        progress.update(source=source, running=True, step="Starting", error="", results=[])

        def work():
            try:
                task(STOP)
            except Exception as exc:
                progress["error"] = str(exc)
            finally:
                progress["running"] = False

        Thread(target=work, name="research", daemon=True).start()


def approve(name):
    cfg = config.load()
    entry = candidates().get(name)
    if entry is None:
        raise ValueError("Candidate was already processed.")
    spec = entry["spec"]
    key = identity(spec)
    if name in cfg["strategies"]:
        raise ValueError("Strategy name is already taken.")
    panel = skeptic.verify(cfg, entry, group(cfg))
    # Claim before evaluating. A crash after this point must never permit a second look.
    with registry.transaction() as db:
        if not db.execute("DELETE FROM candidates WHERE name=? AND identity=? AND entry=?",
                          (name, key, json.dumps(entry))).rowcount:
            raise ValueError("Candidate was changed or already processed.")
        db.execute("INSERT INTO claims(identity,name,entry) VALUES (?,?,?)", (key, name, json.dumps(entry)))
    row = skeptic.locked(cfg, name, spec, entry["group"], panel)
    result = dict(entry, time=datetime.now(timezone.utc).isoformat(), checks=[*entry["checks"], row],
                  verdict="Confirmed" if row["passed"] else "Failed")
    with registry.transaction() as db:
        db.execute("UPDATE claims SET result=? WHERE identity=?", (json.dumps(result), key))
        if row["passed"]:
            db.execute("INSERT INTO approved VALUES (?,?)", (name, json.dumps(spec)))
    skeptic.save(result)
    return row


def dismiss(name):
    with registry.transaction() as db:
        row = db.execute("SELECT entry FROM candidates WHERE name=?", (name,)).fetchone()
        if row:
            registry.record_exit(db, name, json.loads(row[0])["spec"], "Dismissed")
        db.execute("DELETE FROM candidates WHERE name=?", (name,))


def remove(name):
    with registry.transaction() as db:
        row = db.execute("SELECT spec FROM approved WHERE name=?", (name,)).fetchone()
        if row:
            registry.record_exit(db, name, json.loads(row[0]), "Removed")
        db.execute("DELETE FROM approved WHERE name=?", (name,))


