"""Skeptic checks on synthetic random-walk prices, with scratch log files."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from trading_research import config
from trading_research.backtest import research, skeptic


def walk(symbols, seed=1):
    dates = pd.bdate_range("2019-01-01", "2024-06-28")
    rng = np.random.default_rng(seed)
    rows = []
    for s in symbols:
        close = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, len(dates))))
        rows += [dict(date=d, symbol=s, open=c, high=c * 1.01, low=c * 0.99, close=c, volume=1000)
                 for d, c in zip(dates, close)]
    return research.validate(pd.DataFrame(rows))


class SkepticTests(unittest.TestCase):
    def test_grid_keeps_the_chosen_settings_first(self):
        spec = dict(type="breakout", entry=55, exit=20, min_trades=10)
        combos = skeptic.grid(spec)
        self.assertEqual(combos[0], spec)
        self.assertEqual(len(combos), 25)
        self.assertEqual({c["entry"] for c in combos}, {44, 50, 55, 61, 66})
        self.assertTrue(all(c["min_trades"] == 10 for c in combos))

    def test_check_logs_every_attempt(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.object(skeptic, "LOG", Path(tmp.name) / "research.jsonl"))
        self.enterContext(mock.patch.object(skeptic, "NOTES", Path(tmp.name) / "research.md"))
        panels = {"A": walk(["AAPL", "MSFT", "NVDA", "AMZN", "SPY"]), "B": walk(["XLE", "XLF", "SPY"], 2)}
        self.enterContext(mock.patch.object(skeptic, "prices", lambda symbols: panels["A" if "AAPL" in symbols else "B"]))
        cfg = config.load()
        cfg["groups"] = {"A": ["AAPL", "MSFT", "NVDA", "AMZN", "SPY"], "B": ["XLE", "XLF", "SPY"]}
        cfg["study"].update(default_group="A", hindsight_groups=[])
        entry = skeptic.check(cfg, "Fast breakout", dict(type="breakout", entry=20, exit=10), note="Test idea.")
        self.assertIn(entry["verdict"], ("Robust", "Fragile", "Failed"))
        self.assertEqual([r["check"] for r in entry["checks"]],
                         ["Training length", "Training years", "Settings sweep", "Separate trades", "Held-out years", "Other group", "20bp costs",
                          "Without best stock", "One more day of delay", "Conservative drawdown"])
        self.assertEqual(len(entry["settings"]), 25)
        self.assertTrue(0 <= entry["p_value"] <= 1)
        self.assertIn("snapshot", entry)
        self.assertEqual(skeptic.history()[0]["name"], "Fast breakout")
        notes = skeptic.NOTES.read_text(encoding="utf8")
        self.assertIn("Fast breakout (breakout entry=20 exit=10)", notes)
        self.assertIn("Test idea.", notes)

    def test_short_training_fails_and_locked_years_are_separate(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.object(skeptic, "LOG", Path(tmp.name) / "research.jsonl"))
        self.enterContext(mock.patch.object(skeptic, "NOTES", Path(tmp.name) / "research.md"))
        panels = {"A": walk(["AAPL", "MSFT", "NVDA", "AMZN", "SPY"]), "B": walk(["XLE", "XLF", "SPY"], 2),
                  "C": walk(["TLT", "GLD", "SPY"], 3)}
        self.enterContext(mock.patch.object(skeptic, "prices", lambda symbols: panels[
            "A" if "AAPL" in symbols else "B" if "XLE" in symbols else "C"]))
        cfg = config.load()
        cfg["groups"] = {"A": ["AAPL", "MSFT", "NVDA", "AMZN", "SPY"], "B": ["XLE", "XLF", "SPY"],
                         "C": ["TLT", "GLD", "SPY"]}
        cfg["study"].update(default_group="A", hindsight_groups=[], holdout_start="2023-01-01",
                            lockbox_start="2024-01-01", other_group={"A": "C"})
        # A 2-year breakout warmup leaves under 3 training years before 2023.
        entry = skeptic.check(cfg, "Slow", dict(type="breakout", entry=500, exit=10))
        rows = {r["check"]: r for r in entry["checks"]}
        self.assertFalse(rows["Training length"]["passed"])
        self.assertEqual(entry["verdict"], "Failed")
        self.assertIn("2023-01-02 to 2023-12-29", rows["Held-out years"]["detail"])
        self.assertIn("C", rows["Other group"]["detail"])
        row = skeptic.locked(cfg, "Slow", dict(type="breakout", entry=20, exit=10), "A")
        self.assertEqual(row["check"], "Locked years")
        with mock.patch.object(skeptic.forward, "independent", return_value=0):
            with mock.patch.object(skeptic, "sharpe", return_value=(2., 1., {}, None)):
                self.assertFalse(skeptic.locked(cfg, "Slow", dict(type="breakout", entry=20, exit=10), "A")["passed"])
        self.assertIn("2024-01-01 to 2024-06-28", row["detail"])
