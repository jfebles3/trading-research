"""Checkpoints are read-only progress reports on disposable journals and hand-built fixtures."""
from contextlib import closing
import builtins
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd

from trading_research.backtest import checkpoints, forward
from trading_research.dashboard import server

TWO = dict(trades=dict(Crossover=3, Breakout=4))


class ReadOnlyAI(unittest.TestCase):
    def test_saved_picks_never_trigger_grading(self):
        from trading_research import config
        from trading_research.ai import picks
        with patch.object(picks, "picks", return_value=[dict(created="2020-01-01", session="2020-01-02")]), \
                patch.object(picks, "grade") as grade:
            item = checkpoints.ai_item(config.load())
            grade.assert_not_called()
            self.assertIn("No saved grade", item["reason"])
            self.assertEqual(item["status"], "pending")


def tree(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(root).rglob("*")) if p.is_file()}


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(forward, "DB", self.root / "trials.db"))

    def journal(self, name, **kw):
        spec, ev = checkpoints.fixture(**{**checkpoints.SCENARIOS[name], **kw})
        trial = name.lower().replace(" ", "-")
        with closing(forward.connect()) as db, db:
            forward.record(db, trial, "Registered", spec)
            if ev:
                forward.record(db, trial, "Evaluated", ev)
        return trial

    def status(self, name, **kw):
        trial = self.journal(name, **kw)
        return next(c for c in checkpoints.collect() if c["id"] == trial)

    def test_incomplete_trial_is_pending_with_progress(self):
        c = self.status("Incomplete")
        self.assertEqual(c["status"], "pending")
        self.assertEqual((c["window"]["done"], c["window"]["sessions"]), (8, 20))
        self.assertEqual([(s["trades"], s["minimum"]) for s in c["strategies"]], [(1, 2), (1, 3)])
        self.assertIn("8 of 20 sessions graded", c["reason"])

    def test_minimum_trades_met_early_never_passes(self):
        c = self.status("Minimum met early")
        self.assertTrue(all(s["trades"] >= s["minimum"] for s in c["strategies"]))
        self.assertTrue(all(s["saved_result"] == "Inconclusive" and s["status"] == "pending" for s in c["strategies"]))
        self.assertEqual(c["status"], "pending")
        # However far ahead, no early checkpoint may read as passed.
        for done in range(1, 20):
            spec, ev = checkpoints.fixture(**{**checkpoints.SCENARIOS["Passed"], "done": done})
            self.assertEqual(checkpoints.trial_checkpoint("t", spec, ev)["status"], "pending", done)

    def test_failed_and_passed_only_at_window_end(self):
        failed, passed = self.status("Failed"), self.status("Passed")
        self.assertEqual((failed["status"], passed["status"]), ("failed", "passed"))
        self.assertTrue(failed["window"]["closed"])
        self.assertEqual({s["name"]: s["status"] for s in failed["strategies"]}, dict(Crossover="passed", Breakout="failed"))
        self.assertTrue(all(s["saved_result"] == s["status"].capitalize() for s in passed["strategies"]))

    def test_window_ended_below_minimum_stays_pending(self):
        c = self.status("Window ended short")
        self.assertEqual(c["status"], "pending")
        self.assertTrue(c["window"]["closed"])
        self.assertIn("stays Inconclusive", c["reason"])

    def test_benchmark_and_control_comparisons(self):
        c = self.status("Passed")
        cross = next(s for s in c["strategies"] if s["name"] == "Crossover")
        got = {x["name"]: (x["kind"], x["return_pct"], x["ahead"]) for x in cross["comparisons"]}
        self.assertEqual(got, dict(Cash=("benchmark", 0.0, True), SPY=("benchmark", 3.0, True), Breakout=("control", 5.0, True)))
        self.assertAlmostEqual(cross["lead_pp"], 3.0)
        # The control is part of the bar: Crossover at 4.0 loses to Breakout at 5.0 even though it beats SPY.
        spec, ev = checkpoints.fixture(**{**checkpoints.SCENARIOS["Passed"], "returns": dict(Crossover=4.0, Breakout=5.0)})
        cross = checkpoints.trial_checkpoint("t", spec, ev)["strategies"][0]
        self.assertEqual((cross["status"], cross["lead_pp"]), ("failed", -1.0))

    def test_drawdown_pause_is_a_warning_until_the_window_ends(self):
        c = self.status("Early pause")
        cross = c["strategies"][0]
        self.assertTrue(cross["paused"])
        self.assertEqual((c["status"], cross["status"]), ("pending", "pending"))
        self.assertTrue(any("Drawdown pause" in w for w in cross["warnings"]))
        # Once the window and minimum are reached the same pause fails the strategy, as forward.grade does.
        spec, ev = checkpoints.fixture(**{**checkpoints.SCENARIOS["Early pause"], "done": 20, "trades": dict(Crossover=3, Breakout=4)})
        self.assertEqual(checkpoints.trial_checkpoint("t", spec, ev)["strategies"][0]["status"], "failed")

    def test_missing_evaluation_is_pending_with_reason(self):
        c = self.status("No evaluation")
        self.assertEqual((c["status"], c["as_of"], c["curve"]), ("pending", None, []))
        self.assertEqual(c["window"]["done"], 0)
        self.assertIn("No evaluation saved yet", c["reason"])
        self.assertTrue(all(s["status"] == "pending" and s["trades"] == 0 for s in c["strategies"]))

    def test_stale_latest_evaluation_is_flagged_from_data_not_clock(self):
        spec, ev = checkpoints.fixture(**checkpoints.SCENARIOS["Incomplete"])
        days = spec["dates"][-20:]
        fresh = checkpoints.trial_checkpoint("t", spec, ev, through=days[7])
        stale = checkpoints.trial_checkpoint("t", spec, ev, through=days[12])
        self.assertEqual((fresh["stale"], fresh["sessions_behind"]), (False, 0))
        self.assertEqual((stale["stale"], stale["sessions_behind"], stale["status"]), (True, 5, "pending"))
        self.assertEqual(stale["as_of"], days[7])

    def test_checkpoint_does_not_regrade(self):
        spec, ev = checkpoints.fixture(**checkpoints.SCENARIOS["Incomplete"])
        with patch.object(forward, "grade", side_effect=AssertionError):
            checkpoints.trial_checkpoint("t", spec, ev)
        self.assertEqual(checkpoints.curve(pd.DataFrame([dict(date="2020-01-01", A=90)]), ["A"], 100)[0]["A"], -10)

    def test_saved_verdict_cannot_override_frozen_dates(self):
        spec, ev = checkpoints.fixture(**checkpoints.SCENARIOS["Passed"])
        first = spec["dates"][-spec["sessions"]]
        for changes in (dict(end=first), dict(sessions=21),
                        dict(equity=ev["equity"].replace(first, spec["dates"][0])),
                        dict(orders=ev["orders"].replace(first, spec["dates"][0]))):
            item = checkpoints.trial_checkpoint("bad", spec, {**ev, **changes})
            self.assertEqual(item["status"], "pending")
            self.assertIn("frozen window", item["reason"])
            self.assertFalse(item["curve"])

    def test_inconsistent_margin_suppresses_pass(self):
        spec, ev = checkpoints.fixture(**checkpoints.SCENARIOS["Passed"])
        ev["verdicts"][0]["Lead (pp)"] = -10
        self.assertEqual(checkpoints.trial_checkpoint("t", spec, ev)["status"], "pending")

    def test_untrusted_saved_verdict_is_not_passed_through(self):
        spec, ev = checkpoints.fixture(**{**checkpoints.SCENARIOS["Incomplete"]})
        ev["verdicts"][0]["Result"] = "Passed"
        c = checkpoints.trial_checkpoint("t", spec, ev)
        self.assertEqual(c["status"], "pending")
        self.assertIn("disagrees", c["reason"])

    def test_rule_hash_is_stable_and_verifies_the_frozen_rules(self):
        spec, ev = checkpoints.fixture(**checkpoints.SCENARIOS["Incomplete"])
        a = checkpoints.trial_checkpoint("t", spec, ev)
        self.assertEqual(a["rule_hash"], checkpoints.trial_checkpoint("u", spec, None)["rule_hash"])
        for key, value in (("minimum", dict(Crossover=1, Breakout=1)), ("sessions", 19), ("benchmarks", ["Cash"])):
            self.assertNotEqual(checkpoints.trial_checkpoint("t", {**spec, key: value}, None)["rule_hash"], a["rule_hash"])

    def test_output_is_byte_identical_and_has_no_clock_fields(self):
        for name in checkpoints.SCENARIOS:
            self.journal(name)
        first = json.dumps(checkpoints.collect("2030-02-01"), sort_keys=True)
        with patch.object(forward, "now", side_effect=AssertionError("clock read")):
            self.assertEqual(json.dumps(checkpoints.collect("2030-02-01"), sort_keys=True), first)
        self.assertEqual(json.dumps(checkpoints.synthetic()), json.dumps(checkpoints.synthetic()))

    def test_read_only_and_leaves_trial_records_unchanged(self):
        for name in checkpoints.SCENARIOS:
            self.journal(name)
        before = (tree(self.root), forward.trials(), forward.history(), [forward.latest(k) for k in forward.trials()])
        real = sqlite3.connect
        writes = []
        real_open = builtins.open

        def guard(file, mode="r", *a, **k):
            if set(mode) & set("wax+"):
                writes.append(file)
            return real_open(file, mode, *a, **k)

        def read_only(path, *a, **k):  # SQLite itself refuses any write on this connection
            return real(Path(path).as_uri() + "?mode=ro", uri=True, **{**k, "timeout": 30})

        stop = AssertionError("must not be called")
        with patch.object(builtins, "open", guard), patch.object(forward.sqlite3, "connect", read_only), \
                patch.object(forward, "record", side_effect=stop), patch.object(forward, "evaluate", side_effect=stop), \
                patch.object(forward, "register", side_effect=stop):
            out = checkpoints.collect("2030-02-01")
        self.assertEqual(len(out), len(checkpoints.SCENARIOS))
        self.assertEqual(writes, [])
        after = (tree(self.root), forward.trials(), forward.history(), [forward.latest(k) for k in forward.trials()])
        self.assertEqual(before, after)

    def test_ai_trial_checkpoint_follows_the_forward_rule(self):
        from trading_research.ai import picks
        days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2030-01-02", periods=10)]
        raw = pd.DataFrame([dict(date=pd.Timestamp(d), symbol=s, open=100 + i * k)
                            for i, d in enumerate(days) for s, k in (("AAA", 2), ("BBB", 1), ("SPY", 0.5))])
        cfg = dict(groups=dict(G=["AAA", "BBB", "SPY"]), ai=dict(group="G", max_picks=1, min_trades=2),
                   study=dict(bps=0, starting_cash=100000), trials=dict(sessions=6, benchmarks=["Cash", "SPY", "Equal basket"]))
        saved = lambda ds: [dict(session=d, created=d + "T00:00:00+00:00", picks=["AAA"], reason="x") for d in ds]
        half = saved(days[:3])
        c = checkpoints.ai_checkpoint(cfg, half, picks.grade(cfg, raw, half))
        self.assertEqual((c["status"], c["frozen"], c["window"]["start"], c["window"]["end"]), ("pending", False, days[0], None))
        self.assertEqual(c["strategies"][0]["trades"], 1)
        self.assertEqual(c["curve"][0]["date"], days[0])
        self.assertEqual(checkpoints.ai_checkpoint(cfg, [], None)["status"], "pending")
        waiting = checkpoints.ai_checkpoint(cfg, half, None)  # picks saved, no later price yet
        self.assertEqual((waiting["status"], waiting["window"]["done"]), ("pending", 0))
        self.assertIn("3 pick(s) saved", waiting["reason"])
        self.assertEqual(checkpoints.ai_checkpoint(cfg, [], None)["rule_hash"], c["rule_hash"])

    def test_synthetic_demo_is_saved_apart_and_labelled(self):
        path = checkpoints.save_synthetic(self.root)
        self.assertEqual(path.parent, self.root / "synthetic" / "checkpoints")
        runs = checkpoints.load_synthetic(self.root)
        self.assertEqual(len(runs), 1)
        self.assertTrue(runs[0]["synthetic"] and all(i["synthetic"] for i in runs[0]["items"]))
        self.assertEqual({i["label"]: i["status"] for i in runs[0]["items"]}["Passed"], "passed")
        (self.root / "synthetic" / "checkpoints" / "bad.json").write_text("{", encoding="utf8")
        self.assertEqual(len(checkpoints.load_synthetic(self.root)), 1)

    def test_server_action_keeps_real_and_synthetic_apart(self):
        self.journal("Incomplete")
        self.enterContext(patch.object(checkpoints, "ai_item", return_value=dict(id="ai-trial", synthetic=False)))
        self.enterContext(patch.object(checkpoints, "LOGS", self.root))
        checkpoints.save_synthetic()
        self.enterContext(patch.object(server.data, "manifest", return_value={"end": "2030-01-10"}))
        out = server.dispatch("checkpoints", {})
        self.assertEqual([c["id"] for c in out["real"]], ["incomplete", "ai-trial"])
        self.assertFalse(any(c["synthetic"] for c in out["real"]))
        self.assertTrue(all(i["synthetic"] for r in out["synthetic"] for i in r["items"]))


if __name__ == "__main__":
    unittest.main()
