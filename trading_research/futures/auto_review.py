"""Read-only checks of recorded signals in the current completed development lab."""

import json
from functools import lru_cache
from math import isfinite
from threading import Lock

from . import archive_reports, evidence, historical_replay, history, lab, setups

_lock = Lock()


def _check(entry, day, context, side, at):
    if at + 1 >= len(day.bars):
        return "Signal has no following entry bar"
    key = entry["setup"]
    bars = day.bars[:at + 1]
    if key is None:
        # Legacy rules need the scheduled session length for their closing cutoff.
        hit = lab._find(entry, day, context, {})
    else:
        accept = (lambda direction, i: direction == side) if key == "odds" else None
        hit = setups.find(key, bars, context, start=at, accept=accept)
    if not hit or (hit.at, hit.side) != (at, side):
        return "Signal time or direction could not be reproduced"
    if not isfinite(hit.stop_ticks) or hit.stop_ticks <= 0:
        return "Invalid stop distance"
    if key and not hit.marks:
        return "Missing chart annotation"
    for kind, label, start, end, low, high in hit.marks:
        if not 0 <= start <= end <= at or not all(map(isfinite, (low, high))) or low > high:
            return "Invalid chart bounds"
        span = bars[start:end + 1]
        if label == "Opening range":
            if (low, high) != (min(b.low_ticks for b in span), max(b.high_ticks for b in span)):
                return "Opening range disagrees with prices"
        elif label == "Order block":
            if (low, high) != (span[0].low_ticks, span[0].high_ticks):
                return "Order block disagrees with source candle"
        elif label == "Gap":
            rising = (side > 0) != (key == "sweep_gap")
            if len(span) < 3 or (low, high) != ((span[0].high_ticks, span[2].low_ticks) if rising
                                               else (span[2].high_ticks, span[0].low_ticks)):
                return "Gap disagrees with source candles"
        elif kind == "point" and not any(b.low_ticks <= low <= b.high_ticks for b in span):
            if key == "night_reject" and any(b.low_ticks <= low <= b.high_ticks for b in bars[:start]):
                return "Earlier extreme marked on the recovery candle"
            return "Point outside marked candles"
    return None


@lru_cache(maxsize=1)
def _scan(directory, run, reports):
    entries = lab.entries()
    logs = {key: json.loads(report) for key, report in reports}
    if set(logs) != {e["key"] for e in entries}:
        raise ValueError("Incomplete review evidence")
    days, contexts = evidence._market(directory)
    sessions = {str(d.date): (d, c) for d, c in zip(days, contexts)}
    seen, issues = {}, {}
    trades = partial = empty = 0
    for entry in entries:
        key = entry["key"]
        rows = logs[key].get("log")
        if not isinstance(rows, list) or len(rows) != logs[key]["trades"]:
            raise ValueError("Saved trade count disagrees with the log")
        empty += not rows
        for index, raw in enumerate(rows):
            trades += 1
            try:
                date, side, bar, *_ = historical_replay._log_row(raw)
            except ValueError:
                token, reason = (key, index), "Malformed saved trade"
            else:
                token = (entry["setup"] or key, date, side, bar)
                if token in seen:
                    continue
                partial += entry["setup"] == "odds"
                reason = (_check(entry, *sessions[date], side, bar - 1) if date in sessions
                          else "Session missing from development archive")
            seen[token] = reason
            if reason:
                group = issues.setdefault((token[0], reason), dict(name=entry["name"], reason=reason,
                                          key=key, index=index, count=0))
                group["count"] += 1
    return dict(routing=False, state="finished", run=run, ideas=len(entries), empty=empty,
                trades=trades, checked=len(seen), partial=partial,
                flagged=sum(i["count"] for i in issues.values()), issues=list(issues.values()))


def summary(directory=history.DIRECTORY):
    with _lock:
        status = lab.status(directory)
        status = archive_reports.last(directory, status) or status
        if status["state"] != "finished":
            return dict(routing=False, state=status["state"])
        run = status["id"]
        reports = lab._read(directory, "SELECT key,report FROM results WHERE plan=? ORDER BY key", (run,))
        return _scan(directory, run, tuple((k, r) for k, r in reports))
