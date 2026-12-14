"""Offline regression tests for the research audit."""
from datetime import datetime, timezone
from unittest import TestCase, mock

import pandas as pd

from trading_research import config
from trading_research.backtest import frozen, research, skeptic, study
from trading_research.strategies import daily


class HardeningTests(TestCase):
    def setUp(self):
        self.dates = pd.bdate_range("2024-02-01", periods=12)
        self.data = research.validate(pd.DataFrame([
            dict(date=d, symbol=s, open=100, close=100, high=101, low=99, volume=100)
            for d in self.dates for s in ("A", "B", "SPY")]))
        self.plan = research.Plan(strategies={s: dict(type="breakout", entry=i, exit=1)
                                              for i, s in enumerate("AB", 2)},
                                  cap=1, combined=.1, bps=0, gap_reserve=0)

    def test_offsetting_gaps_do_not_pause_portfolio(self):
        def signals(close, spec):
            masks = close[["A", "B"]] < 0
            masks.iloc[4, spec["entry"] - 2] = True
            return masks, masks & False

        for symbol, price in (("A", 76), ("B", 124)):
            rows = (self.data.symbol == symbol) & (self.data.date >= self.dates[6])
            self.data.loc[rows, ["open", "close", "high", "low"]] = price
        with mock.patch.object(research, "signals", signals):
            stats, curve, _ = research.portfolio(self.data, ["A", "B"], self.dates[5], self.plan)
        self.assertTrue((curve == 5000).all())
        self.assertFalse(stats["paused"])

    def test_no_price_after_end_reaches_any_signal(self):
        seen = []

        def probe(close, spec):
            seen.append(close.index.max())
            prices = close[["A", "B"]]
            return prices.shift(-2) > prices, prices < 0

        self.data.loc[self.data.date > self.dates[8], "close"] = 101
        with mock.patch.object(research, "signals", probe):
            for fn, name in [(research.replay, "A"), (research.portfolio, ["A", "B"])]:
                _, _, orders = fn(self.data, name, self.dates[5], self.plan, self.dates[8])
                self.assertTrue(orders.empty)
        self.assertEqual(seen, [self.dates[8]] * 3)

    def test_custom_rule_cannot_rewrite_past_signals(self):
        plan = self.plan
        plan.strategies["A"]["type"] = "custom"
        with mock.patch.object(daily, "warmup", return_value=2), mock.patch.object(
                research, "signals", lambda close, spec: (close.shift(-1) > 0, close < 0)):
            with self.assertRaisesRegex(ValueError, "future prices"):
                research.replay(self.data, "A", self.dates[5], plan)

    def test_supported_signals_match_every_prefix(self):
        close = research.panels(self.data)["close"]
        close["A"] = [98, 95, 100, 98, 99, 90, 92, 94, 102, 105, 80, 100]
        for spec in (dict(type="crossover", fast=2, slow=4), dict(type="breakout", entry=3, exit=2),
                     dict(type="relative_strength", fast=2, slow=4, period=2),
                     dict(type="formula", days=3, formula=dict(buy="change(close, days) > change(spy, days)",
                                                              sell="close < lag(mean(close, days), 1)"))):
            masks = daily.signals(close, spec)
            for end in range(2, len(close)):
                prefix = daily.signals(close.iloc[:end], spec)
                for x, y in zip(masks, prefix):
                    pd.testing.assert_frame_equal(x.iloc[:end], y)

    def test_snapshot_accepts_appends_but_rejects_revisions_and_risk_changes(self):
        cfg, group = config.load(), "Watchlist"
        cfg["study"]["lockbox_start"] = "2024-02-02"
        spec = self.plan.strategies["A"]
        old = self.data.iloc[:-3]
        entry = dict(group=group, spec=spec, snapshot=skeptic.snapshot(cfg, spec, group, {group: old}))
        with mock.patch.object(skeptic, "prices", return_value=self.data):
            pd.testing.assert_frame_equal(skeptic.verify(cfg, entry, group), old)
            cfg["study"]["bps"] += 1
            with self.assertRaisesRegex(ValueError, "changed"):
                skeptic.verify(cfg, entry, group)
            cfg["study"]["bps"] -= 1
            self.data.loc[0, "close"] += .1
            with self.assertRaisesRegex(ValueError, "changed"):
                skeptic.verify(cfg, entry, group)

    def test_grid_large_space_is_bounded_and_unique(self):
        spec = dict(type="custom", **{f"n{i}": 100 for i in range(30)})
        grid = skeptic.grid(spec)
        self.assertEqual(grid[0], spec)
        self.assertEqual(len(set(map(study.setting, grid))), skeptic.LIMIT)
        self.assertEqual(skeptic.grid(spec), grid)

    def test_frozen_trial_replays_and_checks_previous_digest(self):
        plan = study.study_plan(config.load(), "moderate")
        from dataclasses import asdict
        settings = asdict(plan)
        settings.pop("combined")
        settings["strategies"] = research.STRATEGIES
        dates = pd.bdate_range("2024-01-01", periods=205).strftime("%Y-%m-%d").tolist()
        spec = dict(engine=frozen.ENGINE, plan=settings, symbols=["A", "SPY"], dates=dates, sessions=4,
                    minimum={k: 1 for k in research.STRATEGIES}, control={k: None for k in research.STRATEGIES},
                    benchmarks=["SPY"])
        raw = pd.DataFrame([dict(date=d, symbol=s, open=100, close=100, high=101, low=99, volume=100)
                            for d in dates for s in spec["symbols"]])
        stamp = datetime(2025, 1, 1, tzinfo=timezone.utc)
        first = frozen.evaluate(spec, None, lambda: raw.iloc[:-4], stamp)
        self.assertEqual(first["sessions"], 2)
        self.assertEqual(frozen.evaluate(spec, first, lambda: raw, stamp)["sessions"], 4)
        raw.loc[0, "close"] = 99
        with self.assertRaisesRegex(ValueError, "Previously evaluated"):
            frozen.evaluate(spec, first, lambda: raw, stamp)
