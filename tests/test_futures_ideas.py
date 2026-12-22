import json
import time
import unittest
from datetime import datetime, timedelta, timezone

from trading_research.futures import ideas
from trading_research.futures.replay import Bar

T0 = datetime(2000, 1, 3, 14, 30, tzinfo=timezone.utc)
GOOD = "Persistent order flow tends to continue while liquidity is thin during the session."


def idea(**kw):
    base = {"family": "trend", "window": 5, "threshold": 0.1, "stop": 0.1, "reward_r": 1.5,
            "mode": "fixed", "rationale": GOOD}
    base.update(kw)
    return base


def bars(closes, spread=0):
    return [Bar(T0 + timedelta(minutes=i), "X", c, c + spread, c - spread, c) for i, c in enumerate(closes)]


def first(sig):
    return next(((i, s) for i, s in enumerate(sig) if s), None)


class CheckTests(unittest.TestCase):
    def test_valid_normalized(self):
        out = ideas.check(idea(threshold=0.1, rationale="  " + GOOD + "  "))
        self.assertEqual(out["rationale"], GOOD)
        self.assertIsInstance(out["stop"], float)

    def test_strict_schema(self):
        bad = [idea(family="x"), idea(mode="x"), idea(window=7), idea(window=True), idea(window=5.0),
               idea(threshold=0.07), idea(threshold="0.1"), idea(stop=True), idea(reward_r=True),
               idea(reward_r=float("nan")), idea(threshold=0.0), idea(family="reversal", threshold=0.0),
               idea(rationale=5), idea(rationale="short"), idea(rationale="x" * 501), [], None]
        for b in bad:
            with self.assertRaises(ValueError, msg=str(b)):
                ideas.check(b)
        extra = idea()
        extra["x"] = 1
        missing = idea()
        del missing["mode"]
        for b in (extra, missing):
            with self.assertRaises(ValueError):
                ideas.check(b)
        ideas.check(idea(family="breakout", threshold=0))

    def test_rationale_rejections(self):
        for text in ("Follows the pattern seen in 2008 quite well.", "Worked in the 1999 session as well.",
                     "Like the '08 move, momentum persists longer.", "Fine after March 5 reports come out.",
                     "Try the 3rd of June style opening drive.", "Dates like 2020-03-16 are bad here.",
                     "On 3/16 the open drove higher all day.", "The COVID selloff style drive continues.",
                     "Remember the Flash Crash style reversals.", "Silicon Valley Bank type panic fades.",
                     "SVB style gaps tend to fill later on.", "Black Monday style liquidations persist.",
                     "Volmageddon type spikes do revert.", "Pandemic liquidity events create trends.",
                     "Brexit style gaps often get faded.", "Election day volatility mean reverts fast.",
                     "A bubble burst creates one way trend.", "After a crisis, drift continues strongly.",
                     "Lockdown era momentum persisted all day.", "In a war, trends extend for hours.",
                     "Prices of ２０２０ style regimes repeat."):
            with self.assertRaises(ValueError, msg=text):
                ideas.check(idea(rationale=text))

    def test_rationale_acceptances(self):
        for text in ("Buyers may keep pushing price forward when liquidity is thin early on.",
                     "Moves toward the highs often attract late momentum buyers each session.",
                     "A warning sign is a stall, so reversals can appear after stretched moves.",
                     "A 2x larger opening range tends to be followed by wider swings later.",
                     "The Fed and FOMC are generic words, so rate news can move prices intraday.",
                     "Orders march in one direction while the book is thin, then flows fade."):
            ideas.check(idea(rationale=text))


class KeyTests(unittest.TestCase):
    def test_key_ignores_rationale_and_int_float(self):
        a = ideas.check(idea())
        b = ideas.check(idea(rationale="A completely different wording of the same kind of cause."))
        self.assertEqual(ideas.key(a), ideas.key(b))
        self.assertEqual(ideas.key(idea(reward_r=2)), ideas.key(idea(reward_r=2.0)))
        self.assertNotEqual(ideas.key(a), ideas.key(idea(window=15)))
        self.assertEqual(len(ideas.key(a)), 64)

    def test_catalogue(self):
        cat = ideas.catalogue()
        self.assertEqual(len(cat), 72)
        self.assertEqual(len({ideas.key(i) for i in cat}), 72)
        self.assertEqual(len({ideas.label(i) for i in cat}), 72)
        self.assertEqual(ideas.label(cat[0]), "trend-w15-t0.15-s0.1-r1.5-fixed")

    def test_neighbors(self):
        for one in ideas.catalogue() + [ideas.check(idea(threshold=0.05, bigger_trend="with"))]:
            near = ideas.neighbors(one)
            self.assertGreaterEqual(len(near), 4)
            for o in near:
                self.assertEqual(sum(o[f] != one[f] for f in ideas.RULE_FIELDS), 1)
                self.assertEqual(o["bigger_trend"], one["bigger_trend"])

    def test_filters_extend_without_renaming_old_ideas(self):
        old = idea()
        self.assertEqual(ideas.key(ideas.check(old)), ideas.key(old))
        self.assertEqual(ideas.label(ideas.check(old)), "trend-w5-t0.1-s0.1-r1.5-fixed")
        new = ideas.check(idea(time_of_day="morning"))
        self.assertNotEqual(ideas.key(new), ideas.key(old))
        self.assertEqual(ideas.label(new), "trend-w5-t0.1-s0.1-r1.5-fixed-time_of_day:morning")
        for bad in ("night", True, None, ["any"]):
            with self.assertRaises(ValueError):
                ideas.check(idea(time_of_day=bad))


