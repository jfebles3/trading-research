"""Transactional candidate queue, irreversible lockbox claims and approved rules."""
from contextlib import closing, contextmanager
import json
import sqlite3

from trading_research import config


@contextmanager
def transaction():
    path = config.ADDED.with_suffix(".sqlite3")
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS candidates(name TEXT PRIMARY KEY, identity TEXT UNIQUE, entry TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS claims(identity TEXT PRIMARY KEY, name TEXT, entry TEXT, result TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='approved'").fetchone():
            db.execute("CREATE TABLE approved(name TEXT PRIMARY KEY, spec TEXT)")
            if config.ADDED.exists():
                for name, spec in json.loads(config.ADDED.read_text(encoding="utf8")).items():
                    db.execute("INSERT INTO approved VALUES (?,?)", (name, json.dumps(spec)))
        yield db


def approved():
    if not config.ADDED.with_suffix(".sqlite3").exists() and not config.ADDED.exists():
        return {}
    with transaction() as db:
        return {name: json.loads(spec) for name, spec in db.execute("SELECT name,spec FROM approved")}


def waiting():
    with transaction() as db:
        return {name: json.loads(entry) for name, entry in db.execute("SELECT name,entry FROM candidates")}


def record_exit(db, name, spec, action):
    """Keep the review history in the same transaction as the queue change."""
    db.execute("""CREATE TABLE IF NOT EXISTS exits (
        id INTEGER PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP,
        name TEXT NOT NULL, spec TEXT NOT NULL, action TEXT NOT NULL)""")
    db.execute("INSERT INTO exits(name,spec,action) VALUES (?,?,?)", (name, json.dumps(spec), action))


def check_available(db, identity, name):
    if db.execute("SELECT 1 FROM claims WHERE identity=?", (identity,)).fetchone():
        raise ValueError("This strategy already used its locked years.")
    if db.execute("SELECT 1 FROM candidates WHERE identity=? OR name=?", (identity, name)).fetchone():
        raise ValueError("Strategy already waiting for approval.")
    if db.execute("SELECT 1 FROM claims WHERE name=? AND result IS NULL", (name,)).fetchone():
        raise ValueError("Approval already in progress.")
    if db.execute("SELECT 1 FROM approved WHERE name=?", (name,)).fetchone():
        raise ValueError("Strategy already approved.")
