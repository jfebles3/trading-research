"""Synthetic cycle tests. No network, model, market or order access."""
from contextlib import closing
from datetime import datetime, timedelta
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tests.test_futures_scout import card
from trading_research.futures import scout_night as night, scout_sources, scout_worker


def source(i):
    proposal = card(i)
    proposal["source_url"] += str(i)
    return dict(title="Synthetic", url=proposal["source_url"], card=proposal, reason="")


def outcome(*args, **kwargs):
    return dict(promising=True, trades=200, payout_cents=50, net_cents=100, reason="Synthetic")


class Nights(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = temp.name
        self.now = datetime(2026, 12, 25, 21)
        self.approval = self.enterContext(patch.object(night, "_approval", return_value=("plan", 19)))
        self.search = self.enterContext(patch.object(scout_sources, "discover", return_value=[source(i) for i in range(6)]))
        self.run_trial = self.enterContext(patch.object(scout_worker, "evaluate", side_effect=outcome))
        self.enterContext(patch.dict(night.os.environ, {"SCOUT_LOCAL_GGUF": ""}))

    def tick(self):
        night.tick(self.root, lambda: self.now)
        return night.morning(self.root)

    def test_default_is_ten_and_existing_limits_are_preserved(self):
        self.assertEqual(night.morning(self.root)["budget"], 10)
        with closing(night._db(self.root)):
            self.assertEqual(night.morning(self.root)["budget"], 10)
        night.configure(False, 4, self.root)
        self.assertEqual(night.morning(self.root)["budget"], 4)
        self.assertFalse(night.morning(self.root)["enabled"])

    def test_disabled_daytime_and_invalid_budget(self):
        self.assertFalse(self.tick()["enabled"])
        for value in (0, 11, True, 1.2):
            with self.assertRaises(ValueError):
                night.configure(True, value, self.root)
        night.configure(True, 3, self.root)
        self.now = self.now.replace(hour=10)
        self.tick()
        self.search.assert_not_called()
        self.run_trial.assert_not_called()

    def test_budget_dedup_and_midnight(self):
        night.configure(True, 2, self.root)
        dupe = source(0)
        dupe["url"] = dupe["card"]["source_url"] = "https://example.test/duplicate"
        self.search.return_value.append(dupe)
        result = self.tick()
        self.assertEqual((result["duplicates"], result["tested"], len(result["promising"])), (1, 2, 2))
        self.assertFalse(result["routing"])
        self.assertEqual(self.run_trial.call_args.kwargs["attempts"], 21)
        self.tick()
        self.assertEqual(self.search.call_count, 1)
        self.now += timedelta(hours=4)
        self.assertEqual(self.tick()["tested"], 2)
        self.assertEqual(self.run_trial.call_count, 2)
        self.now += timedelta(hours=6)
        self.assertEqual(self.tick()["state"], "finished")
        self.now += timedelta(hours=14)
        self.assertEqual(self.tick()["tested"], 2)
        self.assertEqual(self.run_trial.call_count, 4)
        self.assertEqual(self.run_trial.call_args.kwargs["attempts"], 23)

    def test_crash_resumes_same_trial_and_pause_prevents_new_work(self):
        night.configure(True, 2, self.root)
        self.run_trial.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.tick()
        original = self.run_trial.call_args
        def pause(*args, **kwargs):
            night.configure(False, 2, self.root)
            return outcome()
        self.run_trial.side_effect = pause
        self.assertEqual(self.tick()["tested"], 1)
        self.assertEqual(self.run_trial.call_args, original)
        self.tick()
        self.assertEqual(self.run_trial.call_count, 2)

    def test_approval_drift_and_failure_are_visible(self):
        night.configure(True, 1, self.root)
        self.approval.return_value = ("changed", 19)
        self.assertIn("Reapprove", self.tick()["blockers"][0])
        self.search.assert_not_called()
        night.configure(True, 1, self.root)
        self.run_trial.side_effect = ValueError("failed")
        result = self.tick()
        self.assertEqual(result["tested"], 0)
        self.assertTrue(result["blockers"])
        self.now += timedelta(hours=1)
        self.tick()
        self.assertEqual(self.run_trial.call_count, 1)

    def test_local_variation_cannot_exceed_one_in_five(self):
        night.configure(True, 5, self.root)
        with patch.dict(night.os.environ, {"SCOUT_LOCAL_GGUF": "fake"}), patch.object(
                scout_worker, "variant", side_effect=lambda c, _: dict(c, stop=dict(c["stop"], value=22))):
            result = self.tick()
        self.assertEqual(result["tested"], 5)
        self.assertEqual([args.args[0]["stop"]["value"] for args in self.run_trial.call_args_list], [20]*4 + [22])

    def test_import_never_starts_work(self):
        with patch.object(scout_sources, "extract", return_value=source(10)):
            result = night.import_source("Synthetic", "https://example.test", "text", self.root)
        self.assertEqual(result["recent"][0]["status"], "queued")
        self.run_trial.assert_not_called()
        self.search.assert_not_called()

    def test_real_parser_to_queue_and_rejection_of_negated_rule(self):
        self.search.return_value = []
        night.configure(True, 1, self.root)
        for i, prefix in enumerate(("Never buy", "Buy")):
            night.import_source("MNQ futures", "https://example.test/" + str(i),
                                prefix + " when 5-minute close above previous day's high. Stop 10 ticks. Target 20 ticks.",
                                self.root)
        self.now = datetime.now().replace(hour=21)
        result = self.tick()
        self.assertEqual(result["tested"], 1)
        self.assertEqual(result["promising"][0]["url"], "https://example.test/1")
        self.assertEqual(result["promising"][0]["rules"]["entry"]["conditions"][0]["field"], "close_vs_previous_high")

    def test_competing_worker_cannot_claim_jobs(self):
        night.configure(True, 1, self.root)
        with closing(night.sqlite3.connect(night.Path(self.root, "scout_lock.sqlite3"))) as lock:
            lock.execute("BEGIN IMMEDIATE")
            self.tick()
        self.search.assert_not_called()


class Worker(TestCase):
    def test_generated_worker_runs_on_synthetic_history_only(self):
        run = scout_worker._worker
        def fixture(code, payload, timeout):
            fixture_code = ("from tests.test_futures_scout_test import days\n"
                            "scout_test.history.load = lambda *args: (days(), [])\n")
            return run(code.replace("result = scout_test.evaluate", fixture_code + "result = scout_test.evaluate"),
                       payload, timeout)
        with patch.object(scout_worker, "_worker", side_effect=fixture), TemporaryDirectory() as root:
            result = scout_worker.evaluate(card(), attempts=3, directory=root)
        self.assertFalse(result["evidence"]["routing"])
        self.assertEqual(result["evidence"]["simulated_year"]["paths"], 500)

    def test_generated_strategy_has_no_source_prose(self):
        proposal = card()
        proposal["source_title"] = "untrusted public text"
        with patch.object(scout_worker, "_worker", return_value={}) as run:
            scout_worker.evaluate(proposal, attempts=2, directory=".")
        script = run.call_args.args[0]
        self.assertNotIn(proposal["source_title"], script)
        compile(script, "synthetic.py", "exec")

    def test_isolated_python_supports_unicode(self):
        result = scout_worker._worker("import json, sys; print(json.dumps(json.load(sys.stdin)))", {"title": "Δ"}, 15)
        self.assertEqual(result, {"title": "Δ"})
