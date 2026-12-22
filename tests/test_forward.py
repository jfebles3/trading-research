"""Prospective trials with a controlled clock, scratch journal and synthetic prices."""
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from trading_research import config
from trading_research.backtest import forward, study


class ForwardTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(forward, "DB", Path(tmp.name) / "trials.db"))
        self.clock = self.enterContext(patch.object(forward, "now"))
        # 23:30 New York time on Thursday, before the Friday session.
        self.clock.return_value = datetime(2026, 7, 10, 3, 30, tzinfo=timezone.utc)
        plan = study.study_plan(config.load(), "moderate")
        self.plan = replace(plan, strategies={k: {**s, "min_trades": 2 if s["type"] == "breakout" else 1}
                                              for k, s in plan.strategies.items()})
        self.symbols = ["AAPL", "MSFT", "SPY"]
        self.trial = forward.register(self.plan, self.symbols, "Sample", "moderate", 5)
        self.spec = forward.trials()[self.trial]
        self.raw = pd.DataFrame([
            dict(date=d, symbol=s, open=100, high=110, low=80, close=100, volume=500)
            for d in self.spec["dates"] for s in self.symbols])

    def test_prospective_window_and_prefix(self):
        self.assertEqual(self.spec["dates"][-5], "2026-07-10")
        with self.assertRaisesRegex(ValueError, "Wait"):
            forward.evaluate(self.trial, lambda: self.raw)
        self.clock.return_value = datetime(2026, 7, 14, 12, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "yesterday"):
            forward.evaluate(self.trial, lambda: self.raw)
        part = forward.evaluate(self.trial, lambda: self.raw.iloc[:-9])
        self.assertEqual(part["sessions"], 2)
        self.assertTrue(all(r["Result"] == "Inconclusive" for r in part["verdicts"]))
        self.clock.return_value = datetime(2026, 7, 25, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "every exchange"):
            forward.evaluate(self.trial, lambda: self.raw[self.raw.date != "2026-07-14"])
        changed = self.raw.copy()
        changed.loc[0, "close"] = 101
        with self.assertRaisesRegex(ValueError, "changed"):
            forward.evaluate(self.trial, lambda: changed)
        self.assertEqual(forward.latest(self.trial), part)
        extra = self.raw.iloc[-3:].assign(date="2026-07-17")
        result = forward.evaluate(self.trial, lambda: pd.concat([self.raw, extra]))
        self.assertEqual(result["end"], "2026-07-16")
        self.assertTrue(all(r["Result"] == "Inconclusive" for r in result["verdicts"]))
        with self.assertRaisesRegex(ValueError, "No new"):
            forward.evaluate(self.trial, lambda: self.raw)
        self.assertEqual([row["event"] for row in forward.history()].count("Update failed"), 5)

    def test_later_split_keeps_graded_rows(self):
        self.clock.return_value = datetime(2026, 7, 14, 12, tzinfo=timezone.utc)
        forward.evaluate(self.trial, lambda: self.raw.iloc[:-9])
        # 2-for-1 MSFT split on 2026-07-14 re-adjusts every graded MSFT row.
        split = self.raw.assign(lot=1.)
        msft = split.symbol == "MSFT"
        split.loc[msft, ["open", "high", "low", "close"]] /= 2
        split.loc[msft & (split.date < "2026-07-14"), ["lot", "volume"]] = [2., 1000]
        self.clock.return_value = datetime(2026, 7, 25, tzinfo=timezone.utc)
        self.assertEqual(forward.evaluate(self.trial, lambda: split)["sessions"], 5)

    def test_daily_update_grades_new_sessions_once(self):
        from trading_research import daily_update
        self.clock.return_value = datetime(2026, 7, 14, 12, tzinfo=timezone.utc)
        self.enterContext(patch.object(daily_update, "attempted", {}))
        self.enterContext(patch.object(daily_update.data, "source", lambda *a: self.raw.iloc[:-9]))
        daily_update.grade({"end": "2026-07-13", "massive_sessions": ["2026-07-13"]})
        self.assertIsNone(forward.latest(self.trial))  # waits for Alpaca to replace Massive rows
        daily_update.grade({"end": "2026-07-13"})
        self.assertEqual(forward.latest(self.trial)["sessions"], 2)
        daily_update.grade({"end": "2026-07-13"})
        self.assertEqual([r["event"] for r in forward.history()].count("Evaluated"), 1)
        with patch.object(forward, "fingerprint", return_value="different"):
            daily_update.grade({"end": "2026-07-14"})
        self.assertEqual(forward.history()[0]["event"], "Update failed")

    def test_frozen_engine_and_failed_registration(self):
        with self.assertRaises(ValueError):
            forward.register(self.plan, self.symbols, "Sample", "moderate", sessions=0)
        self.assertEqual(forward.history()[0]["event"], "Registration failed")
        with patch.object(forward, "fingerprint", return_value="different"):
            with self.assertRaisesRegex(ValueError, "Engine changed"):
                forward.evaluate(self.trial, lambda: self.raw)
        self.assertIsNone(forward.latest(self.trial))

    def test_pre_registration_signal_cannot_fill(self):
        self.clock.return_value = datetime(2026, 7, 25, tzinfo=timezone.utc)
        def signals(close, spec):
            entries = close.drop(columns="SPY").astype(bool) & False
            exits = entries.copy()
            entries.iloc[-6, 0] = True
            entries.iloc[-5, 1] = True
            exits.iloc[-4, :] = True
            return entries, exits
        with patch("trading_research.backtest.research.signals", signals):
            result = forward.evaluate(self.trial, lambda: self.raw)
        self.assertNotIn("AAPL", result["orders"])
        self.assertIn("MSFT", result["orders"])
        self.assertEqual([r["Result"] for r in result["verdicts"]], ["Failed", "Failed", "Inconclusive"])

    def test_nonoverlapping_and_controls(self):
        orders = pd.DataFrame([
            ("01", "A", "buy"), ("02", "B", "buy"), ("03", "A", "sell"),
            ("04", "B", "sell"), ("05", "A", "buy"), ("06", "A", "sell")
        ], columns=["session", "symbol", "side"]).assign(status="filled", rule="Breakout")
        self.assertEqual(forward.independent(orders), 2)
        rows = pd.DataFrame({"rule": [*self.plan.strategies, "SPY", "Equal basket", "Cash"],
                             "return_pct": [4, 2, 5, 1, 3, 0], "paused": False})
        def verdict(n):
            return forward.grade(self.spec, rows, orders, n)[-1]["Result"]
        self.assertEqual(verdict(4), "Inconclusive")
        self.assertEqual(verdict(5), "Passed")
        rows.loc[2, "paused"] = True
        self.assertEqual(verdict(5), "Failed")
        rows.loc[2, "paused"] = False
        rows.loc[0, "return_pct"] = 5
        self.assertEqual(verdict(5), "Failed")

    def test_configured_grading(self):
        crossover = self.plan.strategies["Crossover"]
        for strategies, error in [({"A": {**crossover, "control": "Missing"}}, "control"),
                                  ({"A": {k: v for k, v in crossover.items() if k != "min_trades"}}, "min_trades")]:
            with self.assertRaisesRegex(ValueError, error):
                forward.register(replace(self.plan, strategies=strategies), self.symbols, "Sample", "moderate", 5)
        with self.assertRaisesRegex(ValueError, "Benchmarks"):
            forward.register(self.plan, self.symbols, "Sample", "moderate", 5, ["Gold"])
        solo = replace(self.plan, strategies={"Solo": {**crossover, "control": None}})
        with self.assertRaisesRegex(ValueError, "benchmark"):
            forward.register(solo, self.symbols, "Sample", "moderate", 5, [])
        key = forward.register(solo, self.symbols, "Sample", "moderate", 5, ["Cash"])
        spec = forward.trials()[key]
        rows = pd.DataFrame({"rule": ["Solo", "SPY", "Equal basket", "Cash"], "return_pct": [1, 9, 9, 0], "paused": False})
        orders = pd.DataFrame([("01", "A", "buy"), ("02", "A", "sell")], columns=["session", "symbol", "side"]
                              ).assign(status="filled", rule="Solo")
        # Only Cash is required, so trailing SPY does not fail it.
        self.assertEqual(forward.grade(spec, rows, orders, 5)[0]["Result"], "Passed")

    def test_dashboard_trial_and_settings(self):
        app = AppTest.from_file(str(config.ROOT / "trading_research/dashboard/legacy_streamlit.py"), default_timeout=20).run()
        for page in app.sidebar.radio[0].options:
            app.sidebar.radio[0].set_value(page).run()
            self.assertFalse(app.exception or app.error, page)
        app.sidebar.radio[0].set_value("Settings").run()
        app.number_input[0].set_value(7800.)
        app.button[0].click().run()
        app.sidebar.radio[0].set_value("Forward testing").run()
        app.button[0].click().run()
        self.assertFalse(app.exception or app.error)
        self.assertEqual(len(forward.trials()), 2)
        self.assertEqual(forward.trials()[app.selectbox[-1].value]["plan"]["starting_cash"], 7800)
        self.clock.return_value = datetime(2026, 7, 25, tzinfo=timezone.utc)
        with patch("trading_research.dashboard.workspace.prices", return_value=lambda: self.raw):
            app.selectbox[-1].set_value(self.trial).run()
            app.button[1].click().run()
            self.assertFalse(app.exception or app.error)
            self.assertEqual(forward.latest(self.trial)["sessions"], 5)
            self.assertTrue(app.metric)
