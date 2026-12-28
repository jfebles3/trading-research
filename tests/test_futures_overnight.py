"""Synthetic journal tests for explicit overnight recovery and saved summaries."""
from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from trading_research.futures import history, lab, overnight


class OvernightTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        finger = patch.object(history, "fingerprint", return_value="synthetic")
        finger.start()
        self.addCleanup(finger.stop)
        ideas = patch.object(lab, "listed", lab.entries)
        ideas.start()
        self.addCleanup(ideas.stop)
        self.started = []
        self.run = lab.status(self.folder)["id"]

    def approve_stale(self):
        lab.approve(self.run, self.folder, self.started.append)
        with closing(lab._connect(self.folder)) as db, db:
            db.execute("UPDATE plans SET heartbeat=?,pid=NULL WHERE id=?", (time.time() - lab.STALE - 1, self.run))

    def test_resume_requires_existing_approval_and_explicit_call(self):
        with self.assertRaisesRegex(ValueError, "no saved approval"):
            overnight.resume(self.run, self.folder, self.started.append)
        self.assertEqual(self.started, [])
        self.approve_stale()
        self.assertEqual(self.started, [self.run])  # only the lab approval launched so far
        self.started.clear()
        result = overnight.resume(self.run, self.folder, self.started.append)
        self.assertEqual(self.started, [self.run])
        self.assertEqual(result["id"], self.run)

    def test_authorize_creates_only_new_exact_approval(self):
        self.assertEqual(overnight.authorize(self.run, self.folder, self.started.append)["id"], self.run)
        self.assertEqual(self.started, [self.run])
        with self.assertRaisesRegex(ValueError, "already has an approval"):
            overnight.authorize(self.run, self.folder, self.started.append)
        self.assertEqual(self.started, [self.run])

    def test_deliberate_stop_needs_flag_and_auto_recovery_is_opt_in(self):
        self.approve_stale()
        with closing(lab._connect(self.folder)) as db, db:
            db.execute("UPDATE plans SET stop=1,heartbeat=0 WHERE id=?", (self.run,))
        with self.assertRaisesRegex(ValueError, "was stopped"):
            overnight.resume(self.run, self.folder, self.started.append)
        self.assertEqual(overnight.auto_resume(self.run, self.folder, self.started.append)["id"], self.run)
        self.assertEqual(len(self.started), 1)
        overnight.resume(self.run, self.folder, self.started.append, deliberate=True)
        self.assertEqual(self.started[-1], self.run)

    def test_persisted_startup_recovery_preference(self):
        with self.assertRaisesRegex(ValueError, "existing approval"):
            overnight.set_recovery(self.run, True, self.folder)
        self.approve_stale()
        saved = overnight.set_recovery(self.run, True, self.folder)
        self.assertTrue(saved["recovery_enabled"])
        recovered = overnight.startup(self.folder, self.started.append)
        self.assertTrue(recovered["recovered"])
        self.assertEqual(self.started.count(self.run), 2)

    def test_startup_does_not_recover_worker_error_or_disabled_plan(self):
        self.approve_stale()
        self.assertFalse(overnight.startup(self.folder, self.started.append)["recovered"])
        overnight.set_recovery(self.run, True, self.folder)
        with closing(lab._connect(self.folder)) as db, db:
            db.execute("UPDATE plans SET error='crash' WHERE id=?", (self.run,))
        self.assertFalse(overnight.startup(self.folder, self.started.append)["recovered"])

    def test_auto_resume_requires_clean_crash_and_enabled_exact_plan(self):
        self.approve_stale()
        with closing(lab._connect(self.folder)) as db, db:
            db.execute("UPDATE plans SET error='worker failed' WHERE id=?", (self.run,))
        with self.assertRaisesRegex(ValueError, "worker error"):
            overnight.auto_resume(self.run, self.folder, self.started.append, enabled=True)
        self.assertEqual(len(self.started), 1)

    def test_windows_liveness_probe_never_calls_os_kill(self):
        class Kernel:
            def __init__(self):
                self.OpenProcess = lambda *_: 0
                self.CloseHandle = lambda *_: None
        kernel = Kernel()
        with patch.object(overnight.os, "name", "nt"), \
             patch.object(overnight.ctypes, "WinDLL", return_value=kernel, create=True), \
             patch.object(overnight.ctypes, "get_last_error", return_value=5, create=True), \
             patch.object(overnight.os, "kill") as kill:
            self.assertTrue(overnight._alive(12345))
            kill.assert_not_called()

    def test_resume_refuses_live_worker_and_completed_plan(self):
        self.approve_stale()
        with patch.object(overnight, "_alive", return_value=True):
            with self.assertRaisesRegex(ValueError, "still running"):
                overnight.resume(self.run, self.folder, self.started.append)
        self.assertEqual(self.started, [self.run])
        with closing(lab._connect(self.folder)) as db, db:
            db.execute("UPDATE plans SET heartbeat=?,pid=NULL WHERE id=?", (time.time() - lab.STALE - 1, self.run))
            for entry in lab.entries():
                report = {"key": entry["key"], "sharpe": 0}
                db.execute("INSERT INTO results VALUES (?,?,?)", (self.run, entry["key"], json.dumps(report)))
        with self.assertRaisesRegex(ValueError, "already complete"):
            overnight.resume(self.run, self.folder, self.started.append)

    def test_status_and_summary_are_read_only_for_partial_saved_results(self):
        self.approve_stale()
        with closing(lab._connect(self.folder)) as db, db:
            entry = lab.entries()[0]
            db.execute("INSERT INTO results VALUES (?,?,?)", (self.run, entry["key"],
                       json.dumps({"key": entry["key"], "sharpe": 0, "net": 0, "trades": 0, "wins": 0})))
        before = lab._read(self.folder, "SELECT id,heartbeat,pid,stop FROM plans")
        shown = overnight.status(self.folder)
        morning = overnight.summary(self.folder)
        after = lab._read(self.folder, "SELECT id,heartbeat,pid,stop FROM plans")
        self.assertEqual((shown["state"], shown["done"]), ("stopped", 1))
        self.assertEqual((morning["completed"], morning["total"], len(morning["errors"])), (1, shown["total"], shown["total"] - 1))
        self.assertEqual(before, after)
        self.assertFalse(morning["routing"])


if __name__ == "__main__":
    unittest.main()
