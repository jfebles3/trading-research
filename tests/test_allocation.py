import json
from copy import deepcopy
from tempfile import TemporaryDirectory
import unittest

from trading_research.backtest import allocation as a


def bar(i, prices, available=(100, 100), close=None):
    return dict(date=f"2020-01-{i:02}", open=prices, close=close or prices, available=list(available))


class AllocationTests(unittest.TestCase):
    def setUp(self):
        self.bars = [bar(i, [100, 200]) for i in range(1, 4)]
        self.policy = a.Policy(cash=10000, lookback=2, interval=1, cap_bps=6000, fee_bps=10, lot=5)

    def run_bars(self, *bars):
        return a.simulate(["A", "B"], self.bars + list(bars), self.policy)

    def test_independent_arithmetic_and_joint_loss(self):
        out = self.run_bars(bar(4, [100, 200], (19, 100), [90, 180]),
                            bar(5, [90, 180], (0, 0), [81, 162]))
        for method in ("risk", "equal"):
            first, second = out[method]
            self.assertEqual(first["decision"]["shares"], [50, 25])
            # 15 shares at $1, 25 at $2. Fees round separately to $0.02 and $0.05.
            self.assertEqual(first["shares"], [15, 25])
            self.assertEqual((first["gross"], first["fees"], first["cash"]), (6500, 7, 3493))
            self.assertEqual(first["equity"], 9343)
            self.assertAlmostEqual(first["concentration"], (1350**2 + 4500**2) / 9343**2)
            self.assertEqual(first["turnover"], .65)
            self.assertEqual(second["equity"], 8758)
            self.assertEqual(second["turnover"], 0)

    def test_opening_gap_and_sale_proceeds(self):
        out = self.run_bars(bar(4, [150, 200]), bar(5, [150, 200]))["equal"]
        # Prior prices fix 50 and 25 shares. Gap leaves room for ten B after A.
        self.assertEqual(out[0]["shares"], [50, 10])
        self.assertEqual(out[0]["cash"], 490)
        # 9990 cents / 2 buys 30 and 20 in five-share lots.
        self.assertEqual(out[1]["shares"], [30, 20])
        self.assertEqual(out[1]["fees"], 5)
        self.assertEqual(out[1]["cash"], 1485)
        self.assertEqual(out[1]["equity"], 9985)

    def test_prior_only_and_replay(self):
        bars = [bar(4, [100, 200]), bar(5, [101, 210]), bar(6, [103, 215])]
        result = self.run_bars(*bars)
        self.assertEqual(result, self.run_bars(*deepcopy(bars)))
        bars[-1] = bar(6, [6, 90], (0, 0))
        other = self.run_bars(*bars)
        self.assertNotEqual(result["source_hash"], other["source_hash"])
        for method in ("risk", "equal"):
            self.assertEqual(result[method][:-1], other[method][:-1])
            self.assertEqual(result[method][-1]["decision"], other[method][-1]["decision"])
            self.assertEqual(result[method][-1]["decision"]["as_of"], bars[1]["date"])

    def test_prior_risk_and_binding_cap(self):
        panel = [[100, 100], [110, 120], [110, 120]]
        self.assertAlmostEqual(a.weights(panel, .9)[0], 2/3)
        self.assertAlmostEqual(a.weights(panel, .6)[0], .6)
        self.assertAlmostEqual(a.weights(panel, .6)[1], .4)
        self.assertEqual(a.weights([[10, 10]] * 3, .5), [.5, .5])

    def test_fail_closed(self):
        for b in (bar(3, [100, 200]), bar(4, [100, 0]), bar(4, [1, 2], (-1, 1)),
                  bar(4, [float("nan"), 100]), bar(4, [1])):
            with self.assertRaises(ValueError):
                self.run_bars(b)
        for kw in (dict(cap_bps=4999), dict(lookback=1), dict(cash=0), dict(lot=0), dict(fee_bps=-1)):
            with self.assertRaises(ValueError):
                a.Policy(**kw).validate(2)
        with self.assertRaises(ValueError):
            self.run_bars()

    def test_saved_results(self):
        with TemporaryDirectory() as root:
            self.assertEqual(a.load_synthetic(root), {})
            path = a.save_synthetic(root)
            run = a.load_synthetic(root)
            self.assertEqual(run, a.synthetic())
            self.assertTrue(run["synthetic"])
            self.assertEqual(len(run["risk"]), 120)
            for method in ("risk", "equal"):
                for row in run[method]:
                    self.assertAlmostEqual(sum(row["weights"]) + row["cash"]/row["equity"], 1)
                    self.assertGreaterEqual(row["cash"], 0)
                    if row["decision"]:
                        self.assertLessEqual(max(row["decision"]["weights"]), .4 + 1e-12)
                        self.assertAlmostEqual(sum(row["decision"]["weights"]), 1)
            saved = json.loads(path.read_text())
            saved["result"]["risk"][0]["cash"] = -1
            path.write_text(json.dumps(saved))
            self.assertIn("error", a.load_synthetic(root))
            path.write_text("{")
            self.assertIn("error", a.load_synthetic(root))
