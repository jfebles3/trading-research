"""All data and monetary examples here are synthetic."""
import contextlib
import csv
import io
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from trading_research.xauusd import claim
from trading_research.xauusd.__main__ import run
from trading_research.xauusd.engine import Settings, Setup, enter, settle, simulate
from trading_research.xauusd.market import Bar, M5, aggregate, analyze, demo, load
from trading_research.xauusd.report import summarize

ZERO = Settings(spread=0, slip=0, fee=0)
T = datetime(2024, 1, 1, tzinfo=UTC)


def candle(i, price=3000):
    return Bar(T + i*M5, price, price+.25, price-.25, price)


class Market(unittest.TestCase):
    def test_input(self):
        with TemporaryDirectory() as d:
            file = Path(d)/"input.csv"
            header = "timestamp,open,high,low,close\n"
            lines = [f"{candle(i).time.isoformat()},2,3,1,2\n" for i in range(7)]
            for bad in [lines[5], lines[0], lines[6].replace(",3,", ",1,"),
                        lines[6].replace(",2,", ",nan,"), lines[6].replace("+00:00", ""),
                        lines[6].replace("00:30", "00:31")]:
                file.write_text(header+"".join(lines[:6])+bad)
                with self.assertRaises(ValueError):
                    load(file)
            file.write_text(header+"".join(lines[:5])+lines[6])
            self.assertEqual(load(file)[1], [(T+5*M5, T+6*M5, 1)])

    def test_complete_only(self):
        bars = [candle(i) for i in range(49)]
        self.assertIsNone(aggregate(bars[:47]))
        self.assertIsNone(aggregate(bars[1:]))
        self.assertIsNone(aggregate(bars[:20]+bars[21:]))
        self.assertEqual(aggregate(bars[:48]).time, T)

    def test_pivot_delay_and_strictness(self):
        b = [candle(i, v) for i, v in enumerate([1, 2, 4, 3, 2, 1])]
        self.assertFalse(analyze(b[:4])[1])
        f, p, _ = analyze(b)
        self.assertEqual(p, [(5, "high", T+2*M5, T+5*M5, 4.25)])
        self.assertIsNone(f[4].high)
        self.assertEqual(f[5].high, 4.25)
        b[3] = candle(3, 4)
        self.assertFalse(analyze(b)[1])

    def test_gap_availability_and_fill(self):
        bars = [candle(i, 10+i//48) for i in range(144)]
        self.assertFalse(analyze(bars[:-1])[2])
        gap = analyze(bars+[candle(144, 11), candle(145, 10)])[2][0]
        self.assertEqual((gap.created, gap.lower, gap.upper, gap.filled),
                         (T+144*M5, 10.25, 11.75, T+146*M5))
        self.assertFalse(analyze(bars[:60]+bars[61:])[2])


class Execution(unittest.TestCase):
    def position(self, cfg=ZERO):
        return enter(Setup(1, 0, 2990, 2999, 1, 2998.01, 2), 3, 3000, cfg)

    def test_hand_calculation(self):
        t = self.position()
        self.assertEqual((t.ounces, t.stop, t.target), (50, 2998, 3005))
        self.assertTrue(settle(t, 3, Bar(T, 3000, 3005, 2999, 3001), ZERO, False))
        self.assertEqual(t.net, 250)
        t = self.position()
        settle(t, 4, candle(4, 2997), ZERO, False)
        self.assertEqual((t.net, t.r, t.reason), (-150, -1.5, "gap_stop"))

    def test_both_and_open_priority(self):
        t = self.position()
        settle(t, 3, Bar(T, 3000, 3010, 2990, 3000), ZERO, False)
        self.assertEqual((t.reason, t.ambiguous, t.net), ("stop", True, -100))
        t = self.position()
        settle(t, 4, Bar(T, 3006, 3010, 2990, 3000), ZERO, False)
        self.assertEqual((t.reason, t.ambiguous), ("target", False))

    def test_costs_once_and_forced_exit(self):
        cfg = Settings()
        t = self.position(cfg)
        self.assertAlmostEqual(t.entry, 3000.13)
        settle(t, 3, candle(3), cfg, True)
        self.assertEqual(t.reason, "forced")
        self.assertAlmostEqual(t.exit, 2999.87)
        self.assertAlmostEqual(t.net, -.30*t.ounces)
        self.assertIsNone(enter(Setup(1, 0, 2990, 3000, 1, 3000.01, 2), 3, 3000, ZERO))

    def test_short_gap(self):
        t = enter(Setup(-1, 0, -3010, -2999, 1, -3001.99, 2), 3, 3000, ZERO)
        settle(t, 4, candle(4, 3003), ZERO, False)
        self.assertEqual((t.target, t.net), (2995, -150))

    def test_metrics(self):
        a = summarize([], 10000, {})["stats"]
        self.assertIsNone(a["Profit factor"])
        self.assertIsNone(a["Win %"])
        trades = [replace(self.position(), net=r*100, r=r) for r in (1, -1, -2, 1)]
        stats = summarize(trades, 10000, {})["stats"]
        self.assertEqual(stats["Loss streak"], 2)
        self.assertAlmostEqual(stats["Max DD %"], 300/10100*100)
        self.assertAlmostEqual(stats["Profit factor"], 2/3)


class Strategy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as d:
            file = Path(d)/"demo.csv"
            demo(file)
            cls.bars = load(file)[0]
            cls.frames = analyze(cls.bars)[0]

    def test_sequence(self):
        trades = simulate(self.bars, self.frames, 0, 1872, ZERO)
        self.assertEqual([t.side for t in trades], [1, -1, 1])
        for i, t in enumerate(trades):
            self.assertEqual([v-i*624 for v in (t.first, t.pull, t.second, t.entry_bar)],
                             [584, 586, 588, 589])
            self.assertEqual(t.entry, self.bars[t.entry_bar].open)
        self.assertEqual(len(simulate(self.bars, self.frames, 0, 1872, ZERO, True)), 2)

    def test_invalidations(self):
        for idx, changes in [(586, dict(high=3019)), (587, dict(low=3008.75))]:
            b = self.bars[:592]
            b[idx] = replace(b[idx], **changes)
            self.assertFalse(simulate(b, analyze(b)[0], 0, len(b), ZERO))
        for idx in (585, 589):
            b = self.bars[:idx]+self.bars[idx+1:592]
            self.assertFalse(simulate(b, analyze(b)[0], 0, len(b), ZERO))
        f = self.frames[:592]
        f[587] = replace(f[587], bias=0)
        self.assertFalse(simulate(self.bars, f, 0, 592, ZERO))
        self.assertFalse(simulate(self.bars, self.frames, 0, 592, replace(ZERO, expiry=3)))
        self.assertFalse(simulate(self.bars, self.frames, 589, 592, ZERO))

    def test_future_cannot_change_prior_decisions(self):
        edited = self.bars[:590]+[candle(i, 2000) for i in range(590, 1300)]
        f, _, _ = analyze(edited)
        self.assertEqual(f[:590], self.frames[:590])
        self.assertEqual(simulate(edited, f, 0, 590, ZERO),
                         simulate(self.bars, self.frames, 0, 590, ZERO))
        self.assertEqual(simulate(edited, f, 0, 590, ZERO)[0].reason, "forced")

    def test_snapshot_and_holdout(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            file = root/"SYNTHETIC.csv"
            demo(file)
            run(file, root/"dev")
            frozen = root/"dev/config.json"
            with contextlib.redirect_stderr(io.StringIO()):
                claim.init(root/"claims.sqlite3")
            run(file, root/"final", frozen=frozen, claims=root/"claims.sqlite3")
            for folder, n in (("dev", 16), ("final", 17)):
                with (root/folder/"metrics.csv").open() as stream:
                    rows = list(csv.DictReader(stream))
                self.assertEqual(len(rows), n)
                self.assertTrue(all("SYNTHETIC" in r["source"] for r in rows))
            with file.open("a") as stream:
                stream.write("\n")
            with self.assertRaisesRegex(ValueError, "snapshot"):
                run(file, root/"changed", frozen=frozen, claims=root/"claims.sqlite3")
