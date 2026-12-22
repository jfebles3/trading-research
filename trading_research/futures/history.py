"""Capped, resumable Databento development archive for NQ/GC and its replay days.

Prices come from full-size NQ/GC and trade as MNQ/MGC. Nothing at or after
PROTECTED is ever requested or accepted. Raw DBN files are kept untouched.
"""
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from bisect import bisect_right

from . import databento_feed as feed
from .contracts import contract
from .replay import Bar

SOURCES = {"MNQ": "NQ", "MGC": "GC"}
START = date(2016, 12, 21)
PROTECTED = date(2024, 12, 21)
DIRECTORY = Path(__file__).resolve().parents[2] / "logs/futures/history"
MAX_FILLED = 0.05
MAX_GAP = 5
TICKS = {"NQ": 250_000_000, "GC": 100_000_000}  # tick size in 1e-9 price units
MONTHS = "FGHJKMNQUVXZ"
MINUTE = 60_000_000_000
DB = "archive.sqlite3"
SCHEMA = """
CREATE TABLE IF NOT EXISTS chunks (
    root TEXT, start TEXT, "end" TEXT, state TEXT NOT NULL, checksum TEXT,
    PRIMARY KEY(root, start));
CREATE TABLE IF NOT EXISTS mappings (root TEXT PRIMARY KEY, data TEXT NOT NULL);
"""


@dataclass(frozen=True)
class Day:
    date: date
    bars: tuple
    filled: int


class _Reject(Exception):
    pass


def chunks() -> list:
    out, a = [], START
    while a < PROTECTED:
        b = min(a.replace(year=a.year + 1), PROTECTED)
        out.append((a, b))
        a = b
    return out


def _guard(start: date, end: date) -> None:
    if end > PROTECTED or start < START or start >= end:
        raise ValueError("request outside the development period")


def _source(root: str) -> str:
    if root not in SOURCES:
        raise ValueError("root must be MNQ or MGC")
    return SOURCES[root]


def _file(directory, source: str, start: date) -> Path:
    return Path(directory) / f"{source}_{start.isoformat()}.dbn.zst"


def _states(root: str, directory) -> dict:
    path = Path(directory).resolve() / DB
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        try:
            rows = db.execute("SELECT start, state, checksum FROM chunks WHERE root=?", (root,)).fetchall()
        except sqlite3.OperationalError:
            return {}
    return {start: (state, checksum) for start, state, checksum in rows}


def _stored_mapping(root: str, directory) -> str | None:
    path = Path(directory).resolve() / DB
    if not path.exists():
        return None
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        try:
            row = db.execute("SELECT data FROM mappings WHERE root=?", (root,)).fetchone()
        except sqlite3.OperationalError:
            return None
    return row[0] if row else None


def _cost(client, source: str, start: date, end: date) -> Decimal:
    _guard(start, end)
    value = client.metadata.get_cost(dataset=feed.DATASET, symbols=f"{source}.v.0", stype_in="continuous",
                                     schema=feed.SCHEMA, start=start.isoformat(), end=end.isoformat())
    return feed._money(value, "provider estimate")


def quote(client, root: str, directory=DIRECTORY, *, retry_pending=False) -> dict:
    """Free cost quote for missing chunks. Pending ones are listed, and priced only for a retry."""
    source = _source(root)
    states = _states(root, directory)
    out = {"total": Decimal(0), "chunks": [], "pending": []}
    for start, end in chunks():
        state = states.get(start.isoformat(), ("",))[0]
        if state == "pending":
            out["pending"].append(start.isoformat())
        if state != "ready" and (state != "pending" or retry_pending):
            cost = _cost(client, source, start, end)
            out["chunks"].append({"start": start.isoformat(), "end": end.isoformat(), "cost": cost})
            out["total"] += cost
    return out


def _resolve(client, symbols: list, stype_in: str, stype_out: str) -> dict:
    _guard(START, PROTECTED)
    res = client.symbology.resolve(dataset=feed.DATASET, symbols=symbols, stype_in=stype_in,
                                   stype_out=stype_out, start_date=START.isoformat(),
                                   end_date=PROTECTED.isoformat())
    if not isinstance(res, dict) or not isinstance(res.get("result"), dict):
        raise ValueError("malformed symbology response")
    return res


def _intervals(rows: object) -> list:
    try:
        return sorted((date.fromisoformat(r["d0"]), date.fromisoformat(r["d1"]), str(r["s"])) for r in rows)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("malformed symbology interval") from exc


