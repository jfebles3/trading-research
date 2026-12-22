"""Offline checks for the research workspace."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from trading_research import config
from trading_research.backtest import study
from trading_research.dashboard import terminal


class StudyTests(unittest.TestCase):
    def test_chart_preserves_series_colors_and_compares_matching_dates(self):
        for names in (["Crossover", "SPY", "Equal basket"], ["Breakout", "Equal basket", "SPY"],
                      ["SPY"], list(terminal.SERIES)):
            lines, cursor = terminal.balance_spec(names)["layer"]
            scale = lines["encoding"]["color"]["scale"]
            self.assertEqual(dict(zip(scale["domain"], scale["range"])),
                             {name: terminal.SERIES[name] for name in names})
            self.assertEqual(cursor["params"][0]["select"]["fields"], ["Session"])
            self.assertEqual([item["field"] for item in cursor["encoding"]["tooltip"]],
                             ["Date", *names, "Drawdown"])

    def test_terminal_drawdown_respects_starting_cash_and_prior_peaks(self):
        equity = pd.Series([90., 120., 96., 108.])
        declines = terminal.drawdown(equity, 100., 4).round(2)
        self.assertEqual(declines.tolist(), [-10., 0., -20., -10.])
        self.assertEqual(terminal.drawdown(equity, 100., 2).round(2).tolist(), [-20., -10.])

    def setUp(self):
        self.cfg = config.load()
        self.plan = study.study_plan(self.cfg, "moderate")
        self.symbols = ["AAPL", "MSFT", "SPY"]
        self.dates = pd.bdate_range("2020-01-01", periods=210)
        self.raw = pd.DataFrame([
            dict(date=date, symbol=s, open=100., high=110., low=80., close=100., volume=500)
            for date in self.dates for s in self.symbols])

    def test_settings_applied(self):
        self.cfg["study"].update(starting_cash=7200, bps=2.5)
        self.cfg["strategies"]["Relative strength"]["period"] = 12
        self.cfg["drawdown"]["moderate"].update(pause=.17)
        p = study.study_plan(self.cfg, "moderate")
        self.assertEqual((p.starting_cash, p.strategies["Relative strength"]["period"], p.bps, p.pause),
                         (7200, 12, 2.5, .17))

    def test_invalid_limits(self):
        for args in [dict(warn=.2, pause=.1), dict(pause=None), dict(gap_reserve=-1),
                     dict(starting_cash=float("inf")), dict(strategies={}),
                     dict(strategies={"A": dict(type="crossover", fast=0, slow=5)}),
                     dict(strategies={"A": dict(type="crossover", fast=9, slow=5)}),
                     dict(strategies={"A": dict(type="crossover", fast=2, slow=5, extra=1)}),
                     dict(strategies={"A": dict(type="indicators")}), dict(strategies={"A": dict(type="../x")}),
                     dict(strategies={"SPY": dict(type="breakout", entry=5, exit=2)})]:
            with self.assertRaises(ValueError):
                replace(self.plan, **args)

    def test_missing_symbol(self):
        with self.assertRaisesRegex(ValueError, "Missing symbols"):
            study.compare(self.raw, self.plan, self.symbols + ["QQQ"])

    def test_matched_runs_and_snapshot(self):
        result = study.compare(self.raw, self.plan, self.symbols)
        settings, summary, equity, _ = result
        self.assertEqual(list(equity), [*self.plan.strategies, "SPY", "Equal basket", "Cash"])
        self.assertEqual(len(summary), len(equity.columns))
        self.assertTrue((equity.Cash == self.plan.starting_cash).all())
        with TemporaryDirectory() as tmp:
            first = study.save_run(result, Path(tmp))
            second = study.save_run(result, Path(tmp))
            self.assertNotEqual(first, second)
            saved = json.loads((first / "settings.json").read_text())
            self.assertEqual(saved["plan"], settings["plan"])
            self.assertEqual(saved["data_sha256"], settings["data_sha256"])
            self.assertTrue((first / "orders.csv").exists())

    def test_holdout_hides_later_years_until_final_check(self):
        cut = str(self.dates[205].date())
        snap, _, equity, _ = study.compare(self.raw, self.plan, self.symbols, holdout=cut)
        self.assertEqual((snap["end"], snap["final_check"]), (str(self.dates[204].date()), False))
        self.assertEqual(equity.index[-1], self.dates[204])
        snap, _, equity, _ = study.compare(self.raw, self.plan, self.symbols, holdout=cut, final=True)
        self.assertEqual((snap["start"], snap["end"], snap["final_check"]), (cut, str(self.dates[-1].date()), True))
        with self.assertRaisesRegex(ValueError, "held-out"):
            study.compare(self.raw, self.plan, self.symbols, holdout="2030-01-01")

    def test_pause_blocks_new_entries_and_preserves_exits(self):
        plan = replace(self.plan, warn=.002, pause=.005)
        raw = self.raw
        raw.loc[(raw.symbol == "AAPL") & (raw.date == self.dates[201]), "close"] = 90.

        def masks(close, spec):
            entries = close.drop(columns="SPY").astype(bool) & False
            exits = entries.copy()
            entries.loc[self.dates[200], "AAPL"] = True
            entries.loc[self.dates[202], "MSFT"] = True
            exits.loc[self.dates[202], "AAPL"] = True
            return entries, exits

        with patch("trading_research.backtest.research.signals", masks):
            _, summary, _, orders = study.compare(raw, plan, self.symbols)
        self.assertTrue(summary.iloc[0].paused)
        self.assertEqual(orders.status.tolist()[:3], ["filled", "filled", "drawdown pause"])
        self.assertEqual(orders.side.tolist()[:3], ["buy", "sell", "buy"])

    def test_custom_strategies_and_fingerprint(self):
        fast = dict(type="crossover", fast=5, slow=20)
        plan = replace(self.plan, strategies={"Fast cross": fast, "Quick breakout": dict(type="breakout", entry=5, exit=3)})
        settings, summary, equity, _ = study.compare(self.raw, plan, self.symbols)
        self.assertEqual(settings["rules"], ["Fast cross", "Quick breakout"])
        self.assertEqual(list(summary.rule[:2]), ["Fast cross", "Quick breakout"])
        # Only the strategy files in use count, so a new strategy type never alters existing trials.
        self.assertEqual(study.engine_hash({"A": fast}), study.engine_hash({"B": dict(fast, slow=30)}))
        self.assertNotEqual(study.engine_hash({"A": fast}), study.engine_hash(plan.strategies))

    def test_dashboard_without_private_data(self):
        with TemporaryDirectory() as tmp, patch("trading_research.data.DATA", Path(tmp)):
            app = AppTest.from_file(str(config.ROOT / "trading_research/dashboard/legacy_streamlit.py"), default_timeout=20).run()
            self.assertFalse(app.exception or app.error)
            app.sidebar.radio[0].set_value("Backtesting").run()
            self.assertTrue(app.button[0].disabled)
            app.sidebar.radio[0].set_value("Archived study").run()
            self.assertFalse(app.exception or app.error)
            self.assertFalse(app.dataframe)
            self.assertIn("No Alpaca archive", app.info[0].value)