class SignalTests(unittest.TestCase):
    def test_causal_every_family(self):
        import random
        rng = random.Random(1)
        closes = [1000]
        for _ in range(199):
            closes.append(closes[-1] + rng.randint(-9, 9))
        base = bars(closes, 2)
        for fam in ideas.FAMILIES:
            for w in ideas.WINDOWS:
                for t in (0.05, 0.15, 0.4):
                    r = idea(family=fam, window=w, threshold=t)
                    full = ideas.signals(r, base, 100)
                    for cut in (70, 120, 170):
                        # same length: tail edits stay out of earlier bars, so earlier signals must match
                        alt = base[:cut] + bars([5000 + 37 * j for j in range(len(base) - cut)], 5)
                        got = ideas.signals(r, alt, 100)
                        k = min(cut, len(base) - 30)
                        self.assertEqual(got[:k], full[:k], (fam, w, t, cut))

    def test_trend_edges(self):
        closes = [100] * 5 + [100, 100, 109, 110, 111] + [100] * 60
        r = idea(window=5, threshold=0.1)
        self.assertEqual(first(ideas.signals(r, bars(closes), 100)), (8, 1))
        down = [100] * 5 + [100, 100, 91, 90, 89] + [100] * 60
        self.assertEqual(first(ideas.signals(r, bars(down), 100)), (8, -1))

    def test_trend_just_below(self):
        closes = [100] * 5 + [100, 100, 109] + [100] * 62
        self.assertIsNone(first(ideas.signals(idea(window=5, threshold=0.1), bars(closes), 100)))

    def test_time_of_day_and_direction_filters(self):
        closes = [100] * 50 + [120] * 340
        run = lambda allowed=(1, -1), **kw: first(ideas.signals(idea(**kw), bars(closes), 100, allowed))
        self.assertEqual(run(), (50, 1))
        self.assertIsNone(run(allowed=(-1,)))
        self.assertIsNone(run(allowed=()))
        self.assertIsNone(run(time_of_day="midday"))
        self.assertEqual(run(family="breakout", window=15, time_of_day="midday"), (120, 1))
        self.assertEqual(run(family="breakout", window=15, time_of_day="afternoon"), (240, 1))
        closes = [100] * 200 + [90] * 190
        self.assertEqual(run(family="reversal", time_of_day="midday"), (200, 1))

    def test_sides(self):
        at = dict(unit=100, jump=20, drift=-5, calm=True)
        for kw, want in (({}, (1, -1)), (dict(overnight_jump="with"), (1,)), (dict(overnight_jump="against"), (-1,)),
                         (dict(bigger_trend="with"), (-1,)), (dict(overnight_jump="with", bigger_trend="with"), ()),
                         (dict(yesterday="calm"), (1, -1)), (dict(yesterday="wild"), ())):
            self.assertEqual(ideas.sides(ideas.check(idea(**kw)), **at), want, kw)
        for jump in (None, 9, 0):
            self.assertEqual(ideas.sides(idea(overnight_jump="with"), **dict(at, jump=jump)), ())

    def test_float_unit_exact(self):
        closes = [100] * 5 + [100, 100, 103] + [100] * 62
        self.assertEqual(first(ideas.signals(idea(window=5, threshold=0.1), bars(closes), 30)), (7, 1))

    def test_breakout_edges(self):
        opening = bars([100] * 15, 5)  # high 105, low 95
        at = opening + bars([115] + [100] * 80)  # 115 = 105 + 10: strict greater needed, threshold 0.1*100
        r = idea(family="breakout", window=15, threshold=0.1)
        self.assertIsNone(first(ideas.signals(r, at, 100)))
        above = opening + bars([116] + [100] * 80)
        self.assertEqual(first(ideas.signals(r, above, 100)), (15, 1))
        below = opening + bars([84] + [100] * 80)
        self.assertEqual(first(ideas.signals(r, below, 100)), (15, -1))
        zero = idea(family="breakout", window=15, threshold=0.0)
        self.assertIsNone(first(ideas.signals(zero, opening + bars([105] + [100] * 80), 100)))
        self.assertEqual(first(ideas.signals(zero, opening + bars([106] + [100] * 80), 100)), (15, 1))

    def test_reversal_edges(self):
        r = idea(family="reversal", window=5, threshold=0.1)
        up = bars([100] * 5 + [110] + [100] * 70)  # distance 10 -> sell
        self.assertEqual(first(ideas.signals(r, up, 100)), (5, -1))
        short = bars([100] * 5 + [109] + [100] * 70)
        self.assertIsNone(first(ideas.signals(r, short, 100)))
        down = bars([100] * 5 + [90] + [100] * 70)
        self.assertEqual(first(ideas.signals(r, down, 100)), (5, 1))

    def test_rolling_mean(self):
        # window mean moves: closes 100,100,100,100,120 then 120: mean of last5 before bar6 = 104
        r = idea(family="reversal", window=5, threshold=0.15)
        closes = [100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 115] + [115] * 70
        out = ideas.signals(r, bars(closes), 100)
        self.assertEqual(first(out), (14, -1))

    def test_last_30_cutoff_and_first_only(self):
        n = 100
        closes = [100] * n
        r = idea(window=5, threshold=0.1)
        late = closes[:]
        late[n - 31] = 150
        self.assertEqual(first(ideas.signals(r, bars(late), 100)), (n - 31, 1))
        late = closes[:]
        late[n - 30] = 150
        self.assertIsNone(first(ideas.signals(r, bars(late), 100)))
        many = [100] * 5 + [150] * 60 + [100] * 35
        self.assertEqual(sum(1 for s in ideas.signals(r, bars(many), 100) if s), 1)
        self.assertEqual(ideas.signals(r, bars([100] * 20), 100), [0] * 20)

    def test_unit_validation(self):
        for u in (0, -1, float("nan"), float("inf"), True, "5", None):
            with self.assertRaises(ValueError):
                ideas.signals(idea(), bars([100] * 80), u)

    def test_speed(self):
        closes = [1000 + (i % 7) for i in range(390)]
        b = bars(closes, 1)
        for fam in ideas.FAMILIES:
            r = idea(family=fam, window=60, threshold=0.4)
            start = time.perf_counter()
            for _ in range(200):
                ideas.signals(r, b, 10000)
            self.assertLess((time.perf_counter() - start) / 200, 0.002)


