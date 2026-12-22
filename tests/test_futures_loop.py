"""Fake AI replies and fake study reports only."""
from datetime import date, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from trading_research.futures import history, ideas, loop, study

NOTE = "Moves that persist as orders are worked through the session may continue in the same direction."
MONDAY = date(2030, 1, 7)


def idea(**kw):
    return dict(dict(family="trend", window=5, threshold=0.1, stop=0.1, reward_r=1.0, mode="fixed", rationale=NOTE), **kw)


class LoopTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.verdict = "Rejected"
        self.asked = []
        for target, name, new in ((history, "fingerprint", lambda *a: "a" * 64), (history, "load", lambda *a: ([], [])),
                                  (study, "evaluate", self.evaluate)):
            p = patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)

    def evaluate(self, root, days, pool, *, attempted):
        return dict(verdict=self.verdict, reasons=[], winner="w", winner_key="k", attempted=attempted,
                    outcomes={ideas.label(i): "too few trades" for i in pool})

    def ask(self, *rows):
        def reply(text):
            self.asked.append(text)
            return "Here you go:\n" + json.dumps(rows)
        return reply

    def test_one_request_per_market_per_weekday_and_lessons_go_back(self):
        self.assertEqual(loop.status(self.dir / "none")[0]["state"], "searching")
        self.assertFalse((self.dir / "none").exists())
        loop.run(MONDAY - timedelta(days=1), self.dir, self.ask(idea()))
        self.assertEqual(self.asked, [])
        for _ in range(2):
            out = loop.run(MONDAY, self.dir, self.ask(idea()))
        self.assertEqual(len(self.asked), 2)
        self.assertEqual([(r["root"], r["added"], r["result"]["ideas"][0]["outcome"]) for r in out],
                         [("MNQ", 1, "too few trades"), ("MGC", 1, "too few trades")])
        loop.run(MONDAY + timedelta(days=1), self.dir, self.ask(idea(window=15)))
        self.assertIn("trend-w5-t0.1-s0.1-r1-fixed (too few trades)", self.asked[-1])

    def test_bad_repeated_and_extra_ideas_are_dropped(self):
        rows = [idea(), idea(), idea(window=7), "x", ideas.catalogue()[0], idea(window=15), idea(window=30), idea(window=60)]
        seen = {ideas.key(i) for i in ideas.catalogue()}
        chosen, dropped = loop.select(json.dumps(rows), seen, 3)
        self.assertEqual(([i["window"] for i in chosen], dropped), ([5, 15, 30], 5))
        for text in ("no list", "[broken", '{"a": 1}'):
            with self.assertRaises(ValueError):
                loop.select(text, set(), 3)

    def test_interrupted_test_resumes_without_asking_again(self):
        with patch.object(study, "evaluate", side_effect=MemoryError):
            out = loop.run(MONDAY, self.dir, self.ask(idea()))
        self.assertEqual((out[0]["problem"]["text"], out[0]["result"]), ("MemoryError", None))
        out = loop.run(MONDAY, self.dir, self.ask(idea(window=60)))
        self.assertEqual(len(self.asked), 2)
        self.assertIsNone(out[0]["problem"])
        self.assertEqual(out[0]["result"]["ideas"][0]["label"], "trend-w5-t0.1-s0.1-r1-fixed")

    def test_failed_request_is_reported_and_can_retry(self):
        def broken(text):
            raise RuntimeError("sign in")
        out = loop.run(MONDAY, self.dir, broken)
        self.assertEqual((out[0]["problem"]["text"], out[0]["day"]), ("sign in", None))
        self.assertEqual(loop.run(MONDAY, self.dir, self.ask(idea()))[0]["added"], 1)

    def test_pauses_at_limit_and_after_a_pass(self):
        with patch.object(loop, "LIMIT", 2):
            loop.run(MONDAY, self.dir, self.ask(idea(), idea(window=15), idea(window=30)))
            self.assertIn("at most 2 ideas", self.asked[0])
            out = loop.run(MONDAY + timedelta(days=1), self.dir, self.ask(idea(window=60)))
        self.assertEqual((out[0]["state"], out[0]["added"], len(self.asked)), ("limit", 2, 2))
        self.verdict = "Passed development"
        loop.run(MONDAY + timedelta(days=2), self.dir, self.ask(idea(window=60)))
        out = loop.run(MONDAY + timedelta(days=3), self.dir, self.ask(idea(stop=0.3)))
        self.assertEqual((out[0]["state"], len(self.asked)), ("passed", 4))
