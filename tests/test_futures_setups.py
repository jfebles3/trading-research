from datetime import datetime, timedelta, timezone
import random
import unittest

from trading_research.futures import setups
from trading_research.futures.replay import Bar


def session(seed, count=200, start=80_000):
    """A made-up session of trends, pauses and sharp turns."""
    rng, at, price, drift, bars = random.Random(seed), datetime(2024, 1, 2, 14, 30, tzinfo=timezone.utc), start, 0, []
    for i in range(count):
        if rng.random() < .08:
            drift = rng.choice((-14, -6, 0, 0, 6, 14))
        opened = price + rng.randint(-2, 2)
        price = opened + round(rng.gauss(drift, 14))
        bars.append(Bar(at + timedelta(minutes=i), "MNQH24", opened, max(opened, price) + rng.randint(0, 9),
                        min(opened, price) - rng.randint(0, 9), price))
    return tuple(bars)


def context(bars, rng):
    first = bars[0].open_ticks
    jump = rng.choice((-160, 0, 160))
    return setups.Context(400, len(bars), jump, 50, first + rng.randint(20, 200), first - rng.randint(20, 200), first - jump,
                          first + rng.randint(10, 120), first - rng.randint(10, 120))


class SetupsTest(unittest.TestCase):
    def test_no_detector_uses_a_later_bar_and_all_fire_both_ways(self):
        fired = set()
        for seed in range(40):
            bars = session(seed)
            c = context(bars, random.Random(seed))
            for key in setups.SETUPS:
                hit = setups.find(key, bars, c)
                if not hit:
                    continue
                fired.add((key, hit.side))
                self.assertGreater(hit.stop_ticks, 0)
                self.assertTrue(all(a <= b <= hit.at and lo <= hi for _, _, a, b, lo, hi in hit.marks), key)
                self.assertIsNone(setups.find(key, bars[:hit.at], c), key)
                self.assertEqual(setups.find(key, bars[:hit.at + 1], c), hit, key)
        self.assertEqual(fired, {(k, s) for k in setups.SETUPS for s in (1, -1)})

    def test_upside_down_market_gives_the_opposite_trade(self):
        for seed in range(15):
            bars = session(seed)
            c = context(bars, random.Random(seed))
            pivot = 200_000
            turned = tuple(Bar(b.at, b.symbol, pivot - b.open_ticks, pivot - b.low_ticks, pivot - b.high_ticks,
                               pivot - b.close_ticks) for b in bars)
            f = setups._flip_context(c)
            f = f._replace(**{k: getattr(f, k) + pivot for k in ("prior_high", "prior_low", "prior_close", "night_high", "night_low")})
            for key in setups.SETUPS:
                a, b = setups.find(key, bars, c), setups.find(key, turned, f)
                if a and b and a.at == b.at and a.side == b.side:
                    continue  # both ways confirmed on one bar, and longs are looked at first
                self.assertEqual(a and (a.at, a.side, a.stop_ticks), b and (b.at, -b.side, b.stop_ticks), key)

    def test_accept_can_turn_down_and_start_skips(self):
        bars = session(3)
        c = context(bars, random.Random(3))
        self.assertIsNone(setups.find("odds", bars, c, accept=lambda side, i: False))
        hit = setups.find("odds", bars, c)
        later = setups.find("odds", bars, c, start=hit.at + 1)
        self.assertTrue(later is None or later.at > hit.at)

    def test_nothing_starts_near_the_close(self):
        bars = session(5)
        c = context(bars, random.Random(5))
        self.assertIsNone(setups.find("odds", bars, c, start=len(bars) - setups.QUIET))


if __name__ == "__main__":
    unittest.main()
