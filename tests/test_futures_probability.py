from unittest import TestCase

from trading_research.futures.probability import score


class ProbabilityTests(TestCase):
    def test_only_earlier_trades_inform_prediction(self):
        log = [[f"2024-01-{i+1:02}", 1 if i < 10 else -1, 50, 1, 100,
                "target" if i < 10 else "cutoff"] for i in range(20)]
        self.assertIsNone(score(log, str)["baseline"])
        result = score(log + [["2024-01-21", 1, 50, 1, 100, "target"]], str)
        self.assertEqual(result["n"], 1)
        self.assertEqual(result["baseline"], .25)
        self.assertAlmostEqual(result["conditional"], (1 - 20 / 30) ** 2)

    def test_rejects_repeated_sessions(self):
        with self.assertRaises(ValueError):
            score([["2024-01-01", 1, 30, 1, 100, "target"]] * 2, str)
