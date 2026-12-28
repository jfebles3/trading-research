"""Append-only snapshots of finished futures lab reports.

Snapshots preserve the report and grades produced at capture time. Reading this
archive never consults market history or recalculates a grade.
"""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

from . import history, lab

DB = "reports.sqlite3"
SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    captured_at REAL NOT NULL,
    status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    key TEXT NOT NULL,
    report TEXT NOT NULL,
    PRIMARY KEY(run_id, key)
);
CREATE TRIGGER IF NOT EXISTS runs_lock BEFORE UPDATE ON runs
BEGIN SELECT RAISE(ABORT, 'immutable archived run'); END;
CREATE TRIGGER IF NOT EXISTS runs_keep BEFORE DELETE ON runs
BEGIN SELECT RAISE(ABORT, 'immutable archived run'); END;
CREATE TRIGGER IF NOT EXISTS reports_lock BEFORE UPDATE ON reports
BEGIN SELECT RAISE(ABORT, 'immutable archived report'); END;
CREATE TRIGGER IF NOT EXISTS reports_keep BEFORE DELETE ON reports
BEGIN SELECT RAISE(ABORT, 'immutable archived report'); END;
"""


def _path(directory):
    return Path(directory) / DB


def _connect(directory):
    Path(directory).mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(_path(directory), timeout=10)
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SCHEMA)
    return db


def _read(directory, sql, values=()):
    path = _path(directory)
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
        return db.execute(sql, values).fetchall()


def snapshot(directory=history.DIRECTORY):
    """Capture the current fully finished lab run once; never runs research."""
    current = lab.status(directory)
    if not current.get("ready") or current.get("state") != "finished" or not current.get("id"):
        raise ValueError("Only the current finished lab run can be archived")
    run_id, plan_text, entries = lab.plan(directory)
    if run_id != current["id"] or len(entries) != len(current.get("ideas", [])):
        raise ValueError("The current lab plan changed while preparing the archive")

    # lab.report is the existing read path and includes the grades as they stand
    # now. Save its outputs verbatim so later reads cannot regrade them.
    saved = [lab.report(entry["key"], directory) for entry in entries]
    if {row.get("key") for row in saved} != {entry["key"] for entry in entries}:
        raise ValueError("The finished lab reports changed while preparing the archive")
    fingerprint = run_id
    status = dict(current)
    status["plan_fingerprint"] = fingerprint
    status["engine"] = json.loads(plan_text).get("code", {})

    with closing(_connect(directory)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT fingerprint FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if existing:
            if existing[0] != fingerprint:
                raise ValueError("Archived run fingerprint does not match")
            existing_keys = {key for (key,) in db.execute("SELECT key FROM reports WHERE run_id=?", (run_id,))}
            if existing_keys != {row["key"] for row in saved}:
                raise ValueError("An existing archive is incomplete; it was left unchanged")
            return {"run_id": run_id, "captured": False, "reports": len(existing_keys), "routing": False}
        db.execute("INSERT INTO runs VALUES (?,?,?,?)",
                   (run_id, fingerprint, time.time(), json.dumps(status, separators=(",", ":"))))
        db.executemany("INSERT INTO reports VALUES (?,?,?)",
                       ((run_id, row["key"], json.dumps(row, separators=(",", ":"))) for row in saved))
    return {"run_id": run_id, "captured": True, "reports": len(saved), "routing": False}


def list_runs(directory=history.DIRECTORY):
    """List captured runs, marking malformed or partial snapshots unavailable."""
    rows = _read(directory, "SELECT run_id,fingerprint,captured_at,status FROM runs ORDER BY captured_at DESC,run_id")
    out = []
    for run_id, fingerprint, captured_at, raw_status in rows:
        try:
            status = json.loads(raw_status)
            expected = int(status.get("total", len(status.get("ideas", []))))
            count = _read(directory, "SELECT COUNT(*) FROM reports WHERE run_id=?", (run_id,))[0][0]
            available = (fingerprint == run_id == status.get("id") and count == expected and expected > 0)
        except (ValueError, TypeError, json.JSONDecodeError, IndexError):
            status, count, expected, available = {}, 0, 0, False
        out.append({"run_id": run_id, "fingerprint": fingerprint, "captured_at": captured_at,
                    "state": "finished" if available else "unavailable", "available": available,
                    "reports": count, "total": expected, "grades": status.get("ideas", []),
                    "engine": status.get("engine", {}),
                    "routing": False})
    return out


def inventory(directory=history.DIRECTORY):
    """Never try to recreate a missing historical verdict with today's grader."""
    runs = list_runs(directory)
    captured = {r["run_id"] for r in runs}
    for run, plan, n in lab._read(directory, "SELECT id,plan,(SELECT COUNT(*) FROM results WHERE plan=plans.id) FROM plans"):
        if run not in captured and n:
            runs.append(dict(run_id=run, available=False, reports=n, total=len(json.loads(plan)["ideas"]),
                             grades=[], state="unavailable"))
    return dict(runs=runs, routing=False)


def preserve(current, directory=history.DIRECTORY):
    if current.get("state") == "finished" and not _read(
            directory, "SELECT 1 FROM runs WHERE run_id=?", (current["id"],)):
        snapshot(directory)
    return current


def last(directory=history.DIRECTORY, current=None):
    """The newest saved run, for screens to show while the current plan has no results. None once it has its own."""
    if (current or lab.status(directory)).get("state") == "finished":
        return None
    run = next((r["run_id"] for r in list_runs(directory) if r["available"]), None)
    return run and json.loads(_read(directory, "SELECT status FROM runs WHERE run_id=?", (run,))[0][0])


def report(run, key, directory=history.DIRECTORY):
    """Return the exact report snapshot for a run and idea, without regrading."""
    rows = _read(directory, "SELECT r.fingerprint,p.report FROM runs r LEFT JOIN reports p "
                            "ON p.run_id=r.run_id AND p.key=? WHERE r.run_id=?", (key, run))
    if not rows or rows[0][1] is None:
        raise ValueError("That archived report is unavailable")
    fingerprint, raw_report = rows[0]
    if fingerprint != run:
        raise ValueError("That archived run has a changed fingerprint and is unavailable")
    saved = json.loads(raw_report)
    return saved | {"run_id": run, "plan_fingerprint": fingerprint, "routing": False}