class MergePromptTests(unittest.TestCase):
    def test_merge(self):
        self.assertEqual(len(ideas.merge()), 72)
        new = idea(window=60, threshold=0.4, stop=0.3)
        out = ideas.merge([new, dict(new, rationale="A different wording that keeps the same rule.")])
        self.assertEqual(len(out), 73)
        self.assertEqual(len(ideas.merge(json.dumps([new]))), 73)
        dup = ideas.catalogue()[0]
        self.assertEqual(len(ideas.merge([dup])), 72)

    def test_merge_limits_and_bad_json(self):
        many = [idea(window=w, threshold=t) for w in (5, 15, 30, 60) for t in (0.1, 0.15, 0.2)]
        self.assertEqual(len(many), 12)
        ideas.merge(many)
        with self.assertRaises(ValueError):
            ideas.merge(many + [idea(stop=0.3)])
        with self.assertRaises(ValueError):
            ideas.merge(many, limit=11)
        for text in ("not json", '{"a": 1}', "[NaN]", '[{"threshold": NaN}]',
                     '[{"family":"trend","family":"trend"}]', "5"):
            with self.assertRaises(ValueError, msg=text):
                ideas.merge(text)
        with self.assertRaises(ValueError):
            ideas.merge([idea(family="bogus")])
        with self.assertRaises(ValueError):
            ideas.merge(None, limit=-1)

    def test_prompt(self):
        text = ideas.prompt(["trend-w5-t0.1-s0.1-r1.5-fixed"])
        for part in (ideas.FAMILIES, ideas.WINDOWS, ideas.THRESHOLDS, ideas.STOPS, ideas.REWARDS, ideas.MODES):
            self.assertIn(str(list(part)), text)
        for word in ("12", "JSON array", "already know", "locked", "counts against", "dates", "events",
                     "trend-w5-t0.1-s0.1-r1.5-fixed", "unit"):
            self.assertIn(word, text)
        self.assertIn("none yet", ideas.prompt())
        text = ideas.prompt({"a": "too few trades", "b": None}, 3, "gold futures")
        for part in ("at most 3 ideas", "- a (too few trades)\n- b\n", "for gold futures", "time_of_day"):
            self.assertIn(part, text)
        for word in ("profit factor", "Sharpe", "won ", "lost "):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
