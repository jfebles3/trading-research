"""Durable one-time claim for the gold final window.

Rule: one look per time window. A final is refused when its first..last candle
time range overlaps ANY earlier claim in the store, whatever the file name, extra
data, settings or code. The window's candle-content hash is also UNIQUE. Claims
are never deleted. A claim that does not reach 'completed' stays consumed.

The store must be created on purpose: `python -m trading_research.xauusd.claim init` (or `init(path)`).
A missing store refuses the final instead of silently starting a new, empty record. Deleting the
store and running init again erases every consumed window: it is a deliberate reset, it prints a
warning, and the init time is recorded in the store. Only verified built-in demo candles use the
separate SYNTHETIC_STORE. The CLI disables other finals. Development and validation runs refuse
candle ranges that overlap a claimed window (check_clear).
"""
import argparse
import sys
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

STORE = Path(__file__).resolve().parents[2] / "logs" / "xauusd_final_claims.sqlite3"
SYNTHETIC_STORE = STORE.with_name("xauusd_final_claims_synthetic.sqlite3")

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS claims(
  id INTEGER PRIMARY KEY, window_sha256 TEXT NOT NULL UNIQUE,
  window_start TEXT NOT NULL, window_end TEXT NOT NULL, window_bars INTEGER NOT NULL,
  dataset_sha256 TEXT NOT NULL, file_name TEXT NOT NULL, config_sha256 TEXT NOT NULL,
  label TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'claimed', claimed_at TEXT NOT NULL, finished_at TEXT);
CREATE TRIGGER IF NOT EXISTS claims_no_delete BEFORE DELETE ON claims
BEGIN SELECT RAISE(ABORT, 'final claims are permanent'); END;
CREATE TRIGGER IF NOT EXISTS claims_status_only BEFORE UPDATE ON claims
WHEN OLD.status != 'claimed' OR NEW.status NOT IN ('completed', 'interrupted')
  OR NEW.window_sha256 != OLD.window_sha256 OR NEW.window_start != OLD.window_start
  OR NEW.window_end != OLD.window_end
