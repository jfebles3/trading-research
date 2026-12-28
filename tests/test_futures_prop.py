"""Made-up sessions and generated prices only. Every expected number is worked out by hand in the comments."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from tests.test_futures_study import make_days
from trading_research.futures import history, ideas, risk, server, study, sweep
from trading_research.futures import prop
from trading_research.futures.prop import Day
from trading_research.futures.replay import Bar

FLAT = Day(0, 0, 0, 0)
GOOD = {"win": 50, "reward": 2, "stop": 10, "micros": 2, "path": "standard", "daily": True}


def day(net, low=None, high=None, contracts=1):
    return Day(net, min(0, net) if low is None else low, max(0, net) if high is None else high, contracts)


def rules(**extra):
    base = dict(target=100_000, max_loss=500, trail="eod", daily_loss=None, eval_consistency=None, min_days=1,
                eval_contracts=50, scaling=((0, 50),), win_days=1, win_day=100, payout_consistency=None,
                payout_days=3, payout_share=0.5, payout_cap=10 ** 6, payout_min=1, split=0.9, payout_fee=10,
                monthly=100, reset=70, activation=250, month_days=3)
    return replace(prop.PRESETS["standard"], **(base | extra))


def gross(out):
    return [g for _, g in out["payouts"]]


class EvaluationTests(unittest.TestCase):
    def check(self, days, outcome, used, balance=None, **extra):
        out = prop.evaluate(days, rules(**extra))
        self.assertEqual((out["outcome"], out["days"]), (outcome, used), days)
        if balance is not None:
            self.assertEqual(out["balance"], balance, days)

    def test_eod_trail_locks_at_zero_and_ignores_the_high(self):
        # +300 then +300: floor -500 -> -200 -> min(0, 600-500) = 0.
        self.check([day(300), day(300), day(-100, low=-600)], "failed", 3)  # 600-600 = 0 touches the floor
        self.check([day(300), day(300), day(-100, low=-599)], "open", 3, 500)
        # after +300 the floor is -200: 300-500 = -200 touches it, 300-499 does not
        self.check([day(300), day(0, low=-500)], "failed", 2)
        self.check([day(300), day(0, low=-499)], "open", 2, 300)
        # the floor never goes above 0: with 5000 banked only 5000 of room is left
        self.check([day(5000), day(0, low=-4999)], "open", 2, 5000)
        self.check([day(5000), day(0, low=-5000)], "failed", 2)
        # eod does not look at the high: floor stays -500
        self.check([day(0, high=400), day(0, low=-450)], "open", 2, 0)

    def test_intraday_trail_follows_the_high_before_testing_the_low(self):
        # high +400 lifts the floor to min(0, 0+400-500) = -100
        self.check([day(0, high=400), day(0, low=-100)], "open", 2, 0)  # eod: same days survive
        self.check([day(0, high=400), day(0, low=-99)], "open", 2, 0, trail="intraday")
        self.check([day(0, high=400), day(0, low=-100)], "failed", 2, trail="intraday")
        # best came first even on the same session
        self.check([day(0, low=-450, high=400)], "failed", 1, trail="intraday")
        self.check([day(0, low=-450, high=400)], "open", 1, 0)
        # high 499 -> floor min(0, -1) = -1
        self.check([day(0, high=499), day(0, low=-1)], "failed", 2, trail="intraday")

    def test_static_floor_never_moves(self):
        self.check([day(300)] * 3 + [day(-100, low=-1399)], "open", 4, 800, trail="static")  # 900-1399 = -499
        self.check([day(300)] * 3 + [day(-100, low=-1400)], "failed", 4, trail="static")
        self.check([day(1000), day(0, low=-1499)], "open", 2, 1000, trail="static")
        self.check([day(1000), day(0, low=-1500)], "failed", 2, trail="static")
        self.check([day(1000), day(0, low=-1000)], "failed", 2)  # eod would have locked at 0

    def test_exact_touch_and_unrealized_low_on_a_winning_day(self):
        self.check([day(0, low=-500)], "failed", 1)
        self.check([day(0, low=-499)], "open", 1, 0)
        self.check([day(200, low=-600, high=200)], "failed", 1)  # closed green, still dead
        self.check([day(200, low=-499, high=200)], "open", 1, 200)

    def test_daily_stop_comes_before_the_breach_unless_both_are_gapped(self):
        self.check([day(-400)], "open", 1, -400, daily_loss=300)  # min(-400, -300) = -400, no breach
        self.check([day(-100, low=-400)], "open", 1, -300, daily_loss=300)  # low touched the stop, closed at -300
        self.check([day(-100, low=-400)], "open", 1, -100)  # no daily stop set
        # floor -500 is not below -400-300, so next day the plain breach test applies: -400-250 = -650
        self.check([day(-400), day(-250)], "failed", 2, daily_loss=300)
        self.check([day(-400), day(-90)], "open", 2, -490, daily_loss=300)
        self.check([day(-600)], "failed", 1, daily_loss=300)  # gap through the stop and the floor

    def test_consistency_raises_the_target(self):
        # best day 600 at 0.5 needs 1200; 1100 is not enough, 1200 is
        self.check([day(600), day(500)], "open", 2, 1100, target=1000, eval_consistency=0.5, max_loss=5000)
        self.check([day(600), day(500), day(100)], "passed", 3, 1200, target=1000, eval_consistency=0.5, max_loss=5000)
        # a $2,200 best day at 0.55 needs $4,000
        self.check([day(220_000), day(179_999)], "open", 2, target=300_000, eval_consistency=0.55, max_loss=10 ** 7)
        self.check([day(220_000), day(180_000)], "passed", 2, target=300_000, eval_consistency=0.55, max_loss=10 ** 7)

    def test_min_days_counts_only_traded_sessions(self):
        self.check([day(1000), FLAT, day(1), day(1)], "passed", 4, 1002, target=1000, min_days=3)
        self.check([day(1000), FLAT, day(1)], "open", 3, 1001, target=1000, min_days=3)
        self.check([day(1000)], "passed", 1, target=1000, min_days=1)

    def test_evaluation_contract_limit_and_skipped_sessions(self):
        # size 3 is cut to the limit of 2 micros: 100 * 2 = 200 each
        out = prop.evaluate([day(100)] * 2, rules(target=400, eval_contracts=2), size=3)
        self.assertEqual((out["outcome"], out["days"], out["balance"]), ("passed", 2, 400))
        out = prop.evaluate([day(100)] * 2, rules(target=400, eval_contracts=2))
        self.assertEqual((out["outcome"], out["balance"]), ("open", 200))
        # 5 micros against a limit of 2 trade 2 micros at 2/5 of the money: 100 -> 40
        big = Day(100, -50, 100, 5)
        out = prop.evaluate([big], rules(target=40, eval_contracts=2))
        self.assertEqual((out["outcome"], out["days"], out["balance"]), ("passed", 1, 40))
        out = prop.evaluate([big, day(360)], rules(target=400, eval_contracts=2, min_days=2))
        self.assertEqual((out["outcome"], out["days"], out["balance"]), ("passed", 2, 400))
        # the scaled low is round(-50 * 2 / 5) = -20: floor -500 is not touched, but -1250 scaled is -500
        out = prop.evaluate([Day(0, -1250, 0, 5)], rules(eval_contracts=2))
        self.assertEqual(out["outcome"], "failed")
        out = prop.evaluate([Day(0, -1245, 0, 5)], rules(eval_contracts=2))  # round(-498) -> open
        self.assertEqual(out["outcome"], "open")


class FundedTests(unittest.TestCase):
    def test_standard_payout_cap_counters_and_received(self):
        r = rules(win_days=2, payout_cap=140)
        out = prop.fund([day(100)] * 4, r)
        # s2: balance 200, int(100) -> 100; floor 0, balance 100. s3-s4 win days again: balance 300, int(150) capped 140
        self.assertEqual((out["outcome"], out["days"], gross(out)), ("open", 4, [100, 140]))
        self.assertEqual(gross(prop.fund([day(100)] * 3, r)), [100])  # counters restarted: one win day is not enough
        self.assertEqual(prop.received(100, r), 80)  # round(90) - 10
        self.assertEqual(prop.received(100_000, prop.PRESETS["standard"]), 87_000)
        self.assertEqual(prop.received(50, r), 35)

    def test_standard_payout_minimum_and_positive_profit(self):
        out = prop.fund([day(100)] * 3, rules(win_days=2, payout_min=150))
        self.assertEqual(gross(out), [150])  # 100 at s2 is under the minimum; s3 balance 300 -> 150
        # balances -300, -200, -100, 50: two win days but profit <= 0 until the last session
        out = prop.fund([day(-300), day(100), day(100), day(150)], rules(win_days=2))
        self.assertEqual(gross(out), [25])
        out = prop.fund([day(-300), day(100), day(100)], rules(win_days=2))
        self.assertEqual(gross(out), [])

    def test_floor_is_zero_after_a_payout_and_a_loss_closes_the_account(self):
        r = rules(win_days=2)
        out = prop.fund([day(100)] * 2 + [day(-50, low=-99)], r)  # balance 100 after payout: 100-99 = 1
        self.assertEqual((out["outcome"], gross(out)), ("open", [100]))
        out = prop.fund([day(100)] * 2 + [day(-50, low=-100)], r)  # touches 0
        self.assertEqual((out["outcome"], out["days"], gross(out)), ("closed", 3, [100]))

    def test_consistency_payouts(self):
        r = rules(win_days=0, payout_consistency=0.4, payout_days=3)
        self.assertEqual(gross(prop.fund([day(100)] * 3, r)), [150])  # profit 300, best 100 <= 120
        # best 300 needs profit 750+: days 3-6 give 400, 500, 600, 700; day 7 gives 800 and 0.4*800 = 320
        out = prop.fund([day(300), day(50), day(50)] + [day(100)] * 4, r)
        self.assertEqual(gross(out), [400])
        self.assertEqual(gross(prop.fund([day(100), day(100), FLAT, FLAT], r)), [])  # only 2 traded sessions

    def test_scaling_uses_the_balance_at_the_previous_close(self):
        r = rules(win_days=3, scaling=((0, 2), (150, 3), (200, 5)))
        # s1 limit 2 -> 150; s2 balance 150 -> limit 3 -> 150 (300); s3 balance 300 -> 5 -> 250 (550)
        days = [Day(75, 0, 75, 1), Day(50, 0, 50, 1), Day(50, 0, 50, 1)]
        self.assertEqual(gross(prop.fund(days, r, size=10)), [275])  # int(550 * 0.5)

    def test_oversized_sessions_trade_the_limit_at_a_fraction_of_the_money(self):
        r = rules(win_days=3, scaling=((0, 2), (150, 3), (200, 5)))
        # s1: 6 micros, limit 2 -> round(300 * 2/6) = 100; s2 balance 100 -> limit 2 -> 150 (250); s3 -> limit 5 -> 250
        days = [Day(300, 0, 300, 6), Day(75, 0, 75, 1), Day(50, 0, 50, 1)]
        self.assertEqual(gross(prop.fund(days, r, size=10)), [250])  # balance 500
        # 25 micros at balance 0 with the real standard table trade 20 at 20/25 of the money: 500 -> 400
        std = rules(win_days=1, win_day=400, scaling=((0, 20),))
        self.assertEqual(gross(prop.fund([Day(500, 0, 500, 25)], std)), [200])


class CareerTests(unittest.TestCase):
    def career(self, days, **extra):
        return prop.career(days, rules(target=100, **extra))

    def test_monthly_fee_renews_every_month_days_but_not_when_the_days_run_out(self):
        out = self.career([FLAT] * 6)  # charged at s1 and s4; s7 does not exist
        self.assertEqual((out["attempts"], out["fees_cents"], out["net_cents"], out["first_payout"]), (1, 200, -200, None))
        self.assertEqual((out["passes"], out["failed"], out["closed"], out["payouts"], out["received_cents"]), (0,) * 5)
        self.assertEqual(self.career([FLAT] * 7)["fees_cents"], 300)

    def test_failed_evaluation_resets_next_session_and_restarts_the_clock(self):
        bad = day(-500)
        out = self.career([bad, FLAT, FLAT])
        self.assertEqual((out["attempts"], out["failed"], out["fees_cents"]), (2, 1, 170))
        out = self.career([bad])
        self.assertEqual((out["attempts"], out["failed"], out["fees_cents"]), (1, 1, 100))
        # reset at s3 restarts the clock: next monthly would be s6. Without a restart s4 would add 100.
        self.assertEqual(self.career([FLAT, bad, FLAT, FLAT, FLAT])["fees_cents"], 170)

    def test_activation_funded_close_and_new_evaluation(self):
        win, bad = day(100), day(-500)
        out = self.career([win])
        self.assertEqual((out["passes"], out["fees_cents"]), (1, 100))  # no activation: no session left
        self.assertEqual(self.career([win, FLAT])["fees_cents"], 350)
        out = self.career([win, bad, FLAT])
        self.assertEqual((out["attempts"], out["passes"], out["closed"], out["failed"], out["fees_cents"]),
                         (2, 1, 1, 0, 450))
        self.assertEqual(self.career([win, bad])["fees_cents"], 350)  # no new evaluation without a session

    def test_payout_is_received_net_of_split_and_fee(self):
        out = self.career([day(100), day(100)])  # funded win day: int(100 * 0.5) = 50 -> 45 - 10 = 35
        self.assertEqual((out["payouts"], out["received_cents"], out["fees_cents"], out["net_cents"], out["first_payout"]),
                         (1, 35, 350, -315, 2))


class SimulationTests(unittest.TestCase):
    def setUp(self):
        self.days = [day(100), day(-80, low=-120), day(40, low=-10, high=90), FLAT] * 20
        self.rules = rules(target=100)

    def test_deterministic_and_json_safe(self):
        a = prop.simulate(self.days, self.rules, paths=20, horizon=30)
        self.assertEqual(a, prop.simulate(self.days, self.rules, paths=20, horizon=30))
        self.assertNotEqual(a, prop.simulate(self.days, self.rules, paths=20, horizon=30, seed=7))
        self.assertEqual(json.loads(json.dumps(a, allow_nan=False)), a)

    def test_bounds_and_invariants(self):
        a = prop.simulate(self.days, self.rules, paths=20, horizon=30)
        self.assertEqual(set(a), {"paths", "horizon", "sessions", "attempts", "pass_rate", "payout_chance",
                                  "profit_chance", "mean_net_cents", "median_net_cents", "p5_net_cents",
                                  "p95_net_cents", "mean_fees_cents", "mean_received_cents", "failed_per_path",
                                  "closed_per_path", "median_first_payout"})
        self.assertEqual((a["paths"], a["horizon"], a["sessions"]), (20, 30, 80))
        self.assertGreaterEqual(a["attempts"], 20)
        for k in ("pass_rate", "payout_chance", "profit_chance"):
            self.assertTrue(0 <= a[k] <= 1, k)
        self.assertLessEqual(a["p5_net_cents"], a["median_net_cents"])
        self.assertLessEqual(a["median_net_cents"], a["p95_net_cents"])
        self.assertGreaterEqual(a["p95_net_cents"], a["mean_net_cents"] - 10 ** 9)
        self.assertGreaterEqual(a["failed_per_path"], 0)
        self.assertGreaterEqual(a["closed_per_path"], 0)

    def test_minimum_length_and_a_hand_checked_constant_record(self):
        with self.assertRaises(ValueError):
            prop.simulate(self.days[:59], self.rules)
        flat = prop.simulate([FLAT] * 60, self.rules, paths=10, horizon=30)
        # monthly paid at s1 and s22 (month_days 3 -> every 3rd session in rules(); use the real figure below)
        charges = len(range(0, 30, self.rules.month_days))
        self.assertEqual(flat["mean_net_cents"], -100 * charges)
        self.assertEqual((flat["median_net_cents"], flat["p5_net_cents"], flat["p95_net_cents"]), (-100 * charges,) * 3)
        self.assertEqual((flat["pass_rate"], flat["payout_chance"], flat["profit_chance"], flat["attempts"]), (0, 0, 0, 10))
        self.assertIsNone(flat["median_first_payout"])


class ControlTests(unittest.TestCase):
    def test_no_edge_removes_the_average_and_keeps_the_invariants(self):
        days = [Day(100, -20, 150, 1), Day(300, 0, 300, 1), FLAT, Day(-100, -200, 50, 2)]
        # traded average (100 + 300 - 100) / 3 = 100
        self.assertEqual(prop.no_edge(days), [Day(0, -120, 50, 1), Day(200, -100, 200, 1), FLAT, Day(-200, -300, 0, 2)])

    def verdict(self, result, control, chance=0.9):
        base = [day(100), day(-50)] * 40
        control_days = prop.no_edge(base)

        def fake(days, r, *a, **k):
            return dict(mean_net_cents=control if list(days) == control_days else result, profit_chance=chance)

        with patch.object(prop, "simulate", fake):
            out = prop.compare(base, prop.PRESETS["standard"])
        self.assertEqual(out["rules"], {"name": prop.PRESETS["standard"].name, "checked": "2026-12-25"})
        return out["verdict"]

    def test_verdict_order(self):
        lose = "Loses money after fees."
        luck = "Makes money here, but so does the same record with its average profit removed. That is payout luck, not an edge."
        half = "Profitable on average, but most simulated years still lose money."
        good = "Profitable after fees in most simulated years. The inputs still have to be proven."
        self.assertEqual(self.verdict(0, 50), lose)
        self.assertEqual(self.verdict(-5, 50), lose)
        self.assertEqual(self.verdict(120, 60), luck)  # exactly twice the control
        self.assertEqual(self.verdict(121, 60, 0.3), half)
        self.assertEqual(self.verdict(100, 0, 0.6), good)
        self.assertEqual(self.verdict(100, -20, 0.5), good)


class AssumedTests(unittest.TestCase):
    def test_costs_and_exits_follow_the_formula(self):
        out = prop.assumed(50, 2, 10, 2, sessions=1000)
        # risk 10 * 200 * 2 = 4000; cost 2 * (100 + (1 + 1) * 50) = 400 per micro = 800; win 8000-800, loss -4000-800
        self.assertEqual(len(out), 1000)
        self.assertEqual({d.net for d in out}, {7200, -4800})
        self.assertEqual(sum(d.net > 0 for d in out), 500)  # exactly round(1000 * 50 / 100)
        self.assertEqual(sum(d.net > 0 for d in prop.assumed(33, 2, 10, 2, sessions=100)), 33)
        for d in out:
            self.assertTrue(all(type(v) is int for v in d))
            self.assertEqual(d.contracts, 2)
            self.assertLessEqual(d.low, min(0, d.net))
            self.assertGreaterEqual(d.high, max(0, d.net))
            if d.net > 0:
                self.assertEqual(d.high, 7200)
                self.assertTrue(-4800 <= d.low <= -800, d)  # worst between -risk-cost and -cost
            else:
                self.assertEqual(d.low, -4800)
                self.assertTrue(0 <= d.high <= 7200, d)
        self.assertEqual(out, prop.assumed(50, 2, 10, 2, sessions=1000))
        self.assertNotEqual(out, prop.assumed(50, 2, 10, 2, sessions=1000, seed=3))

    def test_costs_come_from_the_study_table(self):
        costs = {**study.COSTS["MNQ"], "fee_cents": 175, "slippage_ticks": 3, "spread_ticks": 3}
        with patch.dict(study.COSTS, {"MNQ": costs}):
            out = prop.assumed(50, 2, 10, 2, sessions=200)
        # cost per micro 2 * (175 + (3 + 2) * 50) = 850, so 1700 for two: win 8000-1700, loss -4000-1700
        self.assertEqual({d.net for d in out}, {6300, -5700})

    def test_a_firm_can_set_its_own_commission(self):
        # cost per micro 2 * (50 + (1 + 1) * 50) = 300
        self.assertEqual({d.net for d in prop.assumed(50, 2, 10, 1, sessions=100, fee_cents=50)}, {3700, -2300})
        from trading_research.futures import lab
        self.assertEqual(lab.COSTS["fee_cents"], prop.PRESETS["lucid"].fee_cents)
        self.assertEqual(study.COSTS["MNQ"]["fee_cents"], 100)  # earlier studies keep the costs they were graded on
        payload = dict(win=50, reward=2, stop=10, micros=1, path="lucid", daily=False)
        with patch.object(prop, "assumed", side_effect=RuntimeError) as made:
            for path, fee in (("lucid", 50), ("standard", None)):
                with self.assertRaises(RuntimeError):
                    prop.run(payload | dict(path=path))
                self.assertEqual(made.call_args.kwargs["fee_cents"], fee)

    def test_rates_and_validation(self):
        self.assertEqual(sum(d.net > 0 for d in prop.assumed(99, 2, 10, 1, sessions=300)), 297)
        odd = prop.assumed(50, 2, 20.5, 1, sessions=100)  # risk 4100, cost 400
        self.assertEqual({d.net for d in odd}, {7800, -4500})
        self.assertTrue(all(type(v) is int for d in odd for v in d))
        for args in ((1, 0.1, 1, 1), (99, 20, 500, 50)):
            self.assertEqual(len(prop.assumed(*args, sessions=5)), 5)
        bad = [(0, 2, 10, 2), (100, 2, 10, 2), (True, 2, 10, 2), (float("nan"), 2, 10, 2), (50, 0.05, 10, 2),
               (50, 21, 10, 2), (50, True, 10, 2), (50, float("nan"), 10, 2), (50, 2, 0.5, 2), (50, 2, 501, 2),
               (50, 2, float("nan"), 2), (50, 2, 10, 0), (50, 2, 10, 51), (50, 2, 10, 1.5), (50, 2, 10, True)]
        for args in bad:
            with self.assertRaises(ValueError, msg=args):
                prop.assumed(*args, sessions=5)

    def test_rules_are_validated(self):
        standard = prop.PRESETS["standard"]
        for bad in (dict(trail="weekly"), dict(target=0), dict(max_loss=-1), dict(month_days=0), dict(daily_loss=0),
                    dict(payout_share=0), dict(split=1.5), dict(monthly=-1), dict(fee_cents=-1), dict(scaling=()),
                    dict(scaling=((10, 5),)), dict(scaling=((0, 5), (0, 6))), dict(scaling=((0, 5), (100, 6), (50, 7)))):
            with self.assertRaises(ValueError, msg=bad):
                replace(standard, **bad)
        self.assertIsNone(replace(standard, daily_loss=None).daily_loss)
        self.assertEqual(set(prop.PRESETS), {"standard", "consistency", "lucid", "rapid"})
        self.assertEqual({p for f in prop.FIRMS for p in f["paths"]}, set(prop.PRESETS))
        self.assertIn(prop.FIRM, prop.PRESETS)
        self.assertEqual(prop.PRESETS["consistency"].win_days, 0)
        self.assertEqual(prop.PRESETS["consistency"].payout_consistency, 0.40)


class FirmDifferenceTests(unittest.TestCase):
    def test_lock_above_zero_applies_to_the_trail_and_after_a_payout(self):
        r = rules(lock=100, win_days=0, payout_min=100)
        self.assertEqual(prop.evaluate([day(5000), day(0, low=-4900)], r)["outcome"], "failed")
        self.assertEqual(prop.evaluate([day(5000), day(0, low=-4899)], r)["outcome"], "open")
        # 400 pays 200, leaving 200 with the floor at 100
        self.assertEqual(prop.fund([day(400), day(-99)], r)["outcome"], "open")
        self.assertEqual(prop.fund([day(400), day(-100)], r)["outcome"], "closed")

    def test_buffer_and_payout_count(self):
        r = rules(win_days=0, payout_share=1.0, buffer=300)
        self.assertEqual(gross(prop.fund([day(300), day(50)], r)), [50])
        out = prop.fund([day(400), day(400), day(400)], rules(win_days=0, max_payouts=2))
        self.assertEqual((out["outcome"], len(out["payouts"]), out["days"]), ("live", 2, 2))

    def test_funded_account_can_trail_during_the_day(self):
        days = [day(0, high=400), day(0, low=-100)]
        r = rules(funded_trail="intraday")
        self.assertEqual(prop.evaluate(days, r)["outcome"], "open")
        self.assertEqual(prop.fund(days, r)["outcome"], "closed")

    def test_fan_matches_the_evaluation_rules(self):
        days = prop.assumed(50, 1.5, 25, 6)
        for run in prop.fan(days, prop.PRESETS["lucid"], paths=30):
            self.assertEqual(run["path"][0], 0)
            if run["end"] == "passed":
                self.assertGreaterEqual(run["path"][-1], 3000)


class FromResultTests(unittest.TestCase):
    START = datetime(2020, 1, 2, 14, 30, tzinfo=timezone.utc)

    def session(self, rows, targets, cutoff=False):
        if not cutoff:  # the last bar is always the flat cutoff, so add one after the exit bar
            rows = [*rows, (40000, 40000, 40000, 40000)]
            targets = [*targets, 0]
        bars = [Bar(self.START + timedelta(minutes=i), "MNQH17", *r) for i, r in enumerate(rows)]
        result = risk.run_session(bars, targets, stop_ticks=4, reward_r=2, risk_cents=10_000, fee_cents=10,
                                  slippage_ticks=0, spread_ticks=0, max_hold=100)
        return result, bars

    # Entry at 40000 with 3 micros (50 cents a tick). Stop 4 ticks away, target 10 ticks away, fees 30 each way.
    def test_long_target_counts_only_the_adverse_side_of_the_exit_bar(self):
        result, bars = self.session([(40000, 40001, 39999, 40000), (40000, 40003, 39998, 40001),
                                     (40001, 40012, 39997, 40005)], [1, 0, 0])
        self.assertEqual((result["reason"], result["net_cents"]), ("target", 1440))  # 10 * 150 - 60
        # entry bar worst (39998-40000)*150-30 = -330, exit bar adverse (39997-40000)*150-30 = -480
        self.assertEqual(prop.from_result(result, bars), Day(1440, -480, 1440, 3))

    def test_long_stop_counts_only_the_favourable_side_of_the_exit_bar(self):
        result, bars = self.session([(40000, 40001, 39999, 40000), (40000, 40003, 39998, 40001),
                                     (39999, 40005, 39995, 39996)], [1, 0, 0])
        self.assertEqual((result["reason"], result["net_cents"]), ("stop", -660))  # -4 * 150 - 60
        # best: exit bar high (40005-40000)*150-30 = 720; the low of 39995 is not counted, net -660 is the low
        self.assertEqual(prop.from_result(result, bars), Day(-660, -660, 720, 3))

    def test_cutoff_ignores_the_range_of_the_last_bar(self):
        result, bars = self.session([(40000, 40001, 39999, 40000), (40000, 40003, 39998, 40001),
                                     (40001, 40050, 39900, 40000)], [1, 0, 0], cutoff=True)
        self.assertEqual((result["reason"], result["net_cents"]), ("cutoff", 90))  # 1 * 150 - 60
        self.assertEqual(prop.from_result(result, bars), Day(90, -330, 420, 3))  # entry bar only: 450-30 best

    def test_short_trades_use_the_other_side(self):
        result, bars = self.session([(40000, 40001, 39999, 40000), (40000, 40002, 39997, 39999),
                                     (40001, 40006, 39996, 40004)], [-1, 0, 0])
        self.assertEqual((result["reason"], result["net_cents"]), ("stop", -660))
        self.assertEqual(result["fills"][0]["quantity"], -3)
        # entry bar worst (40000-40002)*150-30 = -330, best (40000-39997)*150-30 = 420; exit bar low 39996 -> 570
        self.assertEqual(prop.from_result(result, bars), Day(-660, -660, 570, 3))
        result, bars = self.session([(40000, 40001, 39999, 40000), (40000, 40002, 39997, 39999),
                                     (39999, 40003, 39989, 39990)], [-1, 0, 0])
        self.assertEqual((result["reason"], result["net_cents"]), ("target", 1440))
        # exit bar adverse side is the high: (40000-40003)*150-30 = -480
        self.assertEqual(prop.from_result(result, bars), Day(1440, -480, 1440, 3))

    def test_no_trade(self):
        self.assertEqual(prop.from_result({"net_cents": 0, "fills": [], "reason": "no_signal"}, []), FLAT)


class FromRuleTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.days = make_days(30)
        self.pool = ideas.catalogue()[:6]
        self.idea = self.pool[0]
        self.key = ideas.key(self.idea)
        for target, name, new in ((history, "load", lambda *a, **k: (self.days, [])),
                                  (sweep, "catalogue", lambda: self.pool), (study, "WARMUP", 3),
                                  (study, "trials", lambda root, directory: {})):
            p = patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)

    def expected(self, idea):
        days = self.days
        return [prop.from_result(study.trade(d, idea, c), d.bars) for d, c in zip(days[3:], study.contexts(days))]

    def test_catalogue_rule_by_prefix(self):
        out = prop.from_rule(self.key[:8], self.dir)
        self.assertEqual(len(out), 27)
        self.assertEqual(out, self.expected(self.idea))

    def test_saved_rule_by_prefix_and_bad_prefixes(self):
        saved = {"abcdef01" + "0" * 56: self.pool[1], "abcdef01" + "1" * 56: self.pool[2]}
        with patch.object(study, "trials", lambda root, directory: saved):
            self.assertEqual(prop.from_rule("abcdef010", self.dir), self.expected(self.pool[1]))
            with self.assertRaises(ValueError):  # two saved rules share this prefix
                prop.from_rule("abcdef01", self.dir)
        with self.assertRaises(ValueError):
            prop.from_rule("abcdef01", self.dir)  # unknown
        with self.assertRaises(ValueError):
            prop.from_rule(self.key[:7], self.dir)  # too short


class AppTests(unittest.TestCase):
    def test_run_validates_the_payload(self):
        for bad in ([], "x", None, {}, {**GOOD, "extra": 1}, {k: v for k, v in GOOD.items() if k != "win"},
                    {**GOOD, "path": "other"}, {**GOOD, "daily": 1}, {**GOOD, "daily": "yes"}, {**GOOD, "win": 0}):
            with self.assertRaises(ValueError, msg=bad):
                prop.run(bad)

    def test_run_builds_the_assumed_record_and_the_chosen_path(self):
        seen = []

        def fake(days, r, *a, **k):
            seen.append(r)
            return dict(mean_net_cents=-1, profit_chance=0.0)

        with patch.object(prop, "simulate", fake):
            out = prop.run(GOOD)
            self.assertEqual((out["routing"], out["assumed"], out["verdict"]), (False, True, "Loses money after fees."))
            prop.run({**GOOD, "path": "consistency", "daily": False})
        self.assertEqual(seen[0], prop.PRESETS["standard"])
        self.assertEqual(seen[2], replace(prop.PRESETS["consistency"], daily_loss=None))
        self.assertEqual(out["rules"]["name"], prop.PRESETS["standard"].name)


class RouteTests(unittest.TestCase):
    def setUp(self):
        fake = lambda days, r, *a, **k: dict(mean_net_cents=-1, profit_chance=0.0)  # noqa: E731
        p = patch.object(prop, "simulate", fake)
        p.start()
        self.addCleanup(p.stop)
        http = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        Thread(target=http.serve_forever, daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        self.port = http.server_port

    def post(self, path, body, origin=None):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        conn = HTTPConnection("127.0.0.1", self.port, timeout=15)
        self.addCleanup(conn.close)
        conn.request("POST", path, body, {"Origin": origin or f"http://127.0.0.1:{self.port}",
                                          "Content-Type": "application/json"})
        response = conn.getresponse()
        data = response.read()
        return response.status, json.loads(data) if response.status in (200, 409) else None

    def test_prop_route(self):
        status, body = self.post("/api/prop/run", GOOD)
        self.assertEqual((status, body["routing"], body["assumed"]), (200, False, True))
        self.assertEqual(body["verdict"], "Loses money after fees.")
        self.assertLessEqual(len(json.dumps(GOOD)), 128)

    def test_bad_input(self):
        self.assertEqual(self.post("/api/prop/run", b"{nope")[0], 400)
        self.assertEqual(self.post("/api/prop/run", [])[0], 400)
        self.assertEqual(self.post("/api/prop/run", {**GOOD, "pad": "a" * 100})[0], 400)  # over 128 bytes
        status, body = self.post("/api/prop/run", {**GOOD, "win": 0})
        self.assertEqual(status, 409)
        self.assertIsInstance(body["error"], str)
        self.assertEqual(self.post("/api/prop/run", GOOD, origin="http://evil.example")[0], 403)

    def test_other_routes_still_reject_any_payload(self):
        for route in ("/api/lab/status", "/api/firms", "/api/lab/insights"):
            self.assertEqual(self.post(route, GOOD)[0], 400, route)
            self.assertEqual(self.post(route, [])[0], 400, route)


if __name__ == "__main__":
    unittest.main()
