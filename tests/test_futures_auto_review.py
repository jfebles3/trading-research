import json
import unittest
from types import SimpleNamespace as Record
from unittest.mock import patch

from trading_research.futures import auto_review as review


class AutoReviewTests(unittest.TestCase):
    def setUp(self):
        review._scan.cache_clear()
        self.addCleanup(review._scan.cache_clear)
        self.day = Record(date="2020-01-02", bars=[
            Record(low_ticks=n, high_ticks=n + 1) for n in (1, 3, 5, 7)])

    def test_unfinished_run_does_not_read_market(self):
        with (patch.object(review.lab, "status", return_value={"state": "running"}),
              patch.object(review.archive_reports, "last", return_value=None),
              patch.object(review.evidence, "_market") as market):
            self.assertEqual(review.summary(), {"state": "running", "routing": False})
            market.assert_not_called()

    def test_shared_signal_checked_once_without_outcome_or_future_bars(self):
        entries = [dict(key=k, setup="night_reject", name="Overnight") for k in ("a", "b")]
        reports = [(k, json.dumps(dict(trades=1, log=[[self.day.date, 1, 3, 1, net, "exit"]])))
                   for k, net in (("a", 100), ("b", -100))]
        hit = Record(side=1, at=2, stop_ticks=2, marks=[("point", "Rejected", 2, 2, 1, 1)])
        with (patch.object(review.lab, "status", return_value=dict(state="finished", id="abc")),
              patch.object(review.lab, "_read", return_value=reports),
              patch.object(review.lab, "entries", return_value=entries),
              patch.object(review.evidence, "_market", return_value=([self.day], [None])),
              patch.object(review.setups, "find", return_value=hit) as find,
              patch.object(review.evidence, "mark_review") as mark, patch.object(review.lab, "_run") as run):
            result = review.summary()
            self.assertEqual((result["trades"], result["checked"], result["flagged"]), (2, 1, 1))
            self.assertIn("Earlier extreme", result["issues"][0]["reason"])
            find.assert_called_once_with("night_reject", self.day.bars[:3], None, start=2, accept=None)
            mark.assert_not_called()
            run.assert_not_called()

    def test_inverted_gap_and_wrong_direction(self):
        hit = Record(side=-1, at=2, stop_ticks=1, marks=[("zone", "Gap", 0, 2, 2, 5)])
        with patch.object(review.setups, "find", return_value=hit):
            check = lambda side: review._check({"setup": "sweep_gap"}, self.day, None, side, 2)
            self.assertIsNone(check(-1))
            self.assertIn("direction", check(1))
            hit.marks = [("zone", "Gap", 0, 3, 2, 5)]
            self.assertIn("bounds", check(-1))
