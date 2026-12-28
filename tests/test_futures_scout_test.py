from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from trading_research.futures import scout_test
from trading_research.futures.replay import Bar


def card():
    return {
        "root": "MNQ", "source_url": "https://example.test/scout", "source_title": "Synthetic card",
        "mechanism": "A completed five minute close above a fixed level implies continuation.",
        "entry": {"side": "long", "conditions": [{"field": "close", "operator": "gt", "value": 100,
                    "unit": "ticks", "timeframe": "5m"}]},
        "stop": {"type": "fixed", "value": 8, "unit": "ticks"},
        "exit": {"type": "fixed_target", "value": 8, "unit": "ticks"},
        "data_requirements": "MNQ minute OHLC", "data_available": True,
        "cost_hurdle": "Positive after costs", "falsification": "Reject nonpositive holdout net",
        "closest_existing_idea": "Synthetic range breakout",
    }


def days(count=568):
    out = []
    start = datetime(2020, 1, 1, tzinfo=timezone.utc)
    for n in range(count):
        base = 110 if n % 3 else 90
        bars = tuple(Bar(start + timedelta(days=n, minutes=i), "MNQH20", base, base + 4, base - 1, base + 2)
                     for i in range(10))
        out.append(SimpleNamespace(date=date(2020, 1, 1) + timedelta(days=n), bars=bars))
    return out


class ScoutTestEngineTests(TestCase):
    def test_rejects_fields_without_archive_data(self):
        value = card()
        value["entry"]["conditions"][0]["field"] = "volume"
        with self.assertRaisesRegex(ValueError, "absent"):
            scout_test.validate(value)

    def test_rejects_session_close_condition_that_cannot_enter_causally(self):
        value = card()
        value["entry"]["conditions"][0]["timeframe"] = "session"
        with self.assertRaisesRegex(ValueError, "timeframe"):
            scout_test.validate(value)

    def test_range_accepts_tick_and_point_units(self):
        value = card()
        value["entry"]["conditions"][0].update(field="range", value=2, unit="points")
        self.assertEqual(scout_test.validate(value)["entry"]["conditions"][0]["unit"], "points")

    def test_evaluate_returns_screen_and_prop_evidence(self):
        with patch("trading_research.futures.scout_test.history.load", return_value=(days(), [])):
            result = scout_test.evaluate(card(), attempts=5, directory="unused")
        self.assertEqual(set(("trades", "net_cents", "payout_cents", "promising", "reason", "evidence")) - set(result), set())
        self.assertFalse(result["evidence"]["routing"])
        self.assertTrue(result["evidence"]["splits"])
        self.assertIn("net_cents", result["evidence"]["prop"])

    def test_attempts_is_validated(self):
        with patch("trading_research.futures.scout_test.history.load", return_value=(days(), [])):
            with self.assertRaisesRegex(ValueError, "attempts"):
                scout_test.evaluate(card(), attempts=0, directory="unused")


def bars(*rows):
    """One-minute bars from (open, high, low, close) ticks."""
    start = datetime(2020, 1, 2, 14, 30, tzinfo=timezone.utc)
    return SimpleNamespace(date=date(2020, 1, 2), bars=tuple(Bar(start + timedelta(minutes=i), "MNQH20", *row) for i, row in enumerate(rows)))


def level_card(field, operator, side="long", stop="candle", leave=("risk_multiple", 2, "r")):
    out = card()
    out["entry"] = dict(side=side, conditions=[dict(field=field, operator=operator, value=0, unit="ticks", timeframe="1m")])
    out["stop"] = dict(type=stop, value=0 if stop != "fixed" else 8, unit="ticks")
    out["exit"] = dict(zip(("type", "value", "unit"), leave))
    return scout_test.validate(out)