BEGIN SELECT RAISE(ABORT, 'final claims only move claimed to completed or interrupted'); END;
"""


def window_digest(bars):
    """Hash normalized candle content (UTC time and prices), not file bytes, name or extra columns."""
    h = sha256()
    for b in bars:
        h.update(f"{b.time.astimezone(UTC).isoformat()}|{b.open!r}|{b.high!r}|{b.low!r}|{b.close!r}\n".encode())
    return h.hexdigest()


def config_digest(config):
    frozen = {k: config[k] for k in ("settings", "variants", "code", "splits", "final_variant")}
    return sha256(json.dumps(frozen, sort_keys=True).encode()).hexdigest()


def _describe(row):
    return (f"claim #{row['id']} is {row['status']} (claimed {row['claimed_at']}, file {row['file_name']}, "
            f"window {row['window_start']} to {row['window_end']}). A claim that is not completed stays consumed")


def _connect(store):
    db = sqlite3.connect(Path(store), timeout=30, isolation_level=None)
    db.row_factory = sqlite3.Row
    return db


def init(store):
    """Create a new claim store. Refuses when the file already exists."""
    store = Path(store)
    if store.exists():
        raise ValueError(f"Final claim store {store} already exists; init never touches an existing store")
    store.parent.mkdir(parents=True, exist_ok=True)
    when = datetime.now(UTC).isoformat()
    with closing(_connect(store)) as db:
        db.executescript(SCHEMA)
        db.execute("INSERT INTO meta VALUES('initialized_at', ?)", (when,))
    print(f"WARNING: initialized final claim store {store} at {when}. Deleting it and running init again "
          "erases every consumed final window: that is a deliberate reset.", file=sys.stderr)
    return when


def _require(store):
    """Fail closed: the store must exist and carry its init record."""
    if not Path(store).exists():
        raise ValueError(f"Final claim store {store} is missing; refusing the final. Create it on purpose with "
                         "`python -m trading_research.xauusd.claim init`")
    try:
        with closing(_connect(store)) as db:
            if db.execute("SELECT value FROM meta WHERE key='initialized_at'").fetchone() is None:
                raise ValueError(f"Final claim store {store} has no init record; refusing the final")
    except sqlite3.Error as exc:
        raise ValueError(f"Final claim store {store} is unusable ({exc}); refusing the final") from exc


def check_clear(store, bars):
    """Refuse a development or validation range that overlaps a claimed final window. No store, no claims."""
    if not Path(store).exists():
        return
    start, end = bars[0].time.astimezone(UTC).isoformat(), bars[-1].time.astimezone(UTC).isoformat()
    try:
        with closing(_connect(store)) as db:
            clash = db.execute("SELECT * FROM claims WHERE window_start<=? AND ?<=window_end ORDER BY id LIMIT 1",
                               (end, start)).fetchone()
    except sqlite3.Error as exc:
        raise ValueError(f"Final claim store {store} is unusable ({exc}); refusing the run") from exc
    if clash:
        raise ValueError("Candle range overlaps a claimed final window, so this run could see it: " + _describe(clash))


def _claim(store, bars, dataset_sha, file_name, config_sha, label, *, replay_start=None):
    key, start, end = window_digest(bars), bars[0].time.astimezone(UTC).isoformat(), bars[-1].time.astimezone(UTC).isoformat()
    _require(store)
    try:
        with closing(_connect(store)) as db:
            db.execute("BEGIN IMMEDIATE")  # serializes concurrent claimers: one writer at a time
            try:
                clash = db.execute("SELECT * FROM claims WHERE window_sha256=? OR (window_start<=? AND ?<=window_end) "
                                   "ORDER BY id LIMIT 1", (key, end, min(start, replay_start.astimezone(UTC).isoformat())
                                                           if replay_start else start)).fetchone()
                if clash:
                    db.execute("ROLLBACK")
                    raise ValueError("Final window already claimed: " + _describe(clash))
                cursor = db.execute(
                    "INSERT INTO claims(window_sha256, window_start, window_end, window_bars, dataset_sha256,"
                    " file_name, config_sha256, label, claimed_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (key, start, end, len(bars), dataset_sha, file_name, config_sha, label,
                     datetime.now(UTC).isoformat()))
                db.execute("COMMIT")
                return cursor.lastrowid
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
    except sqlite3.Error as exc:  # fail closed: unreadable, corrupt or locked store means no final
        raise ValueError(f"Final claim store {store} is unusable ({exc}); refusing the final") from exc


def _finish(store, claim_id, status):
    try:
        with closing(_connect(store)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE claims SET status=?, finished_at=? WHERE id=? AND status='claimed'",
                       (status, datetime.now(UTC).isoformat(), claim_id))
            db.execute("COMMIT")
    except sqlite3.Error:
        pass  # leaves status 'claimed', which is still consumed


@contextmanager
def final_claim(store, bars, dataset_sha, file_name, config, label, *, replay_start=None):
    """Record the claim before any final candle is evaluated; mark completed or interrupted afterwards."""
    claim_id = _claim(store or STORE, bars, dataset_sha, file_name, config_digest(config), label, replay_start=replay_start)
    try:
        yield claim_id
    except BaseException:
        _finish(store or STORE, claim_id, "interrupted")
        raise
    _finish(store or STORE, claim_id, "completed")


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m trading_research.xauusd.claim", description="Final claim store")
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init", help="create a new, empty claim store (refuses an existing one)")
    i.add_argument("--synthetic", action="store_true", help="the separate store for SYNTHETIC files")
    i.add_argument("--store", type=Path, help="explicit path")
    a = p.parse_args(argv)
    try:
        init(a.store or (SYNTHETIC_STORE if a.synthetic else STORE))
    except (ValueError, OSError, sqlite3.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit("Spot gold claims retired in futures-only mode.")
