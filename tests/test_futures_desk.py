from contextlib import closing
from datetime import date, timedelta
import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from tests.test_futures_setups import context, session
from trading_research.futures import desk, evidence, history, lab, setups


def market(days=70):
    """A made-up history. The fifth day is a half day, and the ninth follows a contract change."""
    bars = [session(n, 210 if n == 4 else 390) for n in range(days)]
    contexts = [context(b, random.Random(n)) for n, b in enumerate(bars)]
    contexts[8] = contexts[8]._replace(jump=None, prior_high=None, prior_low=None, prior_close=None, night_high=None, night_low=None)
    return [history.Day(date(2020, 1, 1) + timedelta(days=n), b, 0) for n, b in enumerate(bars)], contexts


class DeskTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        patched = patch.object(setups, "market", return_value=market())
        patched.start()
        cls.addClassCleanup(patched.stop)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "desk.sqlite3"

    def play(self, minutes, **bots):
        for key in setups.SETUPS:
            if key != "odds":
                desk.bot(key, bots.get(key, False), self.path)
        while minutes > 0:
            out = desk.step(min(minutes, 390), self.path)
            minutes -= 390
        return out

    def test_a_lone_bot_trades_exactly_like_the_test_engine(self):
        for key in ("pullback", "sweep"):
            with self.subTest(key), patch.object(desk, "DAILY_LOSS", 10 ** 9), patch.object(desk, "RULES", self.endless):
                desk.reset(self.path)
                out = self.play(390 * 8, **{key: True})
                self.assertGreater(out["trade_count"], 3)
                expected = []
                with closing(desk._connect(self.path)) as db:
                    for number in range(1, out["day"] + 1):
                        _, bars, c = desk._day(db, dict(account=out["account"], session=number))
                        hit = setups.find(key, bars, c)
                        if hit and (number < out["day"] or hit.at < out["minute"]):
                            expected.append(lab._run(bars, hit, desk.REWARD)["net_cents"])
                self.assertEqual([t["net"] for t in reversed(out["trades"])], [n for n in expected if n])

    @staticmethod
    def endless():
        from dataclasses import replace
        return replace(desk.prop.PRESETS["lucid"], max_loss=10 ** 9, target=10 ** 9)

    def test_only_one_position_at_a_time_and_refusals_are_logged(self):
        with patch.object(desk, "RULES", self.endless):
            out = self.play(390 * 12, **{k: True for k in setups.SETUPS if k != "odds"})
        self.assertGreater(out["blocked_count"], 0)
        spans = sorted((t["session"], t["opened"], t["closed"]) for t in out["trades"])
        for (day, _, closed), (later, opened, _) in zip(spans, spans[1:]):
            self.assertTrue(later > day or opened >= closed)
        self.assertEqual(out["balance"], sum(t["net"] for t in out["trades"]))
        self.assertTrue(all(t["risk"] <= lab.RISK and t["size"] <= lab.MOST for t in out["trades"]))
        for day in {t["session"] for t in out["trades"]}:
            before_last = [t["net"] for t in sorted(out["trades"], key=lambda t: t["opened"]) if t["session"] == day][:-1]
            self.assertGreater(sum(before_last), -desk.DAILY_LOSS)

    def test_stop_everything_always_closes_the_open_trade(self):
        desk.bot("pullback", True, self.path)
        for _ in range(4000):
            out = desk.step(1, self.path)
            if out["position"] or out["status"] != "trading":
                break
        self.assertTrue(out["position"])
        shown = out["position"]["open_net"]
        stopped = desk.stop(self.path)
        self.assertIsNone(stopped["position"])
        self.assertIsNone(stopped["order"])
        self.assertEqual(stopped["trades"][0]["net"], shown)
        count = stopped["trade_count"]
        self.assertEqual(desk.step(390, self.path)["trade_count"], count)
        self.assertFalse(desk.resume(self.path)["stopped"])

    def test_steps_do_not_depend_on_their_size_and_a_new_account_starts_clean(self):
        one = desk.step(300, self.path)
        other = self.path.with_name("other.sqlite3")
        for _ in range(30):
            two = desk.step(10, other)
        self.assertEqual(one, two)
        fresh = desk.reset(self.path)
        self.assertEqual((fresh["account"], fresh["trade_count"], fresh["balance"], fresh["day"]), (2, 0, 0, 1))

    def test_an_old_day_comes_back_as_it_was_played(self):
        with patch.object(desk, "RULES", self.endless):
            desk.reset(self.path)
            played = {}
            for _ in range(5):
                out = self.play(389, pullback=True, opening=True)
                played[out["day"]] = out["bars"], out["levels"]
                desk.step(1, self.path)
            now = desk.step(200, self.path)
            for number, (bars, levels) in played.items():
                old = desk.day(number, self.path)
                self.assertEqual((old["bars"][:len(bars)], old["levels"]), (bars, levels))
                if number < now["day"]:
                    self.assertIn(len(old["bars"]), (210, 390))
                trades = [t for t in now["trades"] if t["day"] == number]
                self.assertEqual({s["opened"] for s in old["setups"]}, {t["opened"] for t in trades})
                for t in trades:
                    s = next(s for s in old["setups"] if s["opened"] == t["opened"])
                    if t["reason"] == "Target":
                        self.assertEqual(s["target_at"] - t["side"] * desk._side_cost(), t["exit"])
            self.assertEqual(desk.day(now["day"], self.path)["bars"], now["bars"])  # nothing past the current minute
            for bad in (0, now["day"] + 1, True, "1"):
                with self.assertRaises(ValueError):
                    desk.day(bad, self.path)
        self.assertGreater(now["trade_count"], 2)

    def test_days_come_from_the_history_and_an_old_made_up_account_ends(self):
        days, _ = setups.market()
        now = desk.step(1, self.path)
        real = next(d for d in days if d.date.isoformat() == now["date"])
        self.assertEqual(now["bars"], desk._rows(real.bars[:1]))
        with closing(desk._connect(self.path)) as db, db:
            db.execute("UPDATE state SET value=?", (json.dumps(dict(account=5, past=[], bots={"sweep": True})),))
        fresh = desk.state(self.path)
        self.assertEqual((fresh["account"], fresh["day"], fresh["trade_count"], [b["key"] for b in fresh["bots"]]), (6, 1, 0, ["sweep"]))
        with patch.object(setups, "market", side_effect=ValueError("archive incomplete")), self.assertRaisesRegex(ValueError, "price history"):
            desk.state(self.path.with_name("none.sqlite3"))

    def test_bad_input_is_refused(self):
        for bad in (0, 391, True, 1.5, "1"):
            with self.assertRaises(ValueError):
                desk.step(bad, self.path)
        for key, on in (("odds", True), ("nope", True), ("sweep", 1)):
            with self.assertRaises(ValueError):
                desk.bot(key, on, self.path)


class ReviewTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        bars = [session(n, 200) for n in range(20)]
        days = [history.Day(date(2020, 1, 1) + timedelta(days=n), b, 0) for n, b in enumerate(bars)]
        market = patch.object(setups, "market", return_value=(days, [context(b, random.Random(n)) for n, b in enumerate(bars)]))
        market.start()
        self.addCleanup(market.stop)

    def test_the_outcome_stays_hidden_until_the_mark_is_saved(self):
        card = evidence.next_review("sweep", self.folder, random.Random(1))
        self.assertEqual(len(card["bars"]), card["at"] + 1)
        self.assertNotIn("opened", card)
        full = evidence.mark_review(card["id"], "correct", self.folder)
        self.assertEqual(len(full["bars"]), 200)
        self.assertEqual(full["bars"][:card["at"] + 1], card["bars"])
        self.assertEqual(full["counts"]["correct"], 1)
        evidence.mark_review(card["id"], "wrong", self.folder)
        self.assertEqual(evidence.mark_review(card["id"], "wrong", self.folder)["counts"], dict(correct=1, wrong=0, unsure=0))
        seen = set()
        with self.assertRaises(ValueError):
            for n in range(60):
                nxt = evidence.next_review("sweep", self.folder, random.Random(n))
                self.assertNotIn(nxt["id"], seen | {card["id"]})
                seen.add(nxt["id"])
                evidence.mark_review(nxt["id"], "unsure", self.folder)

    def test_bad_marks_are_refused(self):
        for day, mark in (("2020-01-01:sweep", "good"), ("2031-01-01:sweep", "correct"), ("x", "correct"), ("2020-01-01:nope", "correct")):
            with self.assertRaises(ValueError):
                evidence.mark_review(day, mark, self.folder)
        with self.assertRaises(ValueError):
            evidence.next_review("odds", self.folder)

    def test_an_empty_folder_reads_as_no_results(self):
        self.assertFalse(evidence.search(self.folder)["ready"])
        with self.assertRaises(ValueError):
            evidence.weekly(self.folder)


if __name__ == "__main__":
    unittest.main()
