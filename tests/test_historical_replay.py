from datetime import UTC, date, datetime, timedelta
import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from trading_research.futures import historical_replay
from trading_research.futures.replay import Bar
from trading_research.futures.setups import Setup


def fixture():
    start = datetime(2024, 1, 2, 14, 30, tzinfo=UTC)
    bars = tuple(Bar(start + timedelta(minutes=i), "MNQH24", 100 + i, 104 + i, 98 + i, 102 + i)
                 for i in range(8))
    day = NS(date=date(2024, 1, 2), bars=bars)
    context = NS(length=len(bars))
    found = Setup(2, 1, 10, "Long, test", (("line", "Test level", 1, 2, 99, 103),))
    entry = {"key": "test", "setup": "gap_go", "reward": 1.0}
    report = {"name": "Test idea", "rule": "Test rule", "family": "session", "reward": 1.0,
              "log": [["2024-01-02", 1, 3, 1, 500, "target"]]}
    result = {"fills": [{"at": bars[3].at.isoformat(), "quantity": 1, "price_ticks": 104, "symbol": "MNQH24", "fee_cents": 100},
                        {"at": bars[5].at.isoformat(), "quantity": -1, "price_ticks": 120, "symbol": "MNQH24", "fee_cents": 100}],
              "net_cents": 500, "reason": "target"}
    return day, context, found, entry, report, result


class HistoricalReplayTests(unittest.TestCase):
    def test_reconstructs_and_verifies_saved_trade(self):
        day, context, found, entry, report, result = fixture()
        with (patch.object(historical_replay.lab, "report", return_value=report),
              patch.object(historical_replay.lab, "entries", return_value=[entry]),
              patch.object(historical_replay.setups, "market", return_value=([day], [context])),
              patch.object(historical_replay.lab, "_find", return_value=found),
              patch.object(historical_replay.lab, "_run", return_value=result)):
            out = historical_replay.replay("test", 0, "synthetic")
        self.assertEqual(out["evidence_source"], "reconstructed_and_verified")
        self.assertEqual((out["trade"]["side"], out["trade"]["signal_bar"], out["trade"]["quantity"]), (1, 3, 1))
        self.assertEqual((out["trade"]["entry"]["at"], out["trade"]["exit"]["at"]),
                         (day.bars[3].at.isoformat(), day.bars[5].at.isoformat()))
        self.assertEqual((out["bars"][3]["index"], out["bars"][3]["at"]), (3, day.bars[3].at.isoformat()))
        self.assertEqual(out["indicators"][0]["label"], "Test level")
        self.assertEqual((out["tick_size"], out["routing"]), (0.25, False))

    def test_an_older_run_replays_at_the_costs_it_was_graded_on(self):
        day, context, found, entry, report, result = fixture()
        costs = dict(historical_replay.lab.COSTS, fee_cents=100)
        with (patch.object(historical_replay.archive_reports, "last", return_value={"id": "old"}),
              patch.object(historical_replay.archive_reports, "report", return_value=report),
              patch.object(historical_replay.lab, "_read", return_value=[(json.dumps({"costs": costs}),)]),
              patch.object(historical_replay.lab, "entries", return_value=[entry]),
              patch.object(historical_replay.setups, "market", return_value=([day], [context])),
              patch.object(historical_replay.lab, "_find", return_value=found),
              patch.object(historical_replay.lab, "_run", return_value=result) as run):
            out = historical_replay.replay("test", 0, "synthetic")
        self.assertEqual(run.call_args.args[3], costs)
        self.assertEqual(out["evidence_source"], "reconstructed_and_verified")

    def test_uses_saved_log_if_detector_or_trade_cannot_be_verified(self):
        day, context, _, entry, report, result = fixture()
        result["net_cents"] = -100
        with (patch.object(historical_replay.lab, "report", return_value=report),
              patch.object(historical_replay.lab, "entries", return_value=[entry]),
              patch.object(historical_replay.setups, "market", return_value=([day], [context])),
              patch.object(historical_replay.lab, "_find", return_value=None),
              patch.object(historical_replay.lab, "_run", return_value=result)):
            out = historical_replay.replay("test", 0, "synthetic")
        self.assertEqual(out["evidence_source"], "saved_trade_log")
        self.assertEqual(out["trade"]["net_cents"], 500)
        self.assertIsNone(out["trade"]["entry"])
        self.assertEqual(out["indicators"], [])

    def test_rejects_invalid_and_out_of_range_indices(self):
        _, _, _, entry, report, _ = fixture()
        with patch.object(historical_replay.lab, "report", return_value=report):
            for index in (-1, True, 1):
                with self.assertRaises(ValueError):
                    historical_replay.replay("test", index, "synthetic")
            with self.assertRaises(ValueError):
                historical_replay.replay("test", 0.0, "synthetic")


if __name__ == "__main__":
    unittest.main()