class LevelEntries(TestCase):
    PRIOR = dict(high=100, low=50, night_high=100, night_low=50)

    def trade(self, day, card, prior=PRIOR):
        found = scout_test._trade(day, prior, card)
        return found and (found[0], found[1], found[2]["entry"]["side"])

    def test_a_sweep_closes_back_and_puts_the_stop_past_all_of_it(self):
        day = bars((60, 62, 58, 60), (60, 60, 40, 45), (45, 48, 44, 47), (47, 56, 46, 55), (55, 90, 54, 88))
        for field in ("reject_previous_low", "reject_overnight_low"):
            self.assertEqual(self.trade(day, level_card(field, "gt")), (4, 15, "long"))  # low 40, fill 55
        costs = scout_test.study.COSTS["MNQ"]
        fill = costs["fee_cents"] + (costs["slippage_ticks"] + (costs["spread_ticks"] + 1) // 2) * 50
        found = scout_test._trade(day, self.PRIOR, level_card("reject_previous_low", "gt"))
        self.assertEqual(scout_test._one_day(day, found), 30 * 50 - 2 * fill)  # twice the 15 tick risk
        self.assertIsNone(self.trade(day, level_card("reject_previous_low", "gt"), {}))  # level unknown

    def test_a_retest_needs_a_break_first(self):
        broke = bars((95, 98, 94, 97), (97, 108, 96, 106), (106, 107, 99, 104), (104, 105, 103, 104))
        self.assertEqual(self.trade(broke, level_card("retest_previous_high", "gt")), (3, 5, "long"))
        always_above = bars((110, 112, 108, 111), (111, 112, 105, 106), (106, 107, 99, 104), (104, 105, 103, 104))
        self.assertIsNone(self.trade(always_above, level_card("retest_previous_high", "gt")))

    def test_both_sides_take_the_first_signal_only(self):
        both = level_card("close_vs_opening5_high", "gt", "both", "range")
        quiet = [(100, 105, 95, 100)] * 5
        self.assertEqual(self.trade(bars(*quiet, (100, 101, 90, 92), (92, 93, 80, 82)), both), (6, 13, "short"))
        self.assertEqual(self.trade(bars(*quiet, (100, 110, 99, 108), (108, 109, 80, 82), (82, 83, 81, 82)), both), (6, 13, "long"))
        self.assertIsNone(self.trade(bars(*quiet, (100, 105, 95, 100), (100, 101, 99, 100)), both))
        pokes = level_card("reject_opening5_low", "gt", "both")
        self.assertIsNone(self.trade(bars(*quiet, (100, 110, 90, 100), (100, 101, 99, 100)), pokes))

    def test_a_gap_fills_at_its_edge_and_never_wins_on_that_bar(self):
        # Candle 1 is 100 to 104 and candle 3 is 108 to 115, so the gap runs from 104 to 108
        formed = [(100, 104, 100, 103), (103, 112, 103, 111), (111, 115, 108, 114)]
        touch = bars(*formed, (114, 120, 108, 110), (110, 130, 106, 112), (112, 113, 111, 112), (112, 140, 111, 139))
        for stop, risk in (("range", 4), ("candle", 8), ("fixed", 8)):
            card = level_card("touch_gap_high", "gt", stop=stop)
            found = scout_test._trade(touch, {}, card)
            self.assertEqual((found[0], found[1], found[3]), (4, risk, 108))  # trading at 108 exactly is not a fill
            costs = scout_test._one_day(touch, found) - 2 * risk * 50
            self.assertLess(costs, 0)
        stopped = bars(*formed, (114, 130, 99, 129), (129, 140, 128, 139))
        self.assertLess(scout_test._one_day(stopped, scout_test._trade(stopped, {}, level_card("touch_gap_high", "gt"))), -8 * 50)
        early = bars(*formed, (114, 130, 106, 107), (107, 108, 103, 104))  # its high came first, so the target is not counted
        self.assertLess(scout_test._one_day(early, scout_test._trade(early, {}, level_card("touch_gap_high", "gt", stop="range"))), 0)
        self.assertIsNone(scout_test._trade(bars(*formed), {}, level_card("touch_gap_high", "gt")))
        flipped = bars(*((-o, -low, -high, -c) for o, high, low, c in ((b.open_ticks, b.high_ticks, b.low_ticks, b.close_ticks) for b in touch.bars)))
        both = level_card("touch_gap_high", "gt", side="both")
        for day, side in ((touch, "long"), (flipped, "short")):
            self.assertEqual(self.trade(day, both), (4, 8, side))
        self.assertEqual(scout_test._one_day(touch, scout_test._trade(touch, {}, both)), scout_test._one_day(flipped, scout_test._trade(flipped, {}, both)))

    def test_averages_match_a_hand_calculation_and_restart_at_a_roll(self):
        rows = [(c, c + 2, c - 2, c) for c in (10, 20, 30, 20, 60)]
        card = level_card("cross_ema2_sma3", "crosses_above")
        card["stop"] = dict(type="atr", value=1.5, unit="atr2")
        first, second = bars(*rows[:3]), bars(*rows[3:], (60, 62, 58, 60))
        after = scout_test._lines([first, second], card)[1]
        # EMA2 starts at 15, then 25, 21.67, 47.22. SMA3 is 20, 23.33, 36.67. True ranges are 4, 12, 12, 12, 42, so the ATR runs 8, 10, 11, 26.5.
        self.assertAlmostEqual(after["1m", 1]["ema2"], 47.2222, 3)
        self.assertAlmostEqual(after["1m", 1]["sma3"], 36.6667, 3)
        self.assertAlmostEqual(after["1m", 1]["atr2"], 26.5)
        self.assertEqual(self.trade(second, card, dict(lines=after)), (2, 40, "long"))
        self.assertEqual(self.trade(second, dict(card, entry=dict(card["entry"], side="both")), dict(lines=after)), (1, 16, "short"))
        rolled = SimpleNamespace(date=second.date, bars=tuple(Bar(b.at, "MNQM20", b.open_ticks, b.high_ticks, b.low_ticks, b.close_ticks) for b in second.bars))
        self.assertIsNone(self.trade(rolled, card, dict(lines=scout_test._lines([first, rolled], card)[1])))

    def test_later_bars_never_change_an_average(self):
        card = level_card("cross_close_ema2", "crosses_above")
        rows = [(10, 12, 8, 10), (10, 12, 8, 9), (9, 30, 8, 28), (28, 30, 20, 21)]
        short, full = (scout_test._lines([bars(*rows[:n])], card)[0] for n in (3, 4))
        self.assertEqual(short, {k: v for k, v in full.items() if k in short})

    def test_impossible_rules_are_refused(self):
        for field, operator in (("cross_ema9_ema9", "crosses_above"), ("cross_ema0_ema9", "crosses_above"), ("cross_close_ema9", "gt")):
            with self.assertRaises(ValueError):
                level_card(field, operator)
        value = level_card("touch_gap_high", "gt")
        value["stop"] = dict(type="atr", value=2, unit="atr14")
        with self.assertRaisesRegex(ValueError, "ATR"):
            scout_test.validate(value)
        with self.assertRaises(ValueError):
            level_card("touch_gap_high", "gt", side="short")
        value = level_card("touch_gap_high", "gt")
        value["entry"]["conditions"].append(card()["entry"]["conditions"][0])
        with self.assertRaisesRegex(ValueError, "only condition"):
            scout_test.validate(value)
        with self.assertRaises(ValueError):
            level_card("reject_previous_low", "lt")
        with self.assertRaises(ValueError):
            level_card("close_vs_opening45_high", "gt")
        value = card()
        value["entry"]["side"] = "both"
        with self.assertRaisesRegex(ValueError, "mirror"):
            scout_test.validate(value)
        value = card()
        value["stop"] = dict(type="range", value=0, unit="ticks")
        with self.assertRaisesRegex(ValueError, "level"):
            scout_test.validate(value)

    def test_the_whole_screen_runs_with_averages(self):
        value = level_card("cross_close_ema3", "crosses_above")
        value["stop"] = dict(type="atr", value=2, unit="atr5")
        with patch("trading_research.futures.scout_test.history.load", return_value=(days(), [])):
            self.assertGreater(scout_test.evaluate(value, attempts=5, directory="unused")["trades"], 0)

    def test_the_whole_screen_runs_with_overnight_levels_and_ignores_a_contract_roll(self):
        sample = days()
        contexts = [SimpleNamespace(night_high=d.bars[0].open_ticks + 1, night_low=0) for d in sample]
        with patch("trading_research.futures.scout_test.history.load", return_value=(sample, [])), \
                patch("trading_research.futures.scout_test.setups.market", return_value=(sample, contexts)):
            result = scout_test.evaluate(level_card("close_vs_overnight_high", "gt"), attempts=5, directory="unused")
        self.assertEqual(result["trades"], 568 - scout_test.study.TRAIN - scout_test.study.PURGE)
        rolled = [SimpleNamespace(date=d.date, bars=tuple(Bar(b.at, f"C{n}", 200 + n, 204 + n, 199 + n, 202 + n) for b in d.bars)) for n, d in enumerate(sample)]
        with patch("trading_research.futures.scout_test.history.load", return_value=(rolled, [])):
            self.assertEqual(scout_test.evaluate(level_card("close_vs_previous_low", "gt"), attempts=5, directory="unused")["trades"], 0)
