import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from trading_research.futures import archive_reports


class FuturesArchiveReportsTests(unittest.TestCase):
    def test_snapshot_is_append_only_and_reads_saved_grades_without_regrading(self):
        with tempfile.TemporaryDirectory() as temp:
            status = {"ready": True, "state": "finished", "id": "abc123", "total": 2,
                      "ideas": [{"key": "one", "checks": [True], "passed": True},
                                {"key": "two", "checks": [False], "passed": False}],
                      "routing": False}
            reports = {"one": {"key": "one", "checks": [{"name": "A", "passed": True}], "net": 10},
                       "two": {"key": "two", "checks": [{"name": "A", "passed": False}], "net": -5}}
            with patch.object(archive_reports.lab, "status", return_value=status), \
                 patch.object(archive_reports.lab, "plan", return_value=("abc123", "{}", [
                     {"key": "one"}, {"key": "two"}])), \
                 patch.object(archive_reports.lab, "report", side_effect=lambda key, directory: reports[key]):
                result = archive_reports.snapshot(temp)
            self.assertTrue(result["captured"])
            self.assertEqual(result["reports"], 2)

            with patch.object(archive_reports.lab, "report", side_effect=AssertionError("must not regrade")):
                listing = archive_reports.list_runs(temp)
                saved = archive_reports.report("abc123", "two", temp)
            self.assertTrue(listing[0]["available"])
            self.assertEqual(listing[0]["grades"][1]["passed"], False)
            self.assertEqual(saved["checks"][0]["passed"], False)
            self.assertFalse(saved["routing"])
            self.assertEqual(archive_reports.last(temp, {"state": "waiting"})["ideas"], status["ideas"])
            self.assertIsNone(archive_reports.last(temp, {"state": "finished"}))

            with self.assertRaises(sqlite3.IntegrityError), closing(sqlite3.connect(Path(temp) / archive_reports.DB)) as db:
                db.execute("UPDATE reports SET report=? WHERE run_id=? AND key=?",
                           (json.dumps({"net": 999}), "abc123", "two"))

    def test_snapshot_rejects_unfinished_run_without_creating_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(archive_reports.lab, "status", return_value={"ready": True, "state": "running"}):
                with self.assertRaisesRegex(ValueError, "finished"):
                    archive_reports.snapshot(temp)
            self.assertFalse((Path(temp) / archive_reports.DB).exists())

    def test_missing_or_unknown_report_is_unavailable(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(archive_reports.list_runs(temp), [])
            with self.assertRaisesRegex(ValueError, "unavailable"):
                archive_reports.report("old", "idea", temp)


if __name__ == "__main__":
    unittest.main()