def _micro(root: str, raw: str, first: date) -> str:
    match = re.fullmatch(rf"{SOURCES[root]}([{MONTHS}])([0-9]{{1,2}})", raw)
    if not match:
        raise ValueError(f"unexpected raw symbol {raw!r}")
    letter, digits = match.groups()
    modulus = 10 ** len(digits)
    year = first.year
    while year % modulus != int(digits):
        year += 1
    ahead = (year - first.year) * 12 + MONTHS.index(letter) + 1 - first.month
    if not 0 <= ahead <= 24:
        raise ValueError(f"raw symbol {raw!r} expiry is not within 24 months")
    symbol = f"M{SOURCES[root]}{letter}{year % 100:02d}"
    contract(symbol)
    return symbol


def mapping(client, root: str) -> list:
    """Free continuous-to-contract mapping; every interval must be fully proven."""
    source = _source(root)
    name = f"{source}.v.0"
    first = _resolve(client, [name], "continuous", "instrument_id")
    if first.get("partial") or first.get("not_found") or name not in first["result"]:
        raise ValueError("incomplete continuous mapping")
    spans = _intervals(first["result"][name])
    if not spans or spans[0][0] != START or spans[-1][1] != PROTECTED:
        raise ValueError("continuous mapping does not cover the development period")
    if any(a[1] != b[0] for a, b in zip(spans, spans[1:])) or any(a >= b for a, b, _ in spans):
        raise ValueError("continuous mapping is not contiguous")
    ids = sorted({s for _, _, s in spans}, key=int)
    names = _resolve(client, ids, "instrument_id", "raw_symbol")["result"]
    out = []
    for a, b, instrument in spans:
        raws = {s for c, d, s in _intervals(names.get(instrument, [])) if c <= a and d >= b}
        if len(raws) != 1:
            raise ValueError(f"no single raw symbol covers instrument {instrument} from {a}")
        raw = raws.pop()
        out.append({"start": a.isoformat(), "end": b.isoformat(), "id": int(instrument),
                    "raw": raw, "symbol": _micro(root, raw, a)})
    return out


def _connect(directory):
    Path(directory).mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(Path(directory) / DB)
    db.executescript(SCHEMA)
    return db


def _sha(path: Path) -> str:
    digest = sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def download(client, root: str, *, max_cost: Decimal, directory=DIRECTORY, retry_pending=False) -> dict:
    """Quote again, enforce the cap, then buy only missing chunks, one pending record each.

    retry_pending accepts that an interrupted chunk may be charged twice.
    """
    source = _source(root)
    ceiling = feed._money(max_cost, "max_cost")
    plan = quote(client, root, directory, retry_pending=retry_pending)
    if plan["pending"] and not retry_pending:
        raise ValueError(f"chunk {plan['pending'][0]} is pending and may already have been charged; "
                         "check the provider before retrying")
    if plan["total"] > ceiling:
        raise PermissionError("Databento estimate exceeds max_cost")
    data = json.dumps(mapping(client, root), sort_keys=True)
    stored = _stored_mapping(root, directory)
    if stored is not None and stored != data:
        raise ValueError("contract mapping changed after purchase")
    with closing(_connect(directory)) as db:
        with db:
            db.execute("INSERT OR REPLACE INTO mappings VALUES (?, ?)", (root, data))
        for item in plan["chunks"]:
            start, end = date.fromisoformat(item["start"]), date.fromisoformat(item["end"])
            path = _file(directory, source, start)
            with db:
                db.execute("INSERT OR REPLACE INTO chunks VALUES (?, ?, ?, 'pending', NULL)",
                           (root, item["start"], item["end"]))
            _guard(start, end)
            path.unlink(missing_ok=True)  # Only an interrupted partial file can exist here.
            client.timeseries.get_range(dataset=feed.DATASET, schema=feed.SCHEMA, symbols=f"{source}.v.0",
                                        stype_in="continuous", start=item["start"], end=item["end"],
                                        path=str(path))
            if not path.is_file():
                raise ValueError(f"chunk {item['start']} produced no file")
            with db:
                db.execute("UPDATE chunks SET state='ready', checksum=? WHERE root=? AND start=?",
                           (_sha(path), root, item["start"]))
    return plan


def _ready(root: str, directory) -> dict:
    states = _states(root, directory)
    for start, _ in chunks():
        if states.get(start.isoformat(), ("",))[0] != "ready":
            raise ValueError(f"chunk {start} is not ready")
    return states


def fingerprint(root: str, directory=DIRECTORY) -> str:
    states = _ready(root, directory)
    stored = _stored_mapping(root, directory)
    if stored is None:
        raise ValueError("contract mapping is missing")
    digest = sha256()
    for start, _ in chunks():
        digest.update(states[start.isoformat()][1].encode())
    digest.update(stored.encode())
    return digest.hexdigest()


def inventory(directory=DIRECTORY) -> list:
    path = Path(directory).resolve() / DB
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        try:
            rows = db.execute("SELECT root, "
                              "SUM(state='ready'), SUM(state='pending') FROM chunks GROUP BY root ORDER BY root").fetchall()
        except sqlite3.OperationalError:
            return []
    return [{"root": r, "ready": ready, "pending": pending, "total": len(chunks())}
            for r, ready, pending in rows]


