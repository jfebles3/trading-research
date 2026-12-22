"""Reviewed Databento development inputs. No synthetic fallback, final or routing methods."""
from contextlib import closing
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from . import databento_feed as feed
from .automation import encode, digest, registration
from .contracts import contract
from .pipeline import CALIBRATION, DEVELOPMENT, evaluate, generate
from .qualification import qualify_csv
from .workspace import Session

BASE = Path(__file__).resolve().parents[2] / "logs/futures/development"
DB = BASE / "history.sqlite3"
SCHEMA = """
CREATE TABLE IF NOT EXISTS plans (root TEXT PRIMARY KEY, spec TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    root TEXT, ordinal INTEGER, state TEXT NOT NULL, data BLOB, checksum TEXT,
    source_digest TEXT, PRIMARY KEY(root, ordinal));
CREATE TABLE IF NOT EXISTS studies (
    root TEXT PRIMARY KEY, frozen TEXT NOT NULL, report TEXT);
"""
COST_FIELDS = {"margin_cents", "fee_cents", "spread_ticks", "slippage_ticks"}


def utc(value):
    at = datetime.fromisoformat(value)
    if at.utcoffset() != timedelta(0) or at.second or at.microsecond:
        raise ValueError("Expected a whole UTC minute")
    return at


def review(spec):
    """Require a preselected dated contract and independently reviewed cutoff per day."""
    if set(spec) != {"root", "revision", "calendar_revision", "storage_approved", "protected_from",
                     "costs", "sessions"} or spec["storage_approved"] is not True:
        raise ValueError("Expected reviewed plan with storage permission")
    root = spec["root"]
    if root not in ("MNQ", "MGC") or any(not isinstance(spec[k], str) or not spec[k].strip()
                                         for k in ("revision", "calendar_revision")):
        raise ValueError("Missing product, source revision or calendar revision")
    costs = spec["costs"]
    if set(costs) != COST_FIELDS or any(type(v) is not int or v <= 0 for v in costs.values()):
        raise ValueError("Review positive margin, per-side fees, spread and slippage")
    protected = utc(spec["protected_from"])
    windows = []
    for row in spec["sessions"]:
        if set(row) != {"symbol", "raw_symbol", "start", "cutoff", "known_at", "exchange_stop", "broker_stop"}:
            raise ValueError("Unexpected session fields")
        symbol = row["symbol"]
        if contract(symbol).root != root:
            raise ValueError("Mixed product")
        if not isinstance(row["raw_symbol"], str):
            raise ValueError("The vendor's raw symbol is required")
        feed._raw_symbol(symbol, row["raw_symbol"])
        window = Session(symbol, *(utc(row[k]) for k in ("start", "cutoff", "known_at", "exchange_stop", "broker_stop")))
        window.validate()
        expiry_month = "FGHJKMNQUVXZ".index(symbol[3]) + 1
        months = (2000 + int(symbol[-2:]) - window.start.year) * 12 + expiry_month - window.start.month
        if not 0 <= months <= 24:
            raise ValueError("Review contract year and delivery month")
        if window.cutoff >= protected or window.cutoff - window.start < timedelta(minutes=7):
            raise ValueError("Protected or incomplete session")
        if windows and (window.start <= windows[-1].cutoff or window.start.date() == windows[-1].start.date()):
            raise ValueError("Expected one chronological session per day")
        windows.append(window)
    if not 1 <= len(windows) <= CALIBRATION + DEVELOPMENT:
        raise ValueError("Expected 1 to 93 reviewed windows for one market")
    return windows


def connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    return db


def register(path, spec):
    windows = review(spec)
    with closing(connect(path)) as db, db:
        db.execute("INSERT OR IGNORE INTO plans VALUES (?,?)", (spec["root"], encode(spec)))
        previous = get_plan(db, spec["root"])
        if previous != spec:
            n = len(previous["sessions"])
            if len(windows) <= n or dict(spec, sessions=spec["sessions"][:n]) != previous:
                raise ValueError("A different plan is already frozen for this product")
            db.execute("UPDATE plans SET spec=? WHERE root=?", (encode(spec), spec["root"]))
    return {"root": spec["root"], "windows": len(windows), "plan": digest(encode(spec))}


def get_plan(db, root):
    row = db.execute("SELECT spec FROM plans WHERE root=?", (root,)).fetchone()
    if not row:
        raise ValueError("Register a reviewed development plan first")
    return json.loads(row[0])


def checked(data, window, spec):
    result = qualify_csv(data, symbol=window.symbol, start=window.start, cutoff=window.cutoff,
                         protected_from=utc(spec["protected_from"]), source="Databento GLBX.MDP3",
                         revision=spec["revision"])
    if not result.accepted:
        raise ValueError(result.quarantine_reason)
    return result


