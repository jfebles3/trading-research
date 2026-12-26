"""Opt-in development screening. The existing lab, its approvals and results are read-only."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading

from . import history, lab, mnq_library, scout, scout_local, scout_worker

DB = "scout_nights.sqlite3"
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, enabled INTEGER, budget INTEGER, plan TEXT);
INSERT OR IGNORE INTO settings VALUES(1,0,10,'');
CREATE TABLE IF NOT EXISTS nights(
 night TEXT PRIMARY KEY, started TEXT, finished TEXT, state TEXT, next_fetch TEXT, blocker TEXT);
CREATE TABLE IF NOT EXISTS items(
 id INTEGER PRIMARY KEY, night TEXT, title TEXT, url TEXT, signature TEXT, card TEXT,
 status TEXT, reason TEXT, parent INTEGER, trial_night TEXT, attempts INTEGER, result TEXT,
 UNIQUE(night,url,signature));
CREATE INDEX IF NOT EXISTS rules ON items(signature);
CREATE TABLE IF NOT EXISTS approvals(at TEXT, enabled INTEGER, budget INTEGER, plan TEXT);
CREATE TABLE IF NOT EXISTS source_notes(
 item_id INTEGER PRIMARY KEY, provider TEXT, digest TEXT, related TEXT, review TEXT);
"""


