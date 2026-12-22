from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import random
import sqlite3
import tempfile
import unittest
from unittest import mock

from trading_research.futures import history, ideas, study
from trading_research.futures.replay import Bar

SMALL = dict(WARMUP=3, TRAIN=20, TEST=5, PURGE=1)
NOTE = "Moves that persist as orders are worked through the session may continue in the same direction."


def make_day(day, seed, bars=120):
    rng = random.Random(seed)
    start = datetime(day.year, day.month, day.day, 14, 30, tzinfo=timezone.utc)
    price, rows = 40_000, []
    for i in range(bars):
        close = max(100, price + rng.randint(-40, 40))
        rows.append(Bar(start + timedelta(minutes=i), "MNQH17", price, max(price, close) + rng.randint(0, 10),
                        min(price, close) - rng.randint(0, 10), close))
        price = close
    return history.Day(day, tuple(rows), 0)


def make_days(count, seed=1, first=date(2020, 1, 1)):
    out, day = [], first
    while len(out) < count:
        if day.weekday() < 5:
            out.append(make_day(day, seed * 100_000 + len(out)))
        day += timedelta(days=1)
    return out


def patched(**extra):
    stack = mock.patch.multiple(study, **SMALL, **extra)
    return stack


class StudyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        p = patched()
        p.start()
        self.addCleanup(p.stop)
        self.ideas = ideas.merge()

    def test_units_and_trades_are_causal(self):
        days = make_days(30)
        changed = days[:25] + [make_day(days[25].date, 999_999, 120)] + days[26:]
        a, b = study.units(days), study.units(changed)
        self.assertEqual(len(a), 27)
        self.assertEqual(a[:22], b[:22])
        self.assertNotEqual(a[22:], b[22:])
        a, b = study.contexts(days), study.contexts(changed)
        self.assertEqual(a[:22], b[:22])
        self.assertNotEqual(a[23], b[23])
        idea = self.ideas[0]
        for i in range(22):
            self.assertEqual(study.trade(days[3 + i], idea, a[i]), study.trade(changed[3 + i], idea, b[i]))

    def test_context_ignores_contract_changes(self):
        days = make_days(6)
        moved = history.Day(days[4].date, tuple(replace(b, symbol="MNQM17", open_ticks=b.open_ticks + 9000,
                            high_ticks=b.high_ticks + 9000, low_ticks=b.low_ticks + 9000,
                            close_ticks=b.close_ticks + 9000) for b in days[4].bars), 0)
        before, rolled, after = study.contexts(days[:4] + [moved, days[5]])
        self.assertEqual(before.jump, days[3].bars[0].open_ticks - days[2].bars[-1].close_ticks)
        self.assertIsNone(rolled.jump)
        self.assertLess(abs(after.drift), 9000)

    def test_costs_are_per_market_and_lessons_stay_coarse(self):
        self.assertEqual(set(study.COSTS), set(history.SOURCES))
        fill = dict(symbol="MGCG17", quantity=1, fee_cents=130)
        self.assertEqual(study._costs({"fills": [fill, dict(fill, quantity=-1)]}), 2 * (130 + 200))
        won, lost = dict(net_cents=5, fills=[fill]), dict(net_cents=-5, fills=[fill])
        self.assertEqual(study._outcome([won] * 9), "too few trades")
        self.assertEqual(study._outcome([won] * 100), "made money after costs")
        self.assertEqual(study._outcome([lost] * 100), "made money before costs only")
        self.assertEqual(study._outcome([dict(lost, net_cents=-900)] * 100), "lost money before costs")

    def test_protected_and_unordered_days_are_refused(self):
        days = make_days(40)
        late = days[:-1] + [make_day(history.PROTECTED, 5)]
        with self.assertRaises(ValueError):
            study.evaluate("MNQ", late, self.ideas, attempted=len(self.ideas))
        with self.assertRaises(ValueError):
            study.evaluate("MNQ", days[:20] + days[:20], self.ideas, attempted=len(self.ideas))

    def test_report_reconciles_stress_and_random_walk_is_rejected(self):
        report = study.evaluate("MNQ", make_days(60), self.ideas, attempted=500)
        u = report["unseen"]
        self.assertGreater(u["trades"], 0)
        self.assertLess(u["stressed_net_cents"], u["net_cents"])
        self.assertEqual(sum(y["net_cents"] for y in u["by_year"].values()), u["net_cents"])
        self.assertEqual(report["verdict"], "Rejected")
        self.assertIn("Only", report["reasons"][0])
        self.assertEqual((report["synthetic"], report["routing"], report["attempted"]), (False, False, 500))
        self.assertEqual(report["stats"]["selection"]["trial_count"], 500)
        self.assertEqual(len(report["series"]), len(self.ideas))
        self.assertNotIn("trial_scores", report["stats"]["folds"][0])

    def test_unaffordable_trades_are_counted_as_skipped(self):
        with mock.patch.object(study, "RISK", 10):
            u = study.evaluate("MNQ", make_days(60), self.ideas, attempted=len(self.ideas))["unseen"]
        self.assertGreater(u["signals"], 0)
        self.assertEqual((u["trades"], u["skipped"], u["net_cents"]), (0, u["signals"], 0))

    def run_study(self, proposals=None, count=60):
        fake = make_days(count)
        with mock.patch.object(history, "fingerprint", return_value="a" * 64), \
                mock.patch.object(history, "load", return_value=(fake, [(date(2020, 1, 1), "gap")])):
            return study.run("MNQ", proposals=proposals, directory=self.dir)

    def test_attempted_accumulates_and_repeats_return_saved_report(self):
        self.assertEqual(study.tested("MNQ", self.dir / "none"), set())
        self.assertFalse((self.dir / "none").exists())
        first = self.run_study()
        self.assertEqual(first["attempted"], 72)
        with mock.patch.object(study, "evaluate", side_effect=AssertionError):
            self.assertEqual(self.run_study(), first)
        extra = [dict(family="trend", window=5, threshold=0.1, stop=0.1, reward_r=1.0, mode="fixed", rationale=NOTE)]
        second = self.run_study(extra)
        self.assertNotEqual(second["id"], first["id"])
        self.assertEqual(second["attempted"], 73)
        self.assertIn("trend-w5-t0.1-s0.1-r1-fixed", study.tested("MNQ", self.dir))
        self.assertEqual(study.lessons("MNQ", self.dir), second["outcomes"])
        self.assertEqual(self.run_study(), second)  # earlier ideas always stay in the pool
        self.assertEqual(first["rejected"], [["2020-01-01", "gap"]])

    def test_trials_are_immutable_and_survive_a_crash(self):
        fake = make_days(60)
        with mock.patch.object(history, "fingerprint", return_value="b" * 64), \
                mock.patch.object(history, "load", return_value=(fake, [])), \
                mock.patch.object(study, "evaluate", side_effect=RuntimeError("crash")):
            with self.assertRaises(RuntimeError):
                study.run("MNQ", directory=self.dir)
        self.assertEqual(len(study.tested("MNQ", self.dir)), 72)
        report = self.run_study()
        self.assertEqual(report["attempted"], 72)
        with closing(sqlite3.connect(self.dir / "studies.sqlite3")) as db:
            for sql in ("UPDATE trials SET label='x'", "DELETE FROM trials",
                        "UPDATE studies SET attempted=1", "DELETE FROM studies"):
                with self.assertRaises(sqlite3.DatabaseError):
                    db.execute(sql)

    def test_ladder_cannot_be_skipped_or_retried(self):
        key = ideas.key(self.ideas[0])
        d = self.dir
        self.assertEqual(study.next_step(d, "MNQ", key), "development")
        with self.assertRaises(ValueError):
            study.record_final(d, "MNQ", key, passed=True, evidence={})
        with self.assertRaises(ValueError):
            study.record_paper(d, "MNQ", key, sessions=99, net_cents=5)

        def save(verdict):
            with closing(study._connect(d)) as db, db:
                db.execute("INSERT INTO studies VALUES (?,?,?,?,?)", ("s" + verdict[:2], "MNQ", "{}", 1,
                           study.encode({"winner_key": key, "verdict": verdict})))

        save("Rejected")
        self.assertEqual(study.next_step(d, "MNQ", key), "rejected")
        with self.assertRaises(ValueError):
            study.record_final(d, "MNQ", key, passed=True, evidence={})
        save("Passed development")
        self.assertEqual(study.next_step(d, "MNQ", key), "final exam")
        with self.assertRaises(ValueError):
            study.record_paper(d, "MNQ", key, sessions=99, net_cents=5)
        study.record_final(d, "MNQ", key, passed=True, evidence={"note": "ok"})
        with self.assertRaises(ValueError):
            study.record_final(d, "MNQ", key, passed=False, evidence={})
        self.assertEqual(study.next_step(d, "MNQ", key), "pretend trading")
        for sessions, net in ((59, 5), (60, 0), (60, -5)):
            with self.assertRaises(ValueError):
                study.record_paper(d, "MNQ", key, sessions=sessions, net_cents=net)
        self.assertEqual(study.next_step(d, "MNQ", key), "pretend trading")
        study.record_paper(d, "MNQ", key, sessions=60, net_cents=1)
        self.assertEqual(study.next_step(d, "MNQ", key), "owner review")
        with self.assertRaises(ValueError):
            study.record_paper(d, "MNQ", key, sessions=70, net_cents=9)

    def test_failed_final_is_final(self):
        key = ideas.key(self.ideas[1])
        with closing(study._connect(self.dir)) as db, db:
            db.execute("INSERT INTO studies VALUES ('p','MNQ','{}',1,?)",
                       (study.encode({"winner_key": key, "verdict": "Passed development"}),))
        study.record_final(self.dir, "MNQ", key, passed=False, evidence={})
        self.assertEqual(study.next_step(self.dir, "MNQ", key), "rejected")
        with self.assertRaises(ValueError):
            study.record_paper(self.dir, "MNQ", key, sessions=90, net_cents=9)


if __name__ == "__main__":
    unittest.main()