def collect(path, root, ordinal, *, client=None, csv=None, max_cost=None):
    """One exact session. No max_cost means quote only. Never retry a possibly charged request."""
    if (client is None) == (csv is None):
        raise ValueError("Select exactly one data source")
    with closing(connect(path)) as db:
        spec = get_plan(db, root)
        windows = review(spec)
        if type(ordinal) is not int or not 1 <= ordinal <= len(windows):
            raise ValueError("Unknown session number")
        window = windows[ordinal - 1]
        raw = spec["sessions"][ordinal - 1]["raw_symbol"]
        args = (client, window.symbol, window.start, window.cutoff)
        key = (root, ordinal)
        if client is not None:
            cost = feed.estimate(*args, raw_symbol=raw)
            if max_cost is None:
                return {"estimate_usd": str(cost), "submitted": False}
            if not isinstance(max_cost, Decimal) or not max_cost.is_finite() or cost > max_cost:
                raise ValueError("Invalid budget or estimate over budget")
            with db:
                db.execute("INSERT INTO sessions(root, ordinal, state) VALUES (?,?,'pending')", key)
            data = feed.download(*args, raw_symbol=raw, max_cost=max_cost)
            with db:  # Keep paid data for review even when a check below rejects it.
                db.execute("UPDATE sessions SET data=? WHERE root=? AND ordinal=?", (data, *key))
        else:
            data = feed.normalize_csv(csv, window.symbol, raw_symbol=raw)
        result = checked(data, window, spec)
        sha = result.provenance["sha256"]
        source_digest = sha256(csv).hexdigest() if csv is not None else sha
        with db:
            if csv is not None:
                db.execute("INSERT INTO sessions(root, ordinal, state) VALUES (?,?,'pending')", key)
            db.execute("UPDATE sessions SET state='ready',data=?,checksum=?,source_digest=? "
                       "WHERE root=? AND ordinal=? AND state='pending'", (data, sha, source_digest, *key))
        return dict(root=root, session=ordinal, bars=len(result.bars), sha256=sha)


def study(path, root, *, proposals=None):
    """Local development only. No reuse of the synthetic final, paper or approval code."""
    with closing(connect(path)) as db:
        spec = get_plan(db, root)
        windows = review(spec)
        rows = db.execute("SELECT ordinal,data,checksum FROM sessions WHERE root=? AND state='ready' "
                          "ORDER BY ordinal", (root,)).fetchall()
        if len(rows) != CALIBRATION + DEVELOPMENT or len(rows) != len(windows):
            raise ValueError("All 93 reviewed sessions are required")
        samples = []
        for i, (ordinal, data, checksum) in enumerate(rows):
            if ordinal != i + 1 or sha256(data).hexdigest() != checksum:
                raise ValueError("Incomplete or altered session")
            samples.append(checked(data, windows[i], spec))
        if proposals is not None:
            generate(samples[:CALIBRATION], proposals)  # Reject malformed input before freezing.
        frozen = encode(dict(engine=registration()["engine"], spec=spec, proposals=proposals,
                             digests=[row[2] for row in rows]))
        with db:
            db.execute("INSERT OR IGNORE INTO studies(root,frozen) VALUES (?,?)", (root, frozen))
            record, previous = db.execute("SELECT frozen,report FROM studies WHERE root=?", (root,)).fetchone()
            if record != frozen:
                raise ValueError("Development registration differs from frozen study")
            if previous:
                return json.loads(previous)
        market = evaluate(root, samples[:CALIBRATION], samples[CALIBRATION:], lambda: None,
                          costs=spec["costs"], proposals=proposals)
        market.update(synthetic=False, routing=False, origin="observed-development", approval=False,
                      verdict="Rejected" if market["reasons"] else "Development review only",
                      status="Final and paper disabled", registration=digest(frozen))
        with db:
            db.execute("UPDATE studies SET report=? WHERE root=? AND report IS NULL", (encode(market), root))
        return market


def inventory(path):
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        items = []
        for root, spec in db.execute("SELECT root,spec FROM plans ORDER BY root"):
            counts = dict(db.execute("SELECT state,count(*) FROM sessions WHERE root=? GROUP BY state", (root,)))
            report = db.execute("SELECT report FROM studies WHERE root=?", (root,)).fetchone()
            items.append(dict(root=root, planned=len(json.loads(spec)["sessions"]), ready=counts.get("ready", 0),
                              pending=counts.get("pending", 0), studied=bool(report and report[0])))
        return items
