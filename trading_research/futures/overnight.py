"""Explicit recovery and read-only morning summaries for approved futures lab work.

This module never creates an approval or schedules work. ``resume`` is an
operator action for the exact current plan when its journal already contains
that approval and its prior worker has exited.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import ctypes
import errno
import json
import os
import sys
import sqlite3
import time
from ctypes import wintypes

from . import history, lab


def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    if os.name == "nt":
        # os.kill(pid, 0) is not a liveness probe on Windows: it can terminate
        # the target. OpenProcess is safe and access denied means fail closed.
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel32.OpenProcess(0x1000, False, int(pid))  # QUERY_LIMITED_INFORMATION
        if handle:
            kernel32.CloseHandle(handle)
            return True
        return ctypes.get_last_error() != 87  # ERROR_INVALID_PARAMETER means no such PID
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError as exc:
        return exc.errno != errno.ESRCH


def status(directory=history.DIRECTORY) -> dict:
    """Return current lab status; does not launch, resume, or compute results."""
    return lab.status(directory)


def summary(directory=history.DIRECTORY) -> dict:
    """Summarize persisted reports for the current plan, with no market-data access."""
    current = lab.status(directory)
    if not current.get("ready"):
        return {"ready": False, "state": "no data", "routing": False, "completed": 0, "total": 0,
                "failed": [], "errors": []}
    reports = {item["key"] for item in current["ideas"] if "net" in item}
    recovery_enabled = False
    if any(col[1] == "recovery_enabled" for col in lab._read(directory, "PRAGMA table_info(plans)")):
        saved_recovery = lab._read(directory, "SELECT recovery_enabled FROM plans WHERE id=?", (current["id"],))
        recovery_enabled = bool(saved_recovery and saved_recovery[0][0])
    failed = []
    if current["state"] == "finished":
        failed = [item["key"] for item in current["ideas"] if not item.get("passed", False)]
    errors = [item["key"] for item in current["ideas"] if item["key"] not in reports]
    return {"ready": True, "plan": current["id"], "state": current["state"],
            "completed": len(reports), "total": current["total"], "failed": failed,
            "errors": errors, "worker_error": current.get("error"), "recovery_enabled": recovery_enabled, "routing": False}


def _ensure_recovery_column(db):
    if "recovery_enabled" not in {row[1] for row in db.execute("PRAGMA table_info(plans)")}:
        db.execute("ALTER TABLE plans ADD COLUMN recovery_enabled INTEGER NOT NULL DEFAULT 0")


def set_recovery(run: str, enabled: bool, directory=history.DIRECTORY) -> dict:
    """Persist startup recovery preference for the exact current unfinished approval."""
    if type(enabled) is not bool:
        raise ValueError("Recovery preference must be true or false.")
    current, _, listed = lab.plan(directory)
    if run != current:
        raise ValueError("Plan fingerprint changed; recovery preference was not saved.")
    with closing(lab._connect(directory)) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT stop,error FROM plans WHERE id=?", (run,)).fetchone()
        count = db.execute("SELECT COUNT(*) FROM results WHERE plan=?", (run,)).fetchone()[0]
        if row is None:
            db.rollback()
            raise ValueError("Recovery preference requires an existing approval.")
        if count >= len(listed):
            db.rollback()
            raise ValueError("Recovery preference is only available for unfinished plans.")
        _ensure_recovery_column(db)
        db.execute("UPDATE plans SET recovery_enabled=? WHERE id=?", (int(enabled), run))
        db.commit()
    return summary(directory)


def startup(directory=history.DIRECTORY, spawn=lab._spawn) -> dict:
    """Recover only the current approved run when its persisted opt-in indicates a crash."""
    current = lab.status(directory)
    if current.get("state") != "stopped":
        return {"recovered": False, "status": current}
    run = current["id"]
    if not any(col[1] == "recovery_enabled" for col in lab._read(directory, "PRAGMA table_info(plans)")):
        return {"recovered": False, "status": current}
    row, = lab._read(directory, "SELECT recovery_enabled,heartbeat,pid,stop,error FROM plans WHERE id=?", (run,))
    if not row or not row[0] or row[3] or row[4] or row[1] > time.time() - lab.STALE or _alive(row[2]):
        return {"recovered": False, "status": current}
    result = auto_resume(run, directory, spawn, enabled=True)
    return {"recovered": True, "status": result}


def authorize(run: str, directory=history.DIRECTORY, spawn=lab._spawn) -> dict:
    """Approve and launch only a new exact current plan; never reuse approvals."""
    current, text, listed = lab.plan(directory)
    if run != current:
        raise ValueError("The plan has changed. Reload and review the exact plan.")
    if not listed:
        raise ValueError("The plan has no ideas to test.")
    moment = time.time()
    with closing(lab._connect(directory)) as db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute("SELECT id,heartbeat,pid FROM plans").fetchall()
        if any(row[0] == run for row in rows):
            db.rollback()
            raise ValueError("This plan already has an approval; use explicit recovery.")
        if any(row[1] > moment - lab.STALE or _alive(row[2]) for row in rows):
            db.rollback()
            raise ValueError("Another approved plan still has an active worker.")
        db.execute("INSERT INTO plans (id,plan,approved,heartbeat,pid,stop,error) VALUES (?,?,?,?,NULL,0,NULL)",
                   (run, text, moment, moment))
        db.commit()
    spawn(run)
    return status(directory)


def _recover(run: str, directory, spawn, *, deliberate=False, automatic=False) -> dict:
    """Explicitly restart an approved unfinished plan if no worker is active.

    No approval row is created. The current fingerprint must match the stored
    approval, and a still-live PID blocks a second worker even after a stale
    heartbeat. A completed, stopped, or unapproved plan is not launched.
    """
    current, _, listed = lab.plan(directory)
    if run != current:
        raise ValueError("Plan fingerprint changed; this approved plan cannot be resumed.")
    moment = time.time()
    with closing(lab._connect(directory)) as db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute("SELECT id,heartbeat,pid,stop FROM plans").fetchall()
        target = next((row for row in rows if row[0] == run), None)
        if target is None:
            db.rollback()
            raise ValueError("This plan has no saved approval.")
        other_active = [row[0] for row in rows if row[0] != run and
                        (row[1] > moment - lab.STALE or _alive(row[2]))]
        if other_active:
            db.rollback()
            raise ValueError("Another approved plan still has an active worker.")
        _, heartbeat, pid, stopped = target
        error = db.execute("SELECT error FROM plans WHERE id=?", (run,)).fetchone()[0]
        count = db.execute("SELECT COUNT(*) FROM results WHERE plan=?", (run,)).fetchone()[0]
        if stopped and not (deliberate and not automatic):
            db.rollback()
            raise ValueError("The approved plan was stopped; it cannot be resumed.")
        if automatic and (stopped or error):
            db.rollback()
            raise ValueError("Automatic recovery is disabled after a deliberate stop or worker error.")
        if automatic:
            columns = {col[1] for col in db.execute("PRAGMA table_info(plans)")}
            if "recovery_enabled" not in columns or not db.execute(
                    "SELECT recovery_enabled FROM plans WHERE id=?", (run,)).fetchone()[0]:
                raise ValueError("Automatic recovery is disabled for this plan.")
        if count >= len(listed):
            db.rollback()
            raise ValueError("The approved plan is already complete.")
        if _alive(pid):
            db.rollback()
            raise ValueError("A worker for this plan is still running.")
        if heartbeat > moment - lab.STALE:
            db.rollback()
            raise ValueError("The worker heartbeat is current; refusing a duplicate worker.")
        # Claim the existing approval. lab.work takes ownership only when pid is NULL.
        db.execute("UPDATE plans SET pid=NULL,heartbeat=?,stop=0,error=NULL WHERE id=?", (moment, run))
        db.commit()
    spawn(run)
    return status(directory)


def resume(run: str, directory=history.DIRECTORY, spawn=lab._spawn, *, deliberate=False) -> dict:
    """Explicitly recover an existing approval. Deliberate stops require the flag."""
    return _recover(run, directory, spawn, deliberate=deliberate)


def auto_resume(run: str, directory=history.DIRECTORY, spawn=lab._spawn, *, enabled=False) -> dict:
    """Opt-in startup recovery for one exact plan after an unclean process exit."""
    if not enabled:
        return status(directory)
    return _recover(run, directory, spawn, automatic=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Inspect or explicitly recover approved offline futures research.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="show the current saved lab state")
    commands.add_parser("summary", help="show a read-only morning summary from saved reports")
    restart = commands.add_parser("resume", help="explicitly restart one approved unfinished plan")
    restart.add_argument("plan", help="exact approved plan fingerprint")
    args = parser.parse_args(argv)
    try:
        result = status() if args.command == "status" else summary() if args.command == "summary" else resume(args.plan)
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc), "routing": False}, indent=2))
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
