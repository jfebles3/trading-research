"""Local, idempotent synthetic research. Never opens a real market feed or routes orders."""
import argparse
from contextlib import closing
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import sqlite3
import time

from .pipeline import cycle, manifest

DATABASE = Path(__file__).resolve().parents[2] / "logs/futures/synthetic/research.sqlite3"
SCHEMA = """
CREATE TABLE IF NOT EXISTS controls (id INTEGER PRIMARY KEY CHECK(id=1), paused INTEGER NOT NULL);
INSERT OR IGNORE INTO controls VALUES (1,0);
CREATE TABLE IF NOT EXISTS evidence (
    batch TEXT NOT NULL, stage TEXT NOT NULL, created TEXT NOT NULL,
    payload TEXT NOT NULL, digest TEXT NOT NULL, PRIMARY KEY(batch,stage));
CREATE TRIGGER IF NOT EXISTS evidence_lock BEFORE UPDATE ON evidence
BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;
CREATE TRIGGER IF NOT EXISTS evidence_keep BEFORE DELETE ON evidence
BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;
"""


def encode(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def registration():
    config = manifest()
    config["engine"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in Path(__file__).parent.glob("*.py") if p.name != "server.py"}
    return config


def _connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    try:
        db.executescript(SCHEMA)
        return db
    except Exception:
        db.close()
        raise


def _read(db, batch, key):
    row = db.execute("SELECT payload,digest FROM evidence WHERE batch=? AND stage=?", (batch, key)).fetchone()
    if row is None:
        return None
    payload, expected = row
    if digest(encode([batch, key, payload])) != expected:
        raise ValueError("Saved evidence integrity check failed")
    return json.loads(payload)


def _paused(db):
    return db.execute("SELECT paused FROM controls WHERE id=1").fetchone() != (0,)


def pause(path, value):
    if type(value) is not bool:
        raise ValueError("Expected pause state")
    with closing(_connect(path)) as db, db:
        db.execute("UPDATE controls SET paused=? WHERE id=1", (value,))
    return {"paused": value}


def status(path, report_id=None):
    if not path.exists():
        if report_id is not None:
            raise ValueError("Unknown synthetic report")
        return dict(report=None, history=[], paused=False)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
        records = db.execute("SELECT batch,created FROM evidence WHERE stage='report' ORDER BY created DESC")
        history = [dict(id=batch, created=created) for batch, created in records]
        if report_id is not None and report_id not in {r["id"] for r in history}:
            raise ValueError("Unknown synthetic report")
        key = report_id or (history[0]["id"] if history else None)
        report = _read(db, key, "report") if key else None
        if key and (not report or report.get("id") != key or report.get("synthetic") is not True
                    or report.get("routing") is not False):
            raise ValueError("Unsafe or missing saved report")
        return dict(report=report, history=history, paused=_paused(db))


def run(path, *, now=None):
    """One fixture per UTC day. Concurrent requests reuse committed work, including finals."""
    if now is not None and now.utcoffset() is None:
        raise ValueError("An aware clock is required")
    batch = "synthetic-" + (now or datetime.now(UTC)).astimezone(UTC).date().isoformat()
    with closing(_connect(path)) as db:
        def check():
            if _paused(db):
                raise ValueError("Research is paused")

        def stage(key, compute):
            # Lock only one stage. A restart continues from the first uncommitted
            # stage. No external effects or order submissions occur in compute().
            with db:
                db.execute("BEGIN IMMEDIATE")
                check()
                saved = _read(db, batch, key)
                if saved is not None:
                    return saved
                value = compute()
                body = encode(value)
                db.execute("INSERT INTO evidence VALUES (?,?,?,?,?)",
                           (batch, key, datetime.now(UTC).isoformat(), body, digest(encode([batch, key, body]))))
                return value

        check()
        if _read(db, batch, "report") is None:
            frozen = registration()
            if stage("registration", lambda: frozen) != frozen:
                raise ValueError("Engine changed during a pending run. Preserve its registration and stop.")
            report = cycle(batch, stage, check)
            report.update(id=batch, rules=frozen)
            stage("report", lambda: report)
    return status(path, batch)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", action="store_true", help="Run once per UTC day while this process is open")
    args = parser.parse_args()
    last = None
    while True:
        today = datetime.now(UTC).date()
        if today != last and not status(DATABASE)["paused"]:
            result = run(DATABASE)["report"]
            print(result["id"], [(m["root"], m["status"]) for m in result["markets"]], flush=True)
            last = today
        elif not args.watch:
            raise SystemExit("Research is paused")
        if not args.watch:
            break
        time.sleep(60)


if __name__ == "__main__":
    main()
