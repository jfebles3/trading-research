"""AI research runs with a fake model, a fake skeptic and scratch folders. Nothing calls claude or Alpaca."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

import pandas as pd

from trading_research import config
from trading_research.ai import research
from trading_research.discovery import memory
from trading_research.backtest import skeptic

FORMULA = dict(buy="close > mean(close, days)", sell="close < mean(close, days)")


def reply(**idea):
    return "Found it: " + json.dumps(dict(dict(name="Dip buyer", type="breakout", periods=dict(entry=30, exit=10),
                                               idea="Buy strength.", source="A paper", code=""), **idea))


class ResearchTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.enterContext(mock.patch.object(config, "ADDED", root / "added.json"))
        self.enterContext(mock.patch.object(skeptic, "LOG", root / "research.jsonl"))
        self.enterContext(mock.patch.object(skeptic, "NOTES", root / "research.md"))
        self.verdicts, self.tested, self.locked = [], [], True

        self.enterContext(mock.patch.object(skeptic, "verify", return_value=None))
        self.enterContext(mock.patch.object(skeptic, "locked", lambda *a: dict(
            check="Locked years", passed=self.locked, detail="Sharpe 1.00 vs SPY 0.50")))

        def trial(name, spec, note):
            self.tested.append((name, spec))
            return dict(name=name, spec=spec, note=note, verdict=self.verdicts.pop(0), checks=[], settings=[], group="Sector ETFs")
        self.enterContext(mock.patch.object(research, "trial", trial))
        self.cfg = config.load()

    def test_robust_idea_waits_for_approval(self):
        sent = []
        self.verdicts = ["Robust"]
        research.run(self.cfg, lambda text, *a: sent.append(a) or reply())
        self.assertEqual(sent[0][1:], ("WebSearch,WebFetch", "opus"))
        self.assertNotIn("Dip buyer", config.load()["strategies"])  # not before approval
        self.assertEqual(list(research.state(self.cfg)["candidates"]), ["Dip buyer"])
        self.assertTrue(research.approve("Dip buyer")["passed"])
        self.assertEqual(skeptic.history()[-1]["verdict"], "Confirmed")
        cfg = config.load()
        self.assertEqual((cfg["strategies"]["Dip buyer"], cfg["added"]),
                         (dict(type="breakout", entry=30, exit=10, min_trades=10), ["Dip buyer"]))
        self.assertEqual(research.candidates(), {})
        research.remove("Dip buyer")
        self.assertNotIn("Dip buyer", config.load()["strategies"])

    def test_offline_memory_excludes_locked_copies_and_counts_missing_checks(self):
        group = research.group(self.cfg)
        failed = dict(check="Held-out years", passed=False)
        row = dict(name="Old", group=group, verdict="Failed", checks=[failed], settings=[],
                   spec=dict(type="breakout", entry=30, exit=10))
        rows = [row, dict(row, group="Sector ETFs", checks=[]),
                dict(row, name="Secret result", checks=[failed, dict(check="Locked years", passed=False)])]
        with mock.patch.object(skeptic, "history", return_value=rows), mock.patch.object(memory, "_market", return_value=[]):
            state = research.state(self.cfg)["memory"]
            prompt = research.prompt(self.cfg)
        self.assertEqual(state["current"]["attempts"], 1)
        self.assertEqual(state["all"]["attempts"], 2)
        self.assertEqual(state["all"]["checks"], [dict(check="Held-out years", failed=1, tested=1)])
        self.assertEqual(state["all"]["families"][0]["held_tests"], 1)
        self.assertIn(state["current"]["questions"][0]["question"], prompt)
        self.assertNotIn("Secret result", prompt)
        self.assertNotIn("Locked years", prompt)

    def test_repeated_formula_outside_recent_log_needs_new_signal_or_hypothesis(self):
        group = research.group(self.cfg)
        old = dict(name="Original", spec=dict(type="formula", formula=FORMULA, days=5),
                   group=group, verdict="Failed", checks=[], settings=[])
        rows = [old] + [dict(old, name="Other", group="Sector ETFs")] * 31
        renamed = {k: v.replace("days", "window") for k, v in FORMULA.items()}
        def proposal(days, **extra):
            return lambda *a: reply(type="formula", periods=dict(window=days), formula=renamed, **extra)
        with mock.patch.object(skeptic, "history", return_value=rows):
            with self.assertRaisesRegex(ValueError, "Already tested as Original"):
                research.run(self.cfg, proposal(5))
            with self.assertRaisesRegex(ValueError, "Same signal structure"):
                research.run(self.cfg, proposal(10))
            self.assertFalse(self.tested)
            self.verdicts = ["Failed"]
            result = research.run(self.cfg, proposal(10, hypothesis="Less turnover should improve the cost check."))
            self.assertIn("Similar structure to Original", result["note"])
            self.assertIn("Less turnover", result["note"])
        self.assertEqual(research.review(self.cfg, old["spec"], "", rows[1:]), "")

    def test_next_pass_uses_new_failure_without_a_model_or_a_network(self):
        prompts = []
        def fake_model(text, *unused):
            prompts.append(text)
            return reply() if len(prompts) == 1 else reply(name="Second", type="formula",
                                                          formula=FORMULA, periods=dict(days=10))

        def record(name, spec, note):
            row = dict(time="2026-01-01", group=research.group(self.cfg), name=name, spec=spec,
                       checks=[dict(check="20bp costs", passed=False, detail="sample")],
                       settings=[], note=note, verdict="Failed")
            skeptic.save(row)
            return row

        with mock.patch.object(research, "PASSES", 2), mock.patch.object(research, "trial", record):
            research.hunt(self.cfg, fake_model)
        self.assertNotIn(memory.QUESTIONS["20bp costs"], prompts[0])
        self.assertIn(memory.QUESTIONS["20bp costs"], prompts[1])
        self.assertEqual(len(skeptic.history()), 2)

    def test_regimes_use_previous_close_exclude_spy_and_stop_before_holdout(self):
        dates = pd.bdate_range("2020-01-01", periods=264)
        panel = pd.DataFrame({"date": dates, "SPY": [100 + i / 10 for i in range(264)],
                              "A": [100 + i % 3 for i in range(264)]})
        panel["B"] = panel.A * 2
        panel.loc[249:, "SPY"] = 1
        prices = panel.melt("date", var_name="symbol", value_name="close")
        rows = memory.regimes(prices, dates[250])
        self.assertEqual(rows, [dict(spy_vs_200d="At or above", volatility="Low",
                                     sessions=50, mean_correlation=1.)])
        prices.loc[prices.date >= dates[250], "close"] = 99999
        self.assertEqual(memory.regimes(prices, dates[250]), rows)

    def test_expired_snapshot_allows_retest_but_other_errors_stop_it(self):
        spec = dict(type="breakout", entry=30, exit=10)
        old = dict(name="Original", spec=spec, group=research.group(self.cfg), snapshot={"digest": "old"},
                   verdict="Failed", checks=[], settings=[])
        skeptic.verify.side_effect = ValueError("Inputs changed. Retest before approval.")
        self.assertIn("Retest", research.review(self.cfg, spec, "", [old]))
        skeptic.verify.side_effect = ValueError("Missing prices")
        with self.assertRaisesRegex(ValueError, "Missing prices"):
            research.review(self.cfg, spec, "", [old])

    def test_formula_approval_never_installs_python(self):
        self.verdicts = ["Robust"]
        research.run(self.cfg, lambda *a: reply(type="formula", periods=dict(days=5), formula=FORMULA))
        research.approve("Dip buyer")
        self.assertEqual(config.load()["strategies"]["Dip buyer"]["formula"], FORMULA)
        research.remove("Dip buyer")
        with self.assertRaisesRegex(ValueError, "already used"):
            research.run(self.cfg, lambda *a: reply(name="Renamed", type="formula", periods=dict(d=5),
                         formula={k: v.replace("days", "d") for k, v in FORMULA.items()}))

    def test_refuse_code_and_noncausal_formulas(self):
        for bad in ("open('f')", "close.shift(-1)", "lag(close, -1)", "close.iloc[0]", "close.mean()",
                    "close.__class__", "eval('1')", "mean(close, 0)", "2 ** 100"):
            with self.assertRaises(ValueError, msg=bad):
                research.parse(reply(type="formula", periods=dict(days=5), formula=dict(FORMULA, buy=bad)), self.cfg)
        with self.assertRaises(ValueError):
            research.parse(reply(code="print(1)"), self.cfg)

    def test_concurrent_approval_claims_once(self):
        self.verdicts = ["Robust"]
        research.run(self.cfg, lambda *a: reply())
        gate = Barrier(2, timeout=10)

        def approve():
            try:
                return research.approve("Dip buyer")["passed"]
            except ValueError:
                return False

        with mock.patch.object(skeptic, "verify", side_effect=lambda *args: gate.wait()), ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda n: approve(), range(2)))
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(len(skeptic.history()), 1)
        self.assertEqual(config.load()["added"], ["Dip buyer"])

    def test_multiple_testing_penalty_tracks_all_sweeps(self):
        log = [dict(settings=["a", "b"], checks=[], p_value=.02), dict(settings=["c"], checks=[])]
        with mock.patch.object(skeptic, "history", return_value=log):
            self.assertIn("0.06 across 3", research.state(self.cfg)["log"][-1]["confidence"])

    def test_bad_replies_are_refused(self):
        for bad in (reply(name="Crossover"), reply(name="SPY"), reply(type="../x"), reply(periods=dict(entry=0)),
                    reply(periods=dict(min_trades=3)), reply(type="brand_new"),
                    reply(type="dip", code="import os"), "no json"):
            with self.assertRaises(ValueError):
                research.run(self.cfg, lambda *a, bad=bad: bad)
        self.assertEqual(self.tested, [])

    def test_hunt_stops_at_enough_robust_ideas(self):
        names = iter(f"Idea {n}" for n in range(30))
        self.verdicts = ["Failed", "Robust", "Fragile", "Robust", "Robust", "Robust"]
        with mock.patch.object(research, "WANT", 3):
            results = research.hunt(self.cfg, lambda *a: reply(name=next(names), periods=dict(entry=40 + len(self.tested), exit=10)))
        self.assertEqual([r["verdict"] for r in results], ["Failed", "Robust", "Fragile", "Robust", "Robust"])
        self.assertEqual(len(research.candidates()), 3)
        # An unusable reply moves on and is shown to the AI next pass; a failed claude call ends the run.
        sent = []
        with mock.patch.object(research, "PASSES", 2):
            results = research.hunt(self.cfg, lambda text, *a: sent.append(text) or "no json")
        self.assertEqual([r.get("error") for r in results], ["The AI reply was not the expected JSON."] * 2)
        self.assertNotIn("refused", sent[0])
        self.assertIn("refused. Fix the problem or propose another idea:\nThe AI reply was not", sent[1])
        self.verdicts = ["Failed"]
        research.run(self.cfg, lambda *a: reply(name="52-week-high proximity"))
        self.assertEqual(self.tested[-1][0], "52-week-high proximity")

        def broken(*a):
            raise RuntimeError("usage limit")
        with self.assertRaisesRegex(RuntimeError, "usage"):
            research.hunt(self.cfg, broken)

    def test_locked_years_miss_dismisses_and_stays_hidden_from_the_ai(self):
        self.verdicts, self.locked = ["Robust"], False
        research.run(self.cfg, lambda *a: reply())
        self.assertFalse(research.approve("Dip buyer")["passed"])
        self.assertEqual(research.candidates(), {})
        with self.assertRaisesRegex(ValueError, "already used"):
            research.run(self.cfg, lambda *a: reply(name="New name"))
        self.assertNotIn("Dip buyer", config.load()["strategies"])
        self.assertEqual(skeptic.history()[-1]["verdict"], "Failed")
        self.assertNotIn("Locked years", research.prompt(self.cfg))
        self.assertIn("published before 2025-01-01", research.prompt(self.cfg))