def _db(directory):
    Path(directory).mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(Path(directory, DB), timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def _night(now):
    return (now - timedelta(hours=6)).date().isoformat()


def _approval(directory):
    status = lab.status(directory)
    if not status.get("ready") or status["state"] == "running":
        raise ValueError("Scout requires verified MNQ development history and an idle lab.")
    digest = sha256(status["id"].encode())
    for module in ("scout", "scout_night", "scout_test", "scout_worker", "scout_sources", "scout_local", "mnq_library"):
        digest.update(Path(__file__).with_name(module + ".py").read_bytes())
    return digest.hexdigest(), status["prior"] + status["done"]


def configure(enabled, budget, directory=history.DIRECTORY):
    if type(enabled) is not bool or type(budget) is not int or not 1 <= budget <= 10:
        raise ValueError("Choose between 1 and 10 strategies per night.")
    plan = _approval(directory)[0] if enabled else ""
    with closing(_db(directory)) as db, db:
        db.execute("UPDATE settings SET enabled=?,budget=?,plan=?", (enabled, budget, plan))
        db.execute("INSERT INTO approvals VALUES(?,?,?,?)", (datetime.now().isoformat(), enabled, budget, plan))
    return morning(directory)


def _screen_signature(card):
    # In the OHLC evaluator price and points both resolve to four MNQ ticks.
    rules = [dict(rule, unit="ticks", value=rule["value"] * 4)
             if rule["unit"] in ("points", "price") else rule for rule in card["entry"]["conditions"]]
    return scout._signature("MNQ", dict(card["entry"], conditions=rules), card["stop"], card["exit"])


def _record(db, night, item, directory, parent=None):
    from . import scout_test
    title, url = item["title"][:1000], item["url"][:1000]
    reason = item.get("reason", "")[:500]
    status = "blocked" if item.get("error") else "rejected"
    signature, payload = "", None
    if item.get("card"):
        try:
            card, _ = scout.normalize(item["card"])
            signature = _screen_signature(card)
            if card["source_url"] != url:
                raise ValueError("Proposal does not match its source.")
            payload = json.dumps(card, sort_keys=True)
            previous = db.execute("SELECT 1 FROM items WHERE signature=? AND card IS NOT NULL", (signature,)).fetchone()
            if previous or _manual_duplicate(signature, directory):
                status, reason = "duplicate", "Rule already recorded in Scout."
            elif not card["data_available"]:
                status, reason = "decision", "Requires additional data. No purchase made."
            else:
                scout_test.validate(card)
                status, reason = "queued", "Eligible for development screening."
        except ValueError as exc:
            status, reason = "rejected", str(exc)[:500]
    saved = db.execute("INSERT OR IGNORE INTO items(night,title,url,signature,card,status,reason,parent) "
               "VALUES(?,?,?,?,?,?,?,?)", (night, title, url, signature, payload, status, reason, parent))
    if saved.rowcount and item.get("provider") and item.get("digest"):
        db.execute("INSERT INTO source_notes VALUES(?,?,?,?,?)",
                   (saved.lastrowid, item["provider"], item["digest"], json.dumps(item["related"]),
                    json.dumps(item["review"]) if item.get("review") else None))


def _local_model(directory):
    if "SCOUT_LOCAL_GGUF" in os.environ:
        return os.environ["SCOUT_LOCAL_GGUF"]
    if Path(directory).resolve() == history.DIRECTORY.resolve() and scout_local.installed():
        return str(scout_local.MODEL)
    return ""


def _read(item, text):
    """Let the local model find rules the strict parser missed. scout_local rejects anything it cannot quote."""
    from . import scout_sources
    found = scout_local.read_rule(item["title"], text)
    if found:
        item["card"] = scout_sources.proposal(item["title"], item["url"], found["rule"], found["side"], found["stop"], found["exit"],
                                              "Local AI read, from the quotes \"" + "\" / \"".join(q[:200] for q in found["quotes"]) + "\",")
        item["reason"] = "Rules read by the local AI and matched to exact quotes."


def _annotate(items, db, directory):
    """Public sources only. The model may point at a stated rule or raise a concern. It never approves, grades or invents one."""
    warnings = []
    reading = _local_model(directory) == str(scout_local.MODEL)
    remaining = 3 if reading else 0
    for item in sorted(items, key=lambda i: not i.get("card")):
        text = item.get("excerpt", "")
        if not text or not item.get("provider") or not mnq_library.public_url(item["url"]):
            continue
        item["digest"] = sha256(text.encode()).hexdigest()
        previous = db.execute("SELECT review,related,card FROM source_notes JOIN items ON id=item_id WHERE digest=? AND url=? ORDER BY id DESC LIMIT 1",
                              (item["digest"], item["url"])).fetchone()
        if previous:
            item["related"] = json.loads(previous["related"])
            item["review"] = json.loads(previous["review"]) if previous["review"] else None
            item["card"] = item.get("card") or (json.loads(previous["card"]) if previous["card"] else None)
            continue
        refs = mnq_library.search(item["title"] + " " + text[:300], limit=3)
        item["related"] = [r["title"] for r in refs]
        if not reading or not db.execute("SELECT enabled FROM settings").fetchone()[0]:
            continue
        if not item.get("card"):
            try:
                _read(item, text)
            except (ValueError, KeyError, TypeError):
                pass  # An unreadable reply leaves the source without a rule.
            except (OSError, subprocess.SubprocessError):
                warnings.append("Local AI unavailable. Source screening continued.")
                reading = False
                continue
        if remaining:
            remaining -= 1
            try:
                item["review"] = scout_local.assess(item["title"], text, refs)
            except ValueError:
                continue  # Discard unsupported quotations and malformed replies.
            except (OSError, subprocess.SubprocessError):
                warnings.append("Local AI unavailable. Source screening continued.")
                reading = False
    return warnings


def _publish(db, directory, night):
    try:
        mnq_library.sync(directory, db=db)
    except (OSError, ValueError, sqlite3.Error) as exc:
        with db:
            message = str(exc) if isinstance(exc, ValueError) else "Check library access."
            db.execute("UPDATE nights SET blocker=? WHERE night=?", ("Library sync failed. " + message[:250], night))


def _manual_duplicate(signature, directory):
    if not Path(directory, scout.DB).exists():
        return False
    with closing(scout._connect(directory)) as db:
        return any(_screen_signature(json.loads(row[0])) == signature for row in db.execute("SELECT payload FROM cards"))


def import_source(title, url, text, directory=history.DIRECTORY):
    from . import scout_sources
    title, url = scout._text(title, "title"), scout._url(url)
    if not url.startswith("https://"):
        raise ValueError("Use an HTTPS public source link.")
    if not text.strip() or len(text) > 20000:
        raise ValueError("Paste up to 20,000 characters of public source text.")
    item = scout_sources.extract(title, url, text)
    if not item["card"] and _local_model(directory) == str(scout_local.MODEL):
        try:
            _read(item, text)
        except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
            item["reason"] = "No card: the local AI could not read a complete rule."
    with closing(_db(directory)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _record(db, _night(datetime.now()), item, directory)
    return morning(directory)


def morning(directory=history.DIRECTORY):
    out = dict(routing=False, enabled=False, budget=10, state="disabled", started=None, finished=None,
               local_model=bool(_local_model(directory)),
               sources=0, discovered=0, duplicates=0, tested=0, promising=[], blockers=[], decisions=[], recent=[])
    if not Path(directory, DB).exists():
        return out
    with closing(_db(directory)) as db:
        enabled, budget, _ = db.execute("SELECT enabled,budget,plan FROM settings").fetchone()
        out.update(enabled=bool(enabled), budget=budget)
        last = db.execute("SELECT * FROM nights ORDER BY night DESC LIMIT 1").fetchone()
        night = last["night"] if last else _night(datetime.now())
        if last:
            out.update(started=last["started"], finished=last["finished"])
            if last["blocker"]:
                out["blockers"].append(last["blocker"])
                if "Reapprove" in last["blocker"]:
                    out["decisions"].append("Review the changed research setup before renewing approval.")
        if enabled:
            out["state"] = last["state"] if last else "scheduled"
        for row in db.execute("SELECT * FROM items WHERE night=? OR trial_night=? ORDER BY id DESC", (night, night)):
            if row["night"] == night:
                out["sources"] += row["parent"] is None and row["status"] != "blocked"
                out["discovered"] += row["card"] is not None
                out["duplicates"] += row["status"] == "duplicate"
            if row["status"] in ("blocked", "decision", "failed"):
                key = "decisions" if row["status"] == "decision" else "blockers"
                message = f"{row['title']}: {row['reason']}"
                if message not in out[key]:
                    out[key].append(message)
            if row["result"] and row["trial_night"] == night:
                result = json.loads(row["result"])
                out["tested"] += 1
                if result["promising"]:
                    proposal = json.loads(row["card"])
                    rules = {k: proposal[k] for k in ("entry", "stop", "exit", "mechanism")}
                    out["promising"].append(dict(result, title=row["title"], url=row["url"], rules=rules))
        out["recent"] = [dict(r) for r in db.execute(
            "SELECT title,url,status,reason,related,review FROM items LEFT JOIN source_notes ON id=item_id "
            "ORDER BY id DESC LIMIT 20")]
        for lead in out["recent"]:
            for field in ("related", "review"):
                if lead[field]:
                    lead[field] = json.loads(lead[field])
        out["decisions"].extend(mnq_library.conflicts(db.execute(
            "SELECT id,card,status,parent FROM items WHERE card IS NOT NULL ORDER BY id"))[-5:])
    out["promising"].sort(key=lambda r: r["payout_cents"], reverse=True)
    return out


def _next(db, night, budget, prior, directory):
    # An interrupted trial keeps the same reservation, identity and multiple-testing penalty.
    interrupted = db.execute("SELECT * FROM items WHERE status='running' ORDER BY id LIMIT 1").fetchone()
    used = db.execute("SELECT COUNT(*) FROM items WHERE trial_night=?", (night,)).fetchone()[0]
    if interrupted and interrupted["trial_night"] == night:
        return interrupted
    if used >= budget:
        return None
    # Include the whole authorized batch in the penalty, even before the last result arrives.
    past = db.execute("SELECT COUNT(*) FROM items WHERE trial_night IS NOT NULL AND trial_night<>?", (night,)).fetchone()[0]
    if interrupted:
        db.execute("UPDATE items SET trial_night=?,attempts=? WHERE id=?",
                   (night, prior + past + budget, interrupted["id"]))
    else:
        sourced, variants = db.execute("SELECT COUNT(*) FILTER(WHERE parent IS NULL), "
                                      "COUNT(parent) FROM items WHERE trial_night IS NOT NULL").fetchone()
        allow_variant = sourced >= 4 * (variants + 1)
        candidate = db.execute("SELECT id FROM items WHERE status='queued' AND (parent IS NULL OR ?) "
                               "ORDER BY parent IS NULL,id LIMIT 1", (allow_variant,)).fetchone()
        if not candidate:
            return None
        db.execute("UPDATE items SET status='running',trial_night=?,attempts=?,reason='Screening' WHERE id=?",
                   (night, prior + past + budget, candidate["id"]))
    return db.execute("SELECT * FROM items WHERE status='running'").fetchone()


def _variations(db, night, directory):
    model = _local_model(directory)
    if not model:
        return
    # Pick the fourth source in each group before reading any results. Never optimize the winners.
    rows = db.execute("SELECT id,card FROM items WHERE parent IS NULL AND "
                      "(status='queued' OR trial_night IS NOT NULL) ORDER BY id").fetchall()
    for row in [r for r in rows if json.loads(r["card"])["stop"]["type"] == "fixed"][3::4]:
        if db.execute("SELECT 1 FROM items WHERE parent=?", (row["id"],)).fetchone():
            continue
        try:
            card = scout_worker.variant(json.loads(row["card"]), model)
            item = dict(card=card, title=card["source_title"], url=card["source_url"])
        except (ValueError, OSError, subprocess.SubprocessError, AttributeError):
            item = dict(card=None, title="Local model", url="", error=True,
                        reason="Could not produce a bounded variation. Check the local model and runtime.")
        with db:
            _record(db, night, item, directory, row["id"])
        break


def _cycle(db, directory, clock):
    from . import scout_sources
    now = clock()
    night = _night(now)
    stamp = now.isoformat()
    enabled, budget, plan = db.execute("SELECT enabled,budget,plan FROM settings").fetchone()
    if not enabled:
        return
    if 6 <= now.hour < 20:
        with db:
            db.execute("UPDATE nights SET state='finished',finished=? WHERE finished IS NULL AND state='waiting'", (stamp,))
        return
    last = db.execute("SELECT * FROM nights WHERE night=?", (night,)).fetchone()
    if last and last["state"] == "waiting" and last["next_fetch"] > stamp:
        return
    with db:
        db.execute("INSERT OR IGNORE INTO nights VALUES(?,?,NULL,'starting','',NULL)", (night, stamp))
        db.execute("UPDATE nights SET state='checking',blocker=NULL,finished=NULL WHERE night=?", (night,))
    try:
        expected, prior = _approval(directory)
        if expected != plan:
            raise ValueError("Code, archive or lab history changed. Reapprove the nightly strategy limit.")
        if not last or last["next_fetch"] <= stamp:
            with db:
                db.execute("UPDATE nights SET state='searching' WHERE night=?", (night,))
            items = scout_sources.discover(limit=30)
            warnings = _annotate(items, db, directory)
            with db:
                db.execute("BEGIN IMMEDIATE")
                for item in items:
                    _record(db, night, item, directory)
                db.execute("UPDATE nights SET next_fetch=?,blocker=? WHERE night=?",
                           ((now + timedelta(hours=1)).isoformat(), " ".join(warnings) or (None if items else "No sources returned."), night))
            _publish(db, directory, night)
        if db.execute("SELECT enabled FROM settings").fetchone()[0] and _night(clock()) == night:
            _variations(db, night, directory)
        while True:
            now = clock()
            with db:
                db.execute("BEGIN IMMEDIATE")
                enabled, budget, current = db.execute("SELECT enabled,budget,plan FROM settings").fetchone()
                if not enabled or current != plan or _night(now) != night or 6 <= now.hour < 20:
                    db.execute("UPDATE nights SET state='finished',finished=? WHERE night=?", (now.isoformat(), night))
                    return
                job = _next(db, night, budget, prior, directory)
                if not job:
                    db.execute("UPDATE nights SET state='waiting' WHERE night=?", (night,))
                    return
                db.execute("UPDATE nights SET state='testing' WHERE night=?", (night,))
            try:
                result = scout_worker.evaluate(json.loads(job["card"]), attempts=job["attempts"], directory=directory)
                status = "promising" if result["promising"] else "screened"
                reason, raw = result["reason"], json.dumps(result, allow_nan=False)
            except (OSError, ValueError, subprocess.SubprocessError, KeyError, TypeError) as exc:
                status, reason, raw = "failed", f"Screen failed ({type(exc).__name__}). Check history and engine.", None
            with db:
                db.execute("UPDATE items SET result=?,status=?,reason=? WHERE id=?", (raw, status, reason, job["id"]))
            _publish(db, directory, night)
    except (ValueError, OSError) as exc:
        with db:
            db.execute("UPDATE nights SET state='blocked',blocker=? WHERE night=?", (str(exc)[:500], night))
    except Exception as exc:
        with db:
            db.execute("UPDATE nights SET state='blocked',blocker=? WHERE night=?",
                       (f"Scout interrupted ({type(exc).__name__}). Check the local installation.", night))
        raise


def tick(directory=history.DIRECTORY, clock=datetime.now):
    if not Path(directory, DB).exists():
        return
    # A separate SQLite writer lock survives neither a process crash nor a reboot.
    # Dashboard reads and cancellation use the other database and remain responsive.
    with closing(sqlite3.connect(Path(directory, "scout_lock.sqlite3"), timeout=0)) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
            return
        with closing(_db(directory)) as db:
            _cycle(db, directory, clock)


def start():
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            try:
                tick()
            except Exception as exc:
                print("Scout worker interrupted:", type(exc).__name__, file=sys.stderr)
            stop.wait(60)

    threading.Thread(target=loop, name="Scout", daemon=True).start()
    return stop