def _arrays(root: str, directory, states: dict):
    import databento
    import numpy as np
    source = SOURCES[root]
    protected = int(datetime.combine(PROTECTED, datetime.min.time(), UTC).timestamp()) * 1_000_000_000
    parts = []
    for start, _ in chunks():
        path = _file(directory, source, start)
        if not path.is_file() or _sha(path) != states[start.isoformat()][1]:
            raise ValueError(f"chunk {start} was altered")
        rec = databento.DBNStore.from_file(path).to_ndarray()
        if len(rec) and int(rec["ts_event"].max()) >= protected:
            raise ValueError("archive holds rows from the protected period")
        parts.append(tuple(rec[k].astype(np.int64) for k in
                           ("ts_event", "instrument_id", "open", "high", "low", "close")))
    cols = [np.concatenate([p[i] for p in parts]) for i in range(6)]
    order = np.argsort(cols[0], kind="stable")
    return [c[order] for c in cols]


def _sessions():
    import exchange_calendars
    import pandas
    cal = exchange_calendars.get_calendar("XNYS", start=pandas.Timestamp(START),
                                          end=pandas.Timestamp(PROTECTED - timedelta(days=1)))
    sched = cal.schedule.loc[START.isoformat():(PROTECTED - timedelta(days=1)).isoformat()]
    opens = pandas.DatetimeIndex(sched["open"]).as_unit("ns").asi8
    closes = pandas.DatetimeIndex(sched["close"]).as_unit("ns").asi8
    return [d.date() for d in sched.index], opens, closes


def _session(cols, lo, hi, opened, closed, instrument, tick):
    import numpy as np
    ts, ids, *prices = (c[lo:hi] for c in cols)
    n = (closed - opened) // MINUTE
    if not len(ts):
        raise _Reject("no bars")
    if np.any(ts % MINUTE):
        raise _Reject("timestamp not minute aligned")
    if len(ts) > 1 and np.any(np.diff(ts) == 0):
        raise _Reject("duplicate timestamps")
    if ids.min() != ids.max() or int(ids[0]) != instrument:
        raise _Reject("instrument does not match mapping")
    o, h, l, c = prices
    if any((p <= 0).any() for p in prices):
        raise _Reject("nonpositive price")
    if any((p % tick).any() for p in prices):
        raise _Reject("off-tick price")
    o, h, l, c = (p // tick for p in prices)
    if (l > np.minimum(o, c)).any() or (h < np.maximum(o, c)).any():
        raise _Reject("inconsistent OHLC")
    idx = (ts - opened) // MINUTE
    if idx[0] != 0:
        raise _Reject("first minute missing")
    present = np.zeros(n, bool)
    present[idx] = True
    filled = int(n - len(ts))
    if filled / n > MAX_FILLED:
        raise _Reject(f"{filled} of {n} minutes missing")
    marks = np.flatnonzero(np.concatenate(([True], present, [True])))
    if int((np.diff(marks) - 1).max()) > MAX_GAP:
        raise _Reject("gap longer than limit")
    last = np.maximum.accumulate(np.where(present, np.arange(n), 0))
    full = np.zeros(n, np.int64)
    full[idx] = c
    close = full[last]
    out = []
    for p in (o, h, l):
        full = np.zeros(n, np.int64)
        full[idx] = p
        out.append(np.where(present, full, close))
    return out + [close], filled


def load(root: str, directory=DIRECTORY) -> tuple:
    """Return (days, rejected) after verifying every stored checksum."""
    _source(root)
    states = _ready(root, directory)
    stored = _stored_mapping(root, directory)
    if stored is None:
        raise ValueError("contract mapping is missing")
    spans = json.loads(stored)
    starts = [date.fromisoformat(s["start"]) for s in spans]
    cols = _arrays(root, directory, states)
    import numpy as np
    tick = TICKS[SOURCES[root]]
    days, rejected = [], []
    dates, opens, closes = _sessions()
    for day, opened, closed in zip(dates, opens.tolist(), closes.tolist()):
        span = spans[bisect_right(starts, day) - 1]
        lo, hi = np.searchsorted(cols[0], [opened, closed])
        try:
            arrays, filled = _session(cols, int(lo), int(hi), opened, closed, span["id"], tick)
        except _Reject as exc:
            rejected.append((day, str(exc)))
            continue
        base = datetime.fromtimestamp(opened // 1_000_000_000, UTC)
        bars = tuple(Bar(base + timedelta(minutes=i), span["symbol"], *row)
                     for i, row in enumerate(zip(*(a.tolist() for a in arrays))))
        days.append(Day(day, bars, filled))
    return days, rejected
