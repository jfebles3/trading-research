from datetime import datetime, timezone
import unittest

from trading_research.futures.replay import Bar
from trading_research.futures.risk import run_session


UTC = timezone.utc


def bars(rows, symbol="MNQH27"):
    return [Bar(datetime(2027, 1, 4, 14, i, tzinfo=UTC), symbol, *row) for i, row in enumerate(rows)]


def run(rows, targets, **kwargs):
    options = dict(fee_cents=0, slippage_ticks=0, spread_ticks=0,
                   margin_cents=100, capital_cents=10_000, risk_cents=1_000)
    options.update(kwargs)
    return run_session(bars(rows), targets, **options)


class FuturesRiskTests(unittest.TestCase):
    def test_net_stop_and_break_even_include_both_sides_of_costs(self):
        rows = [(100, 101, 99, 100), (100, 112, 99, 111),
                (111, 113, 90, 94), (94, 96, 91, 95)]
        kwargs = dict(stop_ticks=8, reward_r=3, max_contracts=1, fee_cents=75,
                      slippage_ticks=1, spread_ticks=2)
        fixed = run(rows, [1, 0, 0, 0], **kwargs)
        self.assertEqual(fixed["r_multiple"], -1)
        self.assertEqual(fixed["risk_cents"], 750)
        tightened = run(rows, [1, 0, 0, 0], mode="breakeven", **kwargs)
        self.assertEqual(tightened["net_cents"], 0)
        self.assertEqual(tightened["risk_cents"], fixed["risk_cents"])
        gap = run(rows[:2] + [(85, 91, 81, 88), rows[-1]], [1, 0, 0, 0], **kwargs)
        self.assertLess(gap["r_multiple"], -1)
        target = run(rows[:1] + [(100, 152, 99, 150), rows[-1]], [1, 0, 0], **kwargs)
        self.assertEqual(target["reason"], "target")
        self.assertEqual(target["r_multiple"], 3)

    def test_fixed_risk_sizing_and_next_open_entry(self):
        data = bars([(100, 101, 99, 100), (103, 104, 102, 103),
                     (104, 107, 103, 106), (106, 108, 105, 107)])
        result = run_session(data, [1, 0, 0, 0], stop_ticks=4, reward_r=2,
                             fee_cents=0, slippage_ticks=0, spread_ticks=0,
                             margin_cents=100, capital_cents=10_000,
                             risk_cents=1_000)
        # Per contract risk = 4 ticks * 50c; max contracts caps sizing at three.
        self.assertEqual(result["risk_cents"], 600)
        self.assertEqual(result["fills"][0]["at"], data[1].at.isoformat())
        self.assertEqual(result["fills"][0]["quantity"], 3)
        self.assertEqual(result["reason"], "cutoff")
        self.assertEqual(result["net_cents"], 450)
        self.assertAlmostEqual(result["r_multiple"], 0.75)

    def test_stop_exit_and_same_bar_stop_wins_over_reward_target(self):
        result = run([(100, 101, 99, 100), (100, 110, 90, 101),
                      (100, 101, 99, 100)], [1, 0, 0], stop_ticks=4,
                     reward_r=2, max_contracts=1)
        self.assertEqual(result["reason"], "stop")
        self.assertEqual([x["quantity"] for x in result["fills"]], [1, -1])
        self.assertEqual(result["fills"][-1]["price_ticks"], 96)
        self.assertEqual(result["net_cents"], -200)
        self.assertAlmostEqual(result["r_multiple"], -1)

    def test_gap_through_stop_exits_worse_than_stop_price(self):
        result = run([(100, 101, 99, 100), (100, 101, 99, 100),
                      (90, 92, 88, 90), (91, 92, 90, 91)],
                     [1, 0, 0, 0], stop_ticks=4, reward_r=2,
                     max_contracts=1, slippage_ticks=1)
        self.assertEqual(result["reason"], "stop")
        self.assertEqual(result["fills"][-1]["price_ticks"], 89)

    def test_cost_budget_limits_quantity_and_charges_both_sides(self):
        data = bars([(100, 101, 99, 100), (100, 101, 99, 100),
                     (100, 101, 99, 100)])
        result = run_session(data, [1, 0, 0], stop_ticks=4, reward_r=2,
                             fee_cents=75, slippage_ticks=1, spread_ticks=2,
                             margin_cents=100, capital_cents=10_000,
                             risk_cents=1_000, max_contracts=3)
        # 4 stop ticks + four round-trip execution ticks + two fees = 550c/lot.
        self.assertEqual(result["risk_cents"], 550)
        self.assertEqual(result["fills"][0]["quantity"], 1)
        self.assertEqual(result["fills"][0]["fee_cents"], 75)
        self.assertEqual(result["net_cents"], -350)

    def test_trailing_and_breakeven_only_tighten_for_future_bars(self):
        data = [(100, 101, 99, 100), (100, 105, 99, 104),
                (103, 104, 100, 102), (102, 103, 101, 102)]
        trail = run(data, [1, 0, 0, 0], stop_ticks=5, reward_r=9,
                    mode="trailing", max_contracts=1)
        self.assertEqual(trail["reason"], "stop")
        self.assertEqual(trail["fills"][-1]["price_ticks"], 100)
        be = run(data, [1, 0, 0, 0], stop_ticks=5, reward_r=9,
                 mode="breakeven", max_contracts=1)
        self.assertEqual(be["reason"], "stop")
        self.assertEqual(be["fills"][-1]["price_ticks"], 100)

    def test_volatility_and_structure_modes_never_widen_hard_stop(self):
        data = [(100, 110, 90, 100), (100, 102, 98, 101),
                (101, 102, 100, 101), (101, 102, 100, 101)]
        for mode in ("volatility", "structure"):
            result = run(data, [1, 0, 0, 0], stop_ticks=3,
                         reward_r=2, mode=mode, max_contracts=1)
            self.assertGreaterEqual(result["stop_ticks"], 1)
            self.assertLessEqual(result["stop_ticks"], 3)

    def test_no_signal_cutoff_and_time_exit(self):
        data = [(100, 101, 99, 100), (100, 101, 99, 100),
                (101, 102, 100, 101), (102, 103, 101, 102),
                (103, 104, 102, 103)]
        none = run(data, [0] * len(data), stop_ticks=4, reward_r=2)
        self.assertEqual((none["net_cents"], none["risk_cents"], none["r_multiple"]), (0, 0, None))
        timed = run(data, [1, 0, 0, 0, 0], stop_ticks=10, reward_r=5,
                    max_hold=2, max_contracts=1)
        self.assertEqual(timed["reason"], "time")
        self.assertEqual(timed["fills"][-1]["at"], bars(data)[3].at.isoformat())

    def test_rejects_invalid_signals_time_grid_and_parameters(self):
        data = bars([(100, 101, 99, 100), (100, 101, 99, 100)])
        for kwargs in ({"stop_ticks": 0, "reward_r": 1},
                       {"stop_ticks": 2, "reward_r": 0},
                       {"stop_ticks": 2, "reward_r": 1, "mode": "loose"}):
            with self.assertRaises(ValueError):
                run_session(data, [0, 0], **kwargs)
        with self.assertRaisesRegex(ValueError, "targets"):
            run_session(data, [2, 0], stop_ticks=2, reward_r=1)


if __name__ == "__main__":
    unittest.main()
