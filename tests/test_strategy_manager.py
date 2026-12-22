import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from trading_research import config
from trading_research.ai import registry, research
from trading_research.backtest import forward, skeptic
from trading_research.dashboard import server, strategies
from trading_research.paper import runner


class StrategyManagerTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        for obj, field, path in [(config, "ADDED", "registry.json"), (forward, "DB", "trial.sqlite3"),
                                 (runner, "RUNS", "paper.sqlite3"), (strategies, "REVIEWS", "notes.sqlite3"),
                                 (server, "RUNS", "runs"), (skeptic, "LOG", "research.jsonl")]:
            self.enterContext(patch.object(obj, field, root / path))
        self.spec = dict(type="breakout", entry=55, exit=20, min_trades=10)
        self.cfg = dict(strategies={"Rule": self.spec}, paper={"strategies": []}, added=[])
        self.enterContext(patch.object(config, "load", return_value=self.cfg))
        self.enterContext(patch("trading_research.dashboard.market.client", side_effect=AssertionError))
        self.enterContext(patch("subprocess.run", side_effect=AssertionError))
        self.entry = dict(name="Idea", spec=self.spec, verdict="Robust", group="ETFs",
                          checks=[], settings=[], time="2026-01-01")

    def load(self):
        result = server.dispatch("strategy-manager", {})
        json.dumps(result, allow_nan=False)
        return result["profiles"]

    def test_signal_identity_reused_name_and_review_history(self):
        log = [dict(self.entry, verdict="Failed"),
               dict(self.entry, name="Rule", spec=dict(self.spec, entry=20), verdict="Fragile")]
        with patch.object(skeptic, "history", return_value=log):
            current, old = self.load()
        self.assertEqual(current["aliases"], ["Idea"])
        self.assertNotEqual(current["id"], old["id"])
        self.assertEqual(old["status"], "Fragile")
        self.assertFalse(strategies.REVIEWS.exists())
        payload = dict(id=current["id"], decision="Pause review", note="  Check costs.  ")
        for changed in (dict(id="bad"), dict(note=" "), dict(decision="Approve")):
            with self.assertRaises(ValueError):
                server.dispatch("strategy-review", dict(payload, **changed))
        server.dispatch("strategy-review", payload)
        server.dispatch("strategy-review", dict(payload, decision="Monitor", note="Restored"))
        self.assertEqual(self.load()[0]["status"], "Configured")
        self.cfg["strategies"].clear()
        archived, = self.load()
        self.assertEqual(archived["status"], "Historical")
        self.assertEqual([r["note"] for r in archived["reviews"]], ["Restored", "Check costs."])
        self.assertFalse(runner.RUNS.exists() or forward.DB.exists() or config.ADDED.with_suffix(".sqlite3").exists())

    def test_locked_reservation_is_never_reopened(self):
        self.cfg["strategies"].clear()
        key = research.identity(self.spec)
        entry = json.dumps(self.entry)
        with registry.transaction() as db:
            db.execute("INSERT INTO candidates VALUES (?,?,?)", ("Idea", key, entry))
        self.assertEqual(self.load()[0]["status"], "Awaiting approval")
        with registry.transaction() as db:
            db.execute("DELETE FROM candidates")
            db.execute("INSERT INTO claims(identity,name,entry) VALUES (?,?,?)", (key, "Idea", entry))
        self.assertEqual(self.load()[0]["status"], "Check reserved")
        failure = dict(self.entry, verdict="Failed", time="2026-02-01",
                       checks=[dict(check="Locked years", passed=False)])
        with registry.transaction() as db:
            db.execute("UPDATE claims SET result=?", (json.dumps(failure),))
        p, = self.load()
        self.assertEqual(p["status"], "Locked check failed")
        self.assertEqual(len(p["research"]), 2)
        with registry.transaction() as db, self.assertRaisesRegex(ValueError, "already used"):
            registry.check_available(db, key, "Alias")

    def test_queue_exits_remain_visible_and_idempotent(self):
        self.cfg["strategies"].clear()
        with registry.transaction() as db:
            db.execute("INSERT INTO candidates VALUES (?,?,?)",
                       ("Idea", research.identity(self.spec), json.dumps(self.entry)))
        research.dismiss("Idea")
        research.dismiss("Idea")
        p, = self.load()
        self.assertEqual(p["status"], "Dismissed")
        self.assertEqual(len(p["exits"]), 1)
        with registry.transaction() as db:
            db.execute("INSERT INTO approved VALUES (?,?)", ("Idea", json.dumps(self.spec)))
        research.remove("Idea")
        p, = self.load()
        self.assertEqual(p["status"], "Removed")
        self.assertEqual([r["action"] for r in p["exits"]], ["Removed", "Dismissed"])

    def test_independent_trials_use_frozen_thresholds(self):
        spec = dict(self.spec, min_trades=2)
        t = dict(plan=dict(strategies={"Rule": spec}), universe="A", risk="low", dates=["a", "b"],
                 sessions=2, minimum={"Rule": 2}, control={"Rule": None}, benchmarks=["SPY"])
        grade = {"Strategy": "Rule", "Separate trades": 2, "Lead (pp)": 1, "Result": "Passed", "Paused": False}
        result = dict(sessions=2, verdicts=[grade], summary="rule,return_pct,sharpe\nRule,2.5,nan\n")
        latest = {"a": result, "b": None}
        with patch.object(forward, "trials", return_value={"a": t, "b": dict(t, universe="B")}), \
                patch.object(forward, "latest", side_effect=latest.get):
            p, = self.load()
            self.assertEqual(p["status"], "Forward testing")
            self.assertEqual(p["trials"][0]["required"], 2)
            self.assertEqual(p["trials"][0]["return_pct"], 2.5)
            self.assertIsNone(p["trials"][0]["sharpe"])
            latest["b"] = dict(result, verdicts=[dict(grade, Result="Failed")])
            self.assertEqual(self.load()[0]["status"], "Mixed results")
            latest["b"] = result
            self.assertEqual(self.load()[0]["status"], "Forward passed")
            self.assertFalse(self.load()[0]["admitted"])

    def test_admission_and_portfolio_pause_are_separate_from_review(self):
        self.cfg["paper"]["strategies"] = ["Rule"]
        self.assertEqual(self.load()[0]["status"], "Paper admitted")
        db = runner.connect()
        self.addCleanup(db.close)
        with db:
            db.executemany("INSERT INTO runs VALUES (?,?,?,?,?)", [
                ("2026-01-02", "Rule", 4900, 0, ""), ("2026-01-02", runner.PORTFOLIO, 4900, 1, "")])
        p, = self.load()
        self.assertTrue(p["portfolio_pause"])
        self.assertEqual(p["status"], "Paper paused")
        server.dispatch("strategy-review", dict(id=p["id"], decision="Retire from review", note="Revisit"))
        self.assertEqual(self.load()[0]["status"], "Paper paused")
        self.assertEqual(self.cfg["paper"]["strategies"], ["Rule"])

    def test_only_active_sourced_reports_count(self):
        for name in ("active", "development/demo", "unknown"):
            path = server.RUNS / name
            path.mkdir(parents=True)
            meta = dict(plan=dict(strategies={"Rule": self.spec}), universe="A", risk_profile="low",
                        start="2025-01-01", end="2025-12-31", price_source="Alpaca SIP" if name!="unknown" else None)
            (path / "settings.json").write_text(json.dumps(meta))
            (path / "summary.csv").write_text("rule,return_pct,sharpe\nRule,3.1,\nSPY,2,1\n")
        p, = self.load()
        self.assertEqual(p["status"], "Backtested")
        self.assertEqual([r["id"] for r in p["runs"]], ["active"])
