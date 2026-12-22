"""Library v2 budgets, limits, missing inputs and causality. Disposable journals, synthetic prices, no network."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from tests.test_skeptic import walk
from trading_research import config, data
from trading_research.backtest import skeptic
from trading_research.dashboard import server
from trading_research.discovery import pipeline, quant, registry
from trading_research.strategies import daily, formula

# Library v1 ids. Version 2 must not change them, or earlier history stops matching.
V1_IDS = ["883721c7", "dd6b2c56", "8dd0bbb8", "a47f5b9d", "e9409b60", "8911d5eb"]
NONCAUSAL = ["lag(close, -1) > close", "lag(close, 0) > close", "change(close, 0) > 0", "mean(close, -5) > close",
             "highest(close, 0) > 0", "close.shift(-1) > close", "shift(close, -1) > close",
             "lag(close, 1.5) > close", "lag(close, True) > close", "lag(close, -(1)) > close",
             "lag(close, 3000) > close", "lag(5, 1) > close", "close[1] > close"]


def entry(job, verdict, time, settings=None, group=None):
    return dict(time=time, name=job["name"], spec=job["spec"], group=group, verdict=verdict, checks=[],
                note="synthetic", settings=settings or quant.setting_ids(job["spec"]))


def stable(make, close):
    """Book's prefix check: signals must not change when later prices arrive."""
    masks = make(close)
    return all(x.iloc[:end].equals(y) for end in range(250, len(close), 150)
               for x, y in zip(masks, make(close.iloc[:end])))


class LibraryTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(config, "ADDED", root / "strategies.json"))
        self.enterContext(patch.object(skeptic, "LOG", root / "research.jsonl"))
        self.enterContext(patch.object(skeptic, "NOTES", root / "research.md"))
        self.enterContext(patch.object(data, "DATA", root / "logs/alpaca"))
        self.enterContext(patch.dict(pipeline.progress, {"results": []}, clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.cfg = config.load()
        self.group = pipeline.group(self.cfg)
        self.jobs = {j["name"]: j for j in quant.library()}
        self.rm63, self.rm126 = self.jobs["Relative momentum 63d"], self.jobs["Relative momentum 126d"]

    def item(self, job):
        return next(i for i in quant.catalog(self.cfg, skeptic.history()) if i["id"] == job["id"])

    def save(self, job, verdict, time):
        skeptic.save(entry(job, verdict, time, group=self.group))

    def test_v1_ids_survive_and_every_entry_is_documented(self):
        self.assertEqual(sorted(j["id"][:8] for j in self.jobs.values()), sorted(V1_IDS))
        for item in quant.catalog(self.cfg, []):
            self.assertEqual(item["version"], 2)
            self.assertTrue(item["hypothesis"] and item["availability"] and item["control"]["description"])
            self.assertTrue(set(item["inputs"]) <= {"close", "spy"} and item["inputs"])
            self.assertEqual(set(item["limits"]), {k for k in daily.periods(item["spec"]) if k != "formula"})
            self.assertEqual(item["budget"], dict(limit=quant.FAMILIES[item["family"]]["budget"], used=0,
                                                  remaining=quant.FAMILIES[item["family"]]["budget"]))
            self.assertEqual(item["tried"], [])
            self.assertLessEqual(item["settings"], item["budget"]["limit"])
        self.assertEqual(quant.catalog(self.cfg, []), server.dispatch("research", {"catalog": True})["library"])

    def test_controls_are_causal_replayable_and_preserve_span(self):
        close = walk(["SPY", "AAA"]).pivot(index="date", columns="symbol", values="close")
        for item in self.jobs.values():
            spec = item["control"]["spec"]
            self.assertEqual(spec["span"], item["spec"]["span"])
            self.assertNotEqual(spec["formula"], item["spec"]["formula"])
            self.assertTrue(stable(lambda prices: daily.signals(prices, spec), close))

    def test_runtime_error_charges_only_after_evaluation_starts(self):
        with patch.object(pipeline, "submit", side_effect=RuntimeError("busy")):
            with self.assertRaisesRegex(RuntimeError, "busy"):
                quant.batch(self.cfg, [self.rm63], Event())
        self.assertEqual(self.item(self.rm63)["budget"]["used"], 0)
        with patch.object(pipeline, "trial", side_effect=RuntimeError("interrupted")):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                quant.batch(self.cfg, [self.rm63], Event())
        self.assertEqual(self.item(self.rm63)["budget"]["used"], 5)

    def test_parameter_limits_reject_specs_outside_them(self):
        for key, value in (("span", 10), ("span", 500), ("fast", 1)):
            spec = dict(self.jobs["Trend pullback 63d"]["spec"], **{key: value})
            with self.assertRaisesRegex(ValueError, "outside the permitted"):
                quant.check_limits("Trend pullback", spec)
        edge = dict(self.rm63["spec"], span=26)  # the 0.8 sweep step lands at 21, the lower limit
        quant.check_limits("Relative momentum", edge)
        with self.assertRaisesRegex(ValueError, "outside"):
            quant.check_limits("Relative momentum", dict(edge, span=25))
        with self.assertRaisesRegex(ValueError, "outside"):
            quant.check_limits("Volatility filter", dict(self.rm63["spec"], extra=5))  # unlisted period

    def test_noncausal_formulas_are_refused_and_causal_ones_are_prefix_stable(self):
        for text in NONCAUSAL:
            with self.subTest(text), self.assertRaises(ValueError):
                formula.warmup(dict(buy=text, sell="close < 0"))
        for bad in (0, -1):
            with self.assertRaises(ValueError):
                formula.warmup(dict(buy="lag(close, d) > close", sell="close < 0"), d=bad)
            with self.assertRaisesRegex(ValueError, "positive"):
                daily.warmup(dict(type="formula", d=bad, formula=dict(buy="lag(close, d) > close", sell="close < 0")))
        close = walk(["SPY", "ABC", "XYZ"]).pivot(index="date", columns="symbol", values="close")
        self.assertFalse(stable(lambda c: (c.drop(columns="SPY").shift(-1) > 0, c.drop(columns="SPY") < 0), close))
        for job in self.jobs.values():
            self.assertTrue(stable(lambda c: daily.signals(c, job["spec"]), close), job["name"])

    def test_failed_attempts_spend_budget_and_duplicates_do_not(self):
        self.assertEqual(self.item(self.rm63)["budget"]["used"], 0)
        self.save(self.rm63, "Failed", "2026-01-01T00:00:00+00:00")
        item = self.item(self.rm63)
        self.assertEqual((item["budget"]["used"], item["budget"]["remaining"]), (5, 15))
        self.assertEqual({r["status"] for r in item["tried"]}, {"failed"})
        self.assertTrue(item["tested"])
        self.assertEqual(self.item(self.rm126)["budget"]["used"], 5)  # same family, shared budget
        # A second journal row for the same settings is a repeat: shown, never charged twice.
        self.save(dict(self.rm63, name="Alias"), "Failed", "2026-01-02T00:00:00+00:00")
        item = self.item(self.rm63)
        self.assertEqual(item["budget"]["used"], 5)
        self.assertEqual([r["status"] for r in item["tried"]], ["failed"] * 5 + ["duplicate"] * 5)
        self.save(self.rm126, "Robust", "2026-01-03T00:00:00+00:00")
        item = self.item(self.rm126)
        self.assertEqual(item["budget"]["used"], 10)
        self.assertEqual(sum(r["status"] == "passed" for r in item["tried"]), 5)
        self.assertEqual(self.item(self.jobs["Trend pullback 63d"])["budget"]["used"], 0)

    def test_batch_over_remaining_budget_is_refused(self):
        with patch.object(data, "available", return_value=True), \
                patch.dict(quant.FAMILIES["Relative momentum"], budget=9):
            with self.assertRaisesRegex(ValueError, "9 of 9 search settings left and this batch needs 10"):
                quant.select(self.cfg, [self.rm63["id"], self.rm126["id"]])
            self.assertEqual(len(quant.select(self.cfg, [self.rm63["id"]])), 1)
            self.save(self.rm63, "Failed", "2026-01-01T00:00:00+00:00")
            with self.assertRaisesRegex(ValueError, "4 of 9 search settings left and this batch needs 5"):
                quant.select(self.cfg, [self.rm126["id"]])
        with patch.object(data, "available", return_value=True):
            self.assertEqual(len(quant.select(self.cfg, [self.rm126["id"]])), 1)

    def test_delayed_batch_rechecks_budget_inside_submission_lock(self):
        with patch.object(data, "available", return_value=True), \
                patch.dict(quant.FAMILIES["Relative momentum"], budget=9), \
                patch.object(pipeline, "trial", side_effect=AssertionError("budget exceeded")):
            jobs = quant.select(self.cfg, [self.rm126["id"]])
            self.save(self.rm63, "Failed", "2026-01-01T00:00:00+00:00")
            quant.batch(self.cfg, jobs, Event())
            self.assertIn("4 of 9 search settings left", pipeline.progress["results"][-1]["error"])
            self.assertEqual(self.item(self.rm126)["budget"]["used"], 5)

    def test_errored_and_refused_batch_attempts_are_accounted(self):
        def broken(name, spec, note, origin):
            raise ValueError("Testing it failed: boom")
        with patch.object(pipeline, "trial", broken):
            quant.batch(self.cfg, [self.rm63], Event())
        self.assertIn("boom", pipeline.progress["results"][-1]["error"])
        item = self.item(self.rm63)
        self.assertEqual(item["budget"]["used"], 5)
        self.assertEqual({(r["status"], r["verdict"]) for r in item["tried"]}, {("failed", "Error")})
        self.assertFalse(skeptic.history())

        def clean(name, spec, note, origin):
            self.save(self.rm63, "Robust", "2099-01-01T00:00:00+00:00")
            return dict(name=name, spec=spec, verdict="Robust", checks=[], settings=[])
        with patch.object(pipeline, "trial", clean):
            quant.batch(self.cfg, [self.rm63], Event())
        item = self.item(self.rm63)  # the retry is not a repeat and is not charged again
        self.assertEqual(item["budget"]["used"], 5)
        self.assertEqual([r["status"] for r in item["tried"]], ["failed"] * 5 + ["passed"] * 5)
        with patch.object(pipeline, "trial", self.fail):
            quant.batch(self.cfg, [self.rm63], Event())  # refused before any sweep
        self.assertRegex(pipeline.progress["results"][-1]["error"], "Already tested|waiting")
        item = self.item(self.rm63)
        self.assertEqual(item["budget"]["used"], 5)
        self.assertEqual(sum(r["status"] == "duplicate" for r in item["tried"]), 5)

    def test_missing_inputs_are_reported_and_refused(self):
        cfg = deepcopy(self.cfg)
        cfg["groups"][self.group] = [s for s in cfg["groups"][self.group] if s != "SPY"]
        by_name = {i["name"]: i for i in quant.catalog(cfg, [])}
        self.assertEqual(by_name["Relative momentum 63d"]["missing"], ["spy"])
        self.assertFalse(by_name["Relative momentum 63d"]["available"])
        self.assertTrue(by_name["Trend pullback 63d"]["available"])
        with patch.object(data, "available", return_value=True):
            with self.assertRaisesRegex(ValueError, "needs spy"):
                quant.select(cfg, [self.rm63["id"]])
            self.assertEqual(len(quant.select(cfg, [self.jobs["Trend pullback 63d"]["id"]])), 1)
        cfg["groups"][self.group] = ["SPY"]
        self.assertEqual({tuple(i["missing"]) for i in quant.catalog(cfg, [])}, {("close",)})

    def test_search_never_touches_the_approval_boundary(self):
        def offline(name, spec, note, origin):
            self.save(self.jobs[name], "Failed", "2026-02-01T00:00:00+00:00")
            return dict(name=name, spec=spec, verdict="Failed", checks=[], settings=[])
        with patch.object(pipeline, "trial", offline), patch.object(data, "available", return_value=True):
            quant.batch(self.cfg, quant.select(self.cfg, [self.rm63["id"], self.jobs["Volatility filter 63d"]["id"]]),
                        Event())
        self.assertEqual(len(pipeline.progress["results"]), 2)
        self.assertEqual(registry.approved(), {})
        with registry.transaction() as db:
            for table in ("approved", "claims", "candidates"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0, table)
        self.assertFalse(hasattr(quant, "registry"))
