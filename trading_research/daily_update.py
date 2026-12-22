"""Archived daily update functions. Old Windows tasks must exit before importing providers."""
if __name__ == "__main__":
    raise SystemExit(0)

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from threading import Thread
import time
from uuid import uuid4

import exchange_calendars as xc
import pandas as pd

from trading_research import data, alpaca_history, massive_check, massive_fallback
from trading_research.backtest import forward

attempted = {}  # trial -> cache end already tried, so a failing trial is not retried every 15 minutes


def target(now):
    today = now.astimezone(alpaca_history.NY).date()
    market = xc.get_calendar("XNYS")
    return str(market.date_to_session(pd.Timestamp(today - timedelta(days=1)), direction="previous").date())


@contextmanager
def exclusive():
    """Process-wide file lock released by the OS even after a crash."""
    data.DATA.mkdir(parents=True, exist_ok=True)
    with (data.DATA / "refresh.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("Another price refresh is running.") from None
        yield


def status():
    path = data.DATA / "update.json"
    result = json.loads(path.read_text()) if path.exists() else {}
    result["massive"] = massive_check.status(data.manifest())
    return result


def reason(exc):
    # Our checks raise ValueError. Other provider text stays off disk and out of the API.
    return (str(exc) if isinstance(exc, ValueError) else "") or type(exc).__name__ + "."


def record(state, end):
    temp = data.DATA / (uuid4().hex + ".tmp")
    temp.write_text(json.dumps(dict(state=state, target=end, at=datetime.now(timezone.utc).isoformat())))
    temp.replace(data.DATA / "update.json")


def update(force=False):
    with exclusive():
        end = target(datetime.now(timezone.utc))
        cached = data.manifest()
        # Retry Alpaca while Massive rows are cached so they are replaced as soon as possible.
        if force or cached.get("end", "") < end or cached.get("massive_sessions"):
            record("Refreshing", end)
            try:
                cached = alpaca_history.refresh()
                record("Updated", cached["end"])
            except Exception as primary:
                if not cached.get("end"):
                    record("Refresh failed", end)
                    raise
                try:
                    cached = massive_fallback.fill(cached, end)
                except Exception as exc:
                    state = f"Refresh failed. Alpaca: {reason(primary)} Massive: {reason(exc)}"
                    record(state, end)
                    raise RuntimeError(state) from None
                record("Alpaca unavailable. Massive filled through " + cached["end"], cached["end"])
        try:
            massive_check.check(cached)
        except Exception as exc:
            print("Massive check failed:", type(exc).__name__, flush=True)
    grade(cached)
    return cached


def grade(cached):
    """Grade every open trial that has new completed sessions. Massive rows wait for Alpaca."""
    end = cached.get("end")
    if not end or cached.get("massive_sessions"):
        return
    for key, spec in forward.trials().items():
        last = forward.latest(key)
        start = spec["dates"][-spec["sessions"]]
        finished = last and (last["end"] >= end or last["sessions"] >= spec["sessions"])
        if attempted.get(key) == end or end < start or finished:
            continue
        attempted[key] = end
        try:
            forward.evaluate(key, lambda: data.source(data.DATA, "history", spec["symbols"]))
        except Exception as exc:  # recorded in the trial log by evaluate
            print("Trial", key[:8], "not graded:", exc, flush=True)


def start():
    def loop():
        while True:
            try:
                update()
            except Exception as exc:
                print("Daily update failed:", type(exc).__name__, flush=True)
            time.sleep(900)
    Thread(target=loop, name="daily-prices", daemon=True).start()
