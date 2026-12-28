from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import random
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from tests.test_futures_setups import context, session
from trading_research.futures import history, lab, overnight, setups
from trading_research.futures.replay import Bar
from trading_research.futures.risk import run_session


def market(count=90):
    days, contexts = [], []
    for n in range(count):
        bars = session(n, 120)
        days.append(history.Day(date(2020, 1, 1) + timedelta(days=n), bars, 0))
        contexts.append(context(bars, random.Random(n)))
    return days, contexts


def entry(key):
    return next(e for e in lab.entries() if e["key"] == key)


class LabTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.days, cls.contexts = market()

    def test_every_setup_is_known_twice_plus_the_finalists_and_all_are_retired(self):
        self.assertEqual(lab.listed(), [])
        listed = lab.entries()
        self.assertEqual(len(listed), 2 * len(setups.SETUPS) + 3)
        self.assertEqual(len({e["key"] for e in listed}), len(listed))

    def test_skipping_earlier_bars_does_not_change_a_trade(self):
        checked = 0
        for day, c in zip(self.days[:40], self.contexts):
            hit = setups.find("sweep", day.bars, c)
            if hit:
                targets = [0] * len(day.bars)
                targets[hit.at] = hit.side
                full = run_session(day.bars, targets, stop_ticks=hit.stop_ticks, reward_r=1.0, risk_cents=lab.RISK,
                                   capital_cents=lab.CAPITAL, max_contracts=lab.MOST, max_hold=len(day.bars), **lab.COSTS)
                self.assertEqual(lab._run(day.bars, hit, 1.0), full)
                checked += 1
        self.assertGreater(checked, 5)

    def test_random_market_measures_cleanly_and_does_not_pass(self):
        row = lab.measure(entry("sweep-1"), self.days, self.contexts)
        self.assertEqual(sum(row["nets"]), row["net"])
        self.assertEqual(sum(y[1] for y in row["years"]), row["trades"])
        self.assertEqual(len(row["nearby"]), len(lab.NEARBY))
        checks = lab.judge(row, 3000)
        self.assertEqual([c["name"] for c in checks], list(lab.CHECKS))
        self.assertFalse(checks[0]["passed"])
        json.dumps(row, allow_nan=False)
        self.assertEqual((len(row["log"]), sum(t[4] for t in row["log"])), (row["trades"], row["net"]))
        self.assertEqual(len(row["evals"]), 18)
        self.assertLessEqual({outcome for outcome, _ in row["evals"]}, {"passed", "failed", "open"})

    def test_nothing_wins_on_a_coin_flip_market(self):
        """If a setup, its context or the trade engine saw the future, this would show a profit."""
        nets = []
        for seed in range(60):
            rng, price, bars = random.Random(seed), 80_000, []
            for i in range(390):
                path = [price]
                for _ in range(20):
                    path.append(path[-1] + rng.choice((-4, 4)))
                price = path[-1]
                bars.append(Bar(datetime(2024, 1, 2, 14, 30, tzinfo=timezone.utc) + timedelta(minutes=i), "MNQH24",
                                path[0], max(path), min(path), price))
            jump, reach = rng.choice((-160, 160)), lambda: rng.randint(20, 300)
            c = setups.Context(700, 390, jump, 50, 80_000 + reach(), 80_000 - reach(), 80_000 - jump, 80_000 + reach(), 80_000 - reach())
            day = history.Day(date(2024, 1, 2), tuple(bars), 0)
            for e in lab.entries():
                hit = lab._find(e, day, c, {})
                if hit:
                    nets.append(lab._run(day.bars, hit, e["reward"])["net_cents"])
        self.assertGreater(len(nets), 1000)
        self.assertLess(sum(nets), 0)

    def test_finalists_run(self):
        self.assertIn("net", lab.measure(entry("finalist-1"), self.days[:65], self.contexts[:65]))

    def test_odds_model_never_learns_from_its_own_day_or_later(self):
        with patch.object(lab, "FIRST_TRAIN", 60), patch.object(lab, "RETRAIN", 10):
            full = lab.models(self.days, self.contexts, 1.0)
            cut = lab.models(self.days[:75], self.contexts[:75], 1.0)
            self.assertIsNone(full[59])
            self.assertIsNotNone(full[74])
            row = lab.features(self.days[80].bars, self.contexts[80], 1, 50)
            for a, b in zip(full[:75], cut):
                self.assertEqual(a and a(row), b and b(row))

    def test_random_entries_beat_nothing_when_the_setup_is_much_better(self):
        rows = lab._measure(entry("sweep-1"), self.days, self.contexts, {}, None)
        control = lab._random_entries(rows, self.days, self.contexts, 1.0, 1)
        self.assertEqual(control, sorted(control))
        self.assertEqual(control, lab._random_entries(rows, self.days, self.contexts, 1.0, 1))


class ApprovalTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        prints = patch.object(history, "fingerprint", return_value="made up")
        prints.start()
        self.addCleanup(prints.stop)
        ideas = patch.object(lab, "listed", lab.entries)
        ideas.start()
        self.addCleanup(ideas.stop)
        self.started = []

    def test_nothing_starts_without_the_exact_plan(self):
        shown = lab.status(self.folder)
        self.assertEqual((shown["state"], shown["done"]), ("waiting", 0))
        self.assertFalse((self.folder / "lab.sqlite3").exists())
        with self.assertRaises(ValueError):
            lab.approve("0" * 64, self.folder, self.started.append)
        self.assertEqual(self.started, [])
        self.assertEqual(lab.approve(shown["id"], self.folder, self.started.append)["state"], "running")
        lab.approve(shown["id"], self.folder, self.started.append)
        self.assertEqual(self.started, [shown["id"]])
        self.assertEqual(lab.stop(self.folder)["state"], "stopped")

    def test_an_empty_plan_cannot_be_approved(self):
        with patch.object(lab, "listed", list):
            shown = lab.status(self.folder)
            self.assertEqual((shown["state"], shown["total"]), ("empty", 0))
            for approve in (lab.approve, overnight.authorize):
                with self.assertRaisesRegex(ValueError, "no ideas"):
                    approve(shown["id"], self.folder, self.started.append)
        self.assertEqual(self.started, [])
        self.assertFalse((self.folder / "lab.sqlite3").exists())

    def test_a_changed_plan_needs_a_new_approval(self):
        first = lab.status(self.folder)["id"]
        with patch.object(lab, "RISK", 31_000):
            self.assertNotEqual(lab.status(self.folder)["id"], first)

    def test_tries_under_an_older_plan_still_count(self):
        with patch.object(lab, "RISK", 31_000):
            old = lab.status(self.folder)
            lab.approve(old["id"], self.folder, self.started.append)
        with closing(lab._connect(self.folder)) as db, db:
            db.execute("INSERT INTO results VALUES (?,?,?)", (old["id"], "gap_go-1", "{}"))
        self.assertEqual(lab.status(self.folder)["prior"], old["prior"] + 1)
        with patch.object(lab, "RISK", 31_000):  # its own results must not change its own fingerprint
            self.assertEqual(lab.plan(self.folder)[0], old["id"])

    def test_the_luck_bar_stays_where_it_was_fixed(self):
        """A yearly Sharpe of about 1.85 with 2,942 tries over 1,989 days. Do not lower it."""
        def sure(yearly):
            nets = [1000, -1000] * 994 + [0]
            shift = yearly / 252 ** .5 * 1000
            nets = [n + shift for n in nets]
            return lab._dsr(nets, lab._sharpe(nets), lab._noise(len(nets)), attempted=2942)
        self.assertLess(sure(1.80), .95)
        self.assertGreater(sure(1.90), .95)

    def test_one_broken_idea_does_not_stop_the_rest(self):
        def job(args):
            if args[0]["key"] == "gap_go-1":
                raise ZeroDivisionError
            return dict(key=args[0]["key"], net=0, trades=0, wins=0, sharpe=None)
        run = lab.status(self.folder)["id"]
        lab.approve(run, self.folder, self.started.append)
        with patch("concurrent.futures.ProcessPoolExecutor", ThreadPoolExecutor), patch.object(lab, "_job", job):
            lab.work(run, self.folder)
        shown = lab.status(self.folder)
        self.assertEqual((shown["state"], shown["done"]), ("stopped", shown["total"] - 1))
        self.assertIn("gap_go-1 could not be tested", shown["error"])

    def test_results_cannot_be_rewritten_and_verdicts_wait_for_the_full_list(self):
        run = lab.status(self.folder)["id"]
        lab.approve(run, self.folder, self.started.append)
        days, contexts = market(65)
        row = lab.measure(entry("gap_go-1"), days, contexts)
        with closing(lab._connect(self.folder)) as db, db:
            db.execute("INSERT INTO results VALUES (?,?,?)", (run, row["key"], json.dumps(row)))
            for text in ("UPDATE results SET report=''", "DELETE FROM results", "DELETE FROM plans", "UPDATE plans SET plan=''"):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(text)
        shown = next(i for i in lab.status(self.folder)["ideas"] if i["key"] == "gap_go-1")
        self.assertNotIn("passed", shown)
        with self.assertRaises(ValueError):
            lab.report("gap_go-1", self.folder)
        with closing(lab._connect(self.folder)) as db, db:
            for e in lab.entries():
                db.execute("INSERT OR IGNORE INTO results VALUES (?,?,?)", (run, e["key"], json.dumps(row | {"key": e["key"]})))
        self.assertEqual(lab.status(self.folder)["state"], "finished")
        report = lab.report("gap_go-1", self.folder)
        self.assertEqual(len(report["checks"]), len(lab.CHECKS))
        self.assertNotIn("nets", report)


if __name__ == "__main__":
    unittest.main()
