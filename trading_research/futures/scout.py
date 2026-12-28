"""Local, source-backed inbox for manually entered futures hypotheses.

Scout validates and stores proposals only. It has no network, model, market-data,
approval, experiment, or order interface.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit

from . import history

DB = "scout.sqlite3"
MAX_TEXT = 1000
MAX_CONDITIONS = 4
FIELDS = {"open", "high", "low", "close", "volume", "vwap", "range", "prior_high", "prior_low", "session_open"}
# Price levels a session can trade against, and what a candle can do there. "opening15" is the first 15 minutes' range.
#   close_vs  closes beyond the level
#   reject    trades past the level and closes back on the near side (a sweep or failed breakout)
#   retest    comes back to a level the session already closed beyond, and closes beyond it again
PERIODS = ("previous", "overnight", "opening5", "opening15", "opening30", "opening60")
FIELDS.update(f"{action}_{period}_{edge}" for action in ("close_vs", "reject", "retest") for period in PERIODS for edge in ("high", "low"))
# First return to a three-candle fair value gap. Longs buy at the high edge of a bullish gap, shorts sell at the low edge of a bearish one.
GAPS = {"touch_gap_high", "touch_gap_low"}
FIELDS |= GAPS
OPS = {"gt", "gte", "lt", "lte", "eq", "crosses_above", "crosses_below"}
UNITS = {"ticks", "points", "contracts", "ratio", "price", "minutes"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS cards (
 id TEXT PRIMARY KEY, root TEXT NOT NULL, status TEXT NOT NULL,
 created_at TEXT NOT NULL, payload TEXT NOT NULL, signature TEXT NOT NULL,
 duplicate_of TEXT, data_available INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS cards_status ON cards(status, created_at);
"""


def _connect(directory):
    Path(directory).mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(Path(directory) / DB, timeout=10)
    db.executescript(SCHEMA)
    return db


def _text(value, name, minimum=1):
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= MAX_TEXT or "\x00" in value:
        raise ValueError(f"{name} must be {minimum} to {MAX_TEXT} characters")
    return value.strip()


