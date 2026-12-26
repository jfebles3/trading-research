import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from trading_research.futures import insights, lab


class FuturesInsightsTests(unittest.TestCase):
    def test_saved_finished_report_is_summarized_descriptively(self):
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "lab.sqlite3"
            with closing(sqlite3.connect(db_path)) as db:
                db.execute("BEGIN")
                db.execute("CREATE TABLE results (plan TEXT, key TEXT, report TEXT)")
                report = {"net": 250, "skipped": 1,
                          "log": [["2023-01-02", 1, 30, 1, 100, "target"],
                                  ["2023-01-03", 1, 45, 1, -50, "stop"],
                                  ["2023-01-04", -1, 180, 1, 200, "target"],
                                  ["2023-01-05", -1, 200, 1, 0, "time"]],
                          "calibration": [[.6, .5, 10]]}
                db.execute("INSERT INTO results VALUES (?,?,?)", ("run", "idea-1", json.dumps(report)))
                db.commit()
            status = {"ready": True, "state": "finished", "id": "run", "ideas": [
                {"key": "idea-1", "name": "Test idea", "checks": [False] + [True] * 9,
                 "passed": False}]}
            with patch.object(insights.lab, "status", return_value=status), \
                 patch.object(insights.probability, "score", return_value={"sample_size": 4}):
                result = insights.summary(temp)

            self.assertEqual(result["state"], "finished")
            self.assertEqual(result["failure_tallies"], [{"reason": lab.CHECKS[0], "count": 1}])
            self.assertEqual(result["grades"][0]["checks"][0], {"name": lab.CHECKS[0], "passed": False})
            self.assertEqual(result["scores"], {"idea-1": {"sample_size": 4}})
            self.assertEqual(result["calibration"][0]["bins"][0],
                             {"predicted": .6, "observed": .5, "n": 10})
            morning_long = next(row for row in result["conditional_rates"]
                                if row["time_of_day"] == "morning" and row["side"] == "long")
            self.assertEqual((morning_long["n"], morning_long["wins"], morning_long["targets"],
                              morning_long["stops"], morning_long["other"]), (2, 1, 1, 1, 0))
            self.assertEqual(morning_long["baseline_expectancy_cents"], 62.5)
            self.assertLess(morning_long["wilson_low"], .5)
            self.assertGreater(morning_long["wilson_high"], .5)
            midday_short = next(row for row in result["conditional_rates"]
                                if row["time_of_day"] == "midday" and row["side"] == "short")
            self.assertEqual((midday_short["targets"], midday_short["other"]), (1, 1))
            self.assertEqual(result["findings"][0]["kind"], "summary")
            self.assertIn("1 idea finished net positive", result["findings"][0]["text"])

    def test_unfinished_plan_returns_without_reading_reports(self):
        with patch.object(insights.lab, "status", return_value={"ready": True, "state": "running",
                                                                  "id": "run", "done": 1, "ideas": []}), \
             patch.object(insights, "_saved_reports", side_effect=AssertionError("must return early")):
            result = insights.summary("missing")
        self.assertEqual((result["state"], result["counts"]["reports"]), ("running", 1))

    def test_missing_lab_returns_empty_read_only_shape(self):
        with patch.object(insights.lab, "status", return_value={"ready": False, "state": "no data"}):
            result = insights.summary("missing")
        self.assertEqual(result["state"], "no data")
        self.assertEqual(result["conditional_rates"], [])
        self.assertFalse(result["routing"])


if __name__ == "__main__":
    unittest.main()
