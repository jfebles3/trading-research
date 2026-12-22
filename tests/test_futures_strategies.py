import json
import unittest
from datetime import UTC, datetime, timedelta

from trading_research.futures.qualification import QualificationResult
from trading_research.futures.replay import Bar
from trading_research.futures.strategies import _score, monitor, propose, signals


def sample(closes, ranges=None):
    start = datetime(2027, 1, 4, 14, 30, tzinfo=UTC)
    bars = []
    for i, close in enumerate(closes):
        width = (ranges[i] if ranges else 2)
        bars.append(Bar(start + timedelta(minutes=i), "MNQH27", close, close + width,
                        close - width, close))
    return QualificationResult(True, tuple(bars), {"source": "test fixture"})


class FuturesStrategiesTests(unittest.TestCase):
    def setUp(self):
        self.calibration = [
            sample([100, 101, 100, 102, 101, 104, 106, 108, 109, 111, 112, 114]),
            sample([100, 99, 101, 100, 102, 105, 104, 108, 109, 111, 110, 113]),
            sample([100, 102, 101, 103, 102, 105, 107, 106, 109, 111, 112, 115]),
        ]

    def test_proposal_schema_budget_and_deduplication(self):
        p = {"name": "safe", "stop_ticks": 8, "reward_r": 2, "mode": "fixed",
             "family": "trend", "lookback": 3, "threshold_ticks": 1, "regime": "all"}
        ideas = propose([], proposals=json.dumps([p, p]), budget=2)
        self.assertEqual(len(ideas), 2)  # duplicate external proposal appears once; local fills budget
        self.assertEqual(ideas[0]["name"], "safe")
        self.assertLessEqual(len(propose(self.calibration, budget=3)), 3)
        local = propose(self.calibration, budget=12)
        self.assertEqual({idea["family"] for idea in local},
                         {"trend", "mean_reversion", "range_breakout"})
        with self.assertRaisesRegex(ValueError, "exactly"):
            propose([], proposals={**p, "max_contracts": 99})

    def test_causal_prefix_invariance_and_strategy_families(self):
        rows = self.calibration[0].bars
        for family in ("trend", "mean_reversion", "range_breakout"):
            idea = {"name": family, "stop_ticks": 8, "reward_r": 2, "mode": "fixed",
                    "family": family, "lookback": 3, "threshold_ticks": 1, "regime": "all"}
            whole = signals(idea, rows)
            for end in range(2, len(rows)):
                self.assertEqual(signals(idea, rows[:end]), whole[:end], family)
            self.assertEqual(len(whole), len(rows))
            self.assertTrue(all(v in (-1, 0, 1) for v in whole))

    def test_regime_filter_is_supported_and_outputs_are_bounded(self):
        idea = {"name": "active trend", "stop_ticks": 10, "reward_r": 1.5, "mode": "volatility",
                "family": "trend", "lookback": 3, "threshold_ticks": 1, "regime": "volatile"}
        result = signals(idea, self.calibration[0].bars)
        self.assertEqual(len(result), len(self.calibration[0].bars))

    def test_range_breakout_uses_idea_lookback(self):
        rows = sample([100, 101, 100, 104, 104, 104]).bars
        base = {"name": "range", "stop_ticks": 8, "reward_r": 2, "mode": "fixed",
                "family": "range_breakout", "threshold_ticks": 1, "regime": "all"}
        short = signals({**base, "lookback": 3}, rows)
        long = signals({**base, "lookback": 5}, rows)
        self.assertEqual(short[3], 1)
        self.assertEqual(long[3], 0)

    def test_calibration_score_exits_at_final_open(self):
        source = sample([100, 101, 100, 104, 105, 500]).bars
        last = source[-1]
        rows = source[:-1] + (Bar(last.at, last.symbol, 110, 500, 109, 500),)
        idea = {"name": "range", "stop_ticks": 8, "reward_r": 2, "mode": "fixed",
                "family": "range_breakout", "lookback": 3, "threshold_ticks": 1, "regime": "all"}
        score, count = _score(idea, [rows, rows])
        self.assertEqual(count, 2)
        self.assertEqual(score, 5)  # entry at bar 4 open=105; cutoff is final open=110

    def test_monitor_pauses_on_drawdown_streak_and_recent_deterioration(self):
        losses = [{"net_cents": -15_000, "r_multiple": -1.0, "fills": [{"quantity": 1}], "date": f"d{i}"}
                  for i in range(3)]
        outcome = monitor(losses)
        self.assertTrue(outcome["paused"])
        self.assertIn("three_consecutive_losses", outcome["reasons"])
        self.assertEqual(outcome["drawdown_cents"], 45_000)
        history = [{"net_cents": 100, "r_multiple": -1, "fills": [], "date": f"d{i}"}
                   for i in range(8)]
        self.assertIn("recent_r_deterioration", monitor(history)["reasons"])
        self.assertFalse(monitor([])["paused"])


if __name__ == "__main__":
    unittest.main()