def _url(value):
    value = _text(value, "source_url", 8)
    parsed = urlsplit(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("source_url must be an http(s) URL without embedded credentials")
    return value


def level(field):
    """(action, period, edge) for a price level field, or None."""
    found = re.fullmatch(r"(close_vs|reject|retest|touch)_([a-z]+\d*)_(high|low)", field)
    return found and found.groups()


def average(field):
    """The two lines of a moving average cross, such as ("close", "ema20") or ("ema9", "ema21"), or None."""
    found = re.fullmatch(r"cross_(close|[es]ma[1-9]\d{0,2})_([es]ma[1-9]\d{0,2})", field)
    return found and found[1] != found[2] and found.groups()


def _number(value, name, low=-1_000_000, high=1_000_000):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number from {low} to {high}")
    return value


def _rule(value, name):
    if not isinstance(value, dict) or set(value) != {"field", "operator", "value", "unit", "timeframe"}:
        raise ValueError(f"{name} must have exactly field, operator, value, unit, timeframe")
    field = value["field"]
    if not isinstance(field, str) or field not in FIELDS and not average(field):
        raise ValueError(f"{name}.field is unsupported")
    if not isinstance(value["operator"], str) or value["operator"] not in OPS:
        raise ValueError(f"{name}.operator is unsupported")
    if not isinstance(value["unit"], str) or value["unit"] not in UNITS:
        raise ValueError(f"{name}.unit is unsupported")
    timeframe = value["timeframe"]
    if not isinstance(timeframe, str) or not re.fullmatch(r"(?:1|2|3|5|10|15|30|60|240)m|session|prior_session", timeframe):
        raise ValueError(f"{name}.timeframe must be a supported minute interval or session")
    if average(field) and (value["operator"] not in ("crosses_above", "crosses_below") or value["value"] != 0 or value["unit"] != "ticks"):
        raise ValueError(f"{name} must cross above or below 0 ticks")
    at = level(field)
    if at and at[0] != "close_vs":
        beyond = "gt" if (at[2] == "high") == (at[0] in ("retest", "touch")) else "lt"
        if value["operator"] != beyond or value["value"] != 0 or value["unit"] != "ticks":
            raise ValueError(f"{name} must be {field} {beyond} 0 ticks")
    return {"field": field, "operator": value["operator"], "value": _number(value["value"], f"{name}.value"),
            "unit": value["unit"], "timeframe": timeframe}


def _exact(card):
    entry = card.get("entry")
    if not isinstance(entry, dict) or set(entry) != {"side", "conditions"} or entry["side"] not in ("long", "short", "both"):
        raise ValueError("entry must have side (long/short/both) and conditions")
    conditions = entry["conditions"]
    if not isinstance(conditions, list) or not 1 <= len(conditions) <= MAX_CONDITIONS:
        raise ValueError(f"entry.conditions must contain 1 to {MAX_CONDITIONS} conditions")
    rules = [_rule(row, f"entry.conditions[{i}]") for i, row in enumerate(conditions)]
    levels = [level(row["field"]) for row in rules]
    if entry["side"] == "both" and not all(at or average(row["field"]) for at, row in zip(levels, rules)):
        raise ValueError("A two-sided entry needs price levels or average crosses it can mirror. Write its conditions for the long side.")
    if GAPS & {row["field"] for row in rules}:
        if len(rules) > 1:
            raise ValueError("A fair value gap must be the only condition")
        if entry["side"] == "short" and rules[0]["operator"] == "gt" or entry["side"] != "short" and rules[0]["operator"] == "lt":
            raise ValueError("Longs trade touch_gap_high and shorts touch_gap_low")
    stop, exit_rule = card.get("stop"), card.get("exit")
    if not isinstance(stop, dict) or set(stop) != {"type", "value", "unit"} or stop["type"] not in ("fixed", "candle", "range", "atr"):
        raise ValueError("stop must be {type: fixed, candle, range or atr, value, unit: ticks, points or the ATR such as atr14}")
    if stop["type"] == "range" and not levels[0]:
        raise ValueError("A range stop needs a price level entry")
    if stop["type"] == "atr":
        # The value is a multiple of the entry timeframe's average true range at the signal.
        if GAPS & {row["field"] for row in rules} or not re.fullmatch(r"atr(?:[2-9]|[1-9]\d)", str(stop["unit"])) or not _number(stop["value"], "stop.value", 0.1, 20):
            raise ValueError("An ATR stop needs a candle close entry and a unit from atr2 to atr99")
    # A candle or range stop sits past that extreme. Its value is the extra distance, which may be zero.
    elif stop["unit"] not in ("ticks", "points") or _number(stop["value"], "stop.value", 0.000001 if stop["type"] == "fixed" else 0, 100_000) < 0:
        raise ValueError("stop must use a positive bounded tick or point distance")
    if stop["type"] != "atr" and not float(stop["value"] * (4 if stop["unit"] == "points" else 1)).is_integer():
        raise ValueError("MNQ stops must resolve to whole ticks")
    if not isinstance(exit_rule, dict) or set(exit_rule) != {"type", "value", "unit"}:
        raise ValueError("exit must have exactly type, value, unit")
    if exit_rule["type"] not in ("fixed_target", "risk_multiple", "time_limit", "session_close"):
        raise ValueError("exit.type must be fixed_target, risk_multiple, time_limit, or session_close")
    if exit_rule["type"] == "session_close":
        if exit_rule["value"] is not None or exit_rule["unit"] != "none":
            raise ValueError("session_close exit requires value null and unit none")
    elif exit_rule["type"] == "risk_multiple":
        if exit_rule["unit"] != "r" or _number(exit_rule["value"], "exit.value", 0.1, 50) <= 0:
            raise ValueError("risk_multiple exit requires a multiple of the stop in r")
    else:
        unit = "ticks" if exit_rule["type"] == "fixed_target" else "minutes"
        if exit_rule["unit"] != unit or _number(exit_rule["value"], "exit.value", 0.000001, 100_000) <= 0:
            raise ValueError(f"{exit_rule['type']} exit requires positive value in {unit}")
        if not float(exit_rule["value"]).is_integer():
            raise ValueError(f"Exit requires whole {unit}")
    return {"side": entry["side"], "conditions": rules}, stop, exit_rule


def _signature(root, entry, stop, exit_rule):
    conditions = sorted({(r["timeframe"], r["field"], r["operator"], float(r["value"]) or 0, r["unit"])
                         for r in entry["conditions"]})
    stop_ticks = float(stop["value"]) * (4 if stop["unit"] == "points" else 1)
    exit_value = None if exit_rule["value"] is None else float(exit_rule["value"])
    if stop["type"] != "fixed":
        stop_ticks = [stop["unit"] if stop["type"] == "atr" else stop["type"], stop_ticks]
    raw = json.dumps([root, entry["side"], conditions, stop_ticks, exit_rule["type"], exit_value])
    return hashlib.sha256(raw.encode()).hexdigest()


def normalize(card):
    """Validate a proposal without writing to the manual inbox."""
    if not isinstance(card, dict):
        raise ValueError("card must be an object")
    required = {"root", "source_url", "source_title", "mechanism", "entry", "stop", "exit",
                "data_requirements", "data_available", "cost_hurdle", "falsification", "closest_existing_idea"}
    if set(card) != required:
        raise ValueError("card must contain exactly the documented Scout fields")
    root = card["root"]
    if root != "MNQ":
        raise ValueError("root must be MNQ")
    source_url, title = _url(card["source_url"]), _text(card["source_title"], "source_title")
    mechanism = _text(card["mechanism"], "mechanism", 20)
    requirements = _text(card["data_requirements"], "data_requirements")
    hurdle = _text(card["cost_hurdle"], "cost_hurdle", 10)
    falsification = _text(card["falsification"], "falsification", 20)
    closest = _text(card["closest_existing_idea"], "closest_existing_idea")
    if not isinstance(card["data_available"], bool):
        raise ValueError("data_available must be boolean")
    entry, stop, exit_rule = _exact(card)
    normalized = dict(root=root, source_url=source_url, source_title=title, mechanism=mechanism, entry=entry,
                      stop=stop, exit=exit_rule, data_requirements=requirements, data_available=card["data_available"],
                      cost_hurdle=hurdle, falsification=falsification, closest_existing_idea=closest)
    signature = _signature(root, entry, stop, exit_rule)
    return normalized, signature


def add(card, directory=history.DIRECTORY):
    """Validate and save one manual source card. Returns its persisted representation."""
    normalized, signature = normalize(card)
    root, source_url = normalized["root"], normalized["source_url"]
    with closing(_connect(directory)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT id FROM cards WHERE signature=?", (signature,)).fetchone()
        if old:
            raise ValueError(f"duplicate Scout card already exists: {old[0]}")
        card_id = hashlib.sha256((signature + source_url).encode()).hexdigest()[:16]
        status = "shortlist" if card["data_available"] else "blocked_data"
        created = datetime.now(timezone.utc).isoformat()
        db.execute("INSERT INTO cards VALUES (?,?,?,?,?,?,?,?)", (card_id, root, status, created,
                   json.dumps(normalized, sort_keys=True, separators=(",", ":")), signature, None,
                   int(card["data_available"])))
        return _present(card_id, root, status, created, normalized, None)


def _present(card_id, root, status, created, payload, duplicate):
    eligible = status == "shortlist" and payload.get("data_available") is True
    out = dict(payload)
    out.update(id=card_id, root=root, status=status, eligible=eligible, created_at=created, duplicate_of=duplicate)
    return out


def list_cards(directory=history.DIRECTORY, limit=5, *, root=None, include_archived=False):
    """List eligible proposal cards, capped at five; unavailable data remains visible and flagged."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 5:
        raise ValueError("limit must be from 1 to 5")
    if root is not None and root != "MNQ":
        raise ValueError("root must be MNQ")
    if not Path(directory, DB).exists():
        return []
    where, params = ("1=1", []) if include_archived else ("status='shortlist' AND data_available=1", [])
    if root:
        where += " AND root=?"
        params.append(root)
    with closing(_connect(directory)) as db:
        rows = db.execute(f"SELECT id,root,status,created_at,payload,duplicate_of FROM cards WHERE {where} ORDER BY created_at,id LIMIT ?", (*params, limit)).fetchall()
    return [_present(i, r, s, t, json.loads(p), d) for i, r, s, t, p, d in rows]


def _rows(directory, statuses, root=None):
    if not Path(directory, DB).exists():
        return []
    marks = ",".join("?" for _ in statuses)
    query = f"SELECT id,root,status,created_at,payload,duplicate_of FROM cards WHERE status IN ({marks})"
    params = list(statuses)
    if root is not None:
        if root != "MNQ":
            raise ValueError("root must be MNQ")
        query += " AND root=?"
        params.append(root)
    query += " ORDER BY created_at,id"
    with closing(_connect(directory)) as db:
        rows = db.execute(query, tuple(params)).fetchall()
    return [_present(i, r, s, t, json.loads(p), d) for i, r, s, t, p, d in rows]


def status(directory=history.DIRECTORY, *, root=None):
    """Return the local proposal inbox and exact rules accepted by the validator."""
    if root is not None and root != "MNQ":
        raise ValueError("root must be MNQ")
    active = _rows(directory, ("shortlist", "duplicate", "blocked_data"), root)
    eligible = [card for card in active if card["eligible"]][:5]
    return {
        "routing": False,
        "cards": active,
        "shortlist": eligible,
        "archived": _rows(directory, ("archived",), root),
        "dismissed": _rows(directory, ("dismissed",), root),
        "accepted_rules": {
            "roots": ["MNQ"], "fields": sorted(FIELDS), "operators": sorted(OPS),
            "units": sorted(UNITS), "timeframes": ["1m", "2m", "3m", "5m", "10m", "15m", "30m", "60m", "240m", "session", "prior_session"],
            "max_conditions": MAX_CONDITIONS, "max_cards": 5,
            "entry": "one to four explicit field/operator/value/unit/timeframe conditions; no free-form filters",
            "stop": "fixed distance, past the signal candle (the first candle of a gap), or past the far side of the range or gap",
            "exit": "fixed_target ticks, risk_multiple r, time_limit minutes, or session_close",
        },
    }


def _change(card_id, status, directory):
    if not isinstance(card_id, str) or not re.fullmatch(r"[0-9a-f]{16}", card_id):
        raise ValueError("card_id is invalid")
    with closing(_connect(directory)) as db, db:
        row = db.execute("SELECT root,created_at,payload,duplicate_of FROM cards WHERE id=?", (card_id,)).fetchone()
        if not row:
            raise ValueError("Scout card not found")
        db.execute("UPDATE cards SET status=? WHERE id=?", (status, card_id))
        return _present(card_id, row[0], status, row[1], json.loads(row[2]), row[3])


def dismiss(card_id, directory=history.DIRECTORY):
    """Remove a proposal from the shortlist while retaining its local record."""
    return _change(card_id, "dismissed", directory)


def archive(card_id, directory=history.DIRECTORY):
    """Archive a proposal while retaining its local record."""
    return _change(card_id, "archived", directory)
