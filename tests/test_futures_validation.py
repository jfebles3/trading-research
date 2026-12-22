import json
import math
from statistics import NormalDist, stdev
import unittest

from trading_research.futures.validation import _dsr, validate


class FuturesValidationTests(unittest.TestCase):
    @staticmethod
    def fixture():
        # Three deterministic synthetic daily-cents strategies. A leads early,
        # B leads later; C supplies a weaker noisy comparison.
        a = [3, 1, 4, 2, 5, 1, 3, 2, 4, 1, -3, -2, -4, -1, -5, -2, -3, -1, -4, -2,
             2, 4, 1, 5, 3, 2, 4, 1, 3, 5, -1, -3, -2, -4, -1, -5, -2, -4, -1, -3,
             1, 2, 5, 3, 4, 1, 2, 4, 3, 5, -2, -1, -4, -3, -5, -1, -3, -2, -5, -4]
        b = [-x for x in a]
        c = [((i * 7) % 9) - 4 for i in range(len(a))]
        return {"A": a, "B": b, "C": c}

    def test_folds_are_causal_inclusive_and_purge_is_skipped(self):
        series = self.fixture()
        result = validate(series, train=8, test=4, purge=2, paths=7)
        self.assertEqual(result["folds"][0]["train_start"], 0)
        self.assertEqual(result["folds"][0]["train_end"], 7)
        self.assertEqual(result["folds"][0]["test_start"], 10)
        self.assertEqual(result["folds"][0]["test_end"], 13)
        self.assertEqual(result["folds"][1]["train_start"], 4)
        self.assertEqual(result["folds"][1]["test_start"], 14)
        self.assertEqual(len(result["oos"]), 4 * len(result["folds"]))

        changed_later = {key: values[:] for key, values in series.items()}
        for values in changed_later.values():
            for i in range(18, len(values)):
                values[i] *= -20
        other = validate(changed_later, train=8, test=4, purge=2, paths=7)
        self.assertEqual(result["folds"][:2], other["folds"][:2])

    def test_expanding_windows_keep_origin_and_expand_training(self):
        rows = validate(self.fixture(), train=8, test=4, purge=1, expanding=True, paths=3)["folds"]
        self.assertEqual(rows[0]["train_start"], 0)
        self.assertEqual(rows[1]["train_start"], 0)
        self.assertEqual(rows[0]["train_end"], 7)
        self.assertEqual(rows[1]["train_end"], 11)
        self.assertEqual(rows[1]["test_start"], 13)

    def test_dsr_trial_accounting_is_finite_and_selection_is_reported(self):
        result = validate(self.fixture(), train=8, test=4, purge=1, paths=5)
        self.assertEqual(result["selection"]["trial_count"], 3)
        self.assertEqual(set(result["trial_scores"]), {"A", "B", "C"})
        self.assertEqual(result["winner"], max(result["trial_scores"], key=result["trial_scores"].get))
        self.assertGreaterEqual(result["dsr"], 0.0)
        self.assertLessEqual(result["dsr"], 1.0)
        self.assertTrue(all(f["selection"]["trial_count"] == 3 for f in result["folds"]))
        json.dumps(result, allow_nan=False)

    def test_dsr_matches_independent_zero_skill_formula(self):
        returns = [1, 4, 2, -1, 3, 5, -2, 2, 1, 6, -1, 3]
        scores = [-0.1, 0.12, 0.2, 0.31]
        observed = sum(returns) / len(returns) / math.sqrt(
            sum((x - sum(returns) / len(returns)) ** 2 for x in returns) / (len(returns) - 1))
        avg = sum(returns) / len(returns)
        centered = [x - avg for x in returns]
        m2 = sum(x * x for x in centered) / len(returns)
        skew = (sum(x ** 3 for x in centered) / len(returns)) / m2 ** 1.5
        kurtosis = (sum(x ** 4 for x in centered) / len(returns)) / m2 ** 2
        n = len(scores)
        emax = ((1 - 0.5772156649015329) * NormalDist().inv_cdf(1 - 1 / n)
                + 0.5772156649015329 * NormalDist().inv_cdf(1 - 1 / (n * math.e)))
        benchmark = stdev(scores) * emax
        adjustment = 1 - skew * observed + ((kurtosis - 1) / 4) * observed ** 2
        expected = NormalDist().cdf((observed - benchmark) * math.sqrt(len(returns) - 1) / math.sqrt(adjustment))
        self.assertAlmostEqual(_dsr(returns, observed, scores), expected, places=14)
        self.assertLess(_dsr(returns, observed, scores, attempted=40), expected)
        self.assertIsNone(_dsr(returns, observed, [0.2]))
        self.assertIsNone(_dsr(returns, observed, [0.2, 0.2]))

    def test_attempted_widens_selection_penalty(self):
        series = self.fixture()
        base = validate(series, train=8, test=4, paths=3)
        same = validate(series, train=8, test=4, paths=3, attempted=3)
        more = validate(series, train=8, test=4, paths=3, attempted=500)
        self.assertEqual(base["dsr"], same["dsr"])
        self.assertEqual(base["selection"]["trial_count"], 3)
        self.assertEqual(more["selection"]["trial_count"], 500)
        if more["dsr"] is not None:
            self.assertLess(more["dsr"], base["dsr"])
        for bad in (2, True, 3.0, "9"):
            with self.assertRaises(ValueError):
                validate(series, train=8, test=4, attempted=bad)

    def test_resampling_is_seeded_and_preserves_trade_values(self):
        result = validate(self.fixture(), train=8, test=4, purge=1, paths=31, seed=992)
        again = validate(self.fixture(), train=8, test=4, purge=1, paths=31, seed=992)
        self.assertEqual(result["shuffle"], again["shuffle"])
        self.assertEqual(result["shuffle"]["median_net_cents"], sum(self.fixture()[result["winner"]]))
        self.assertEqual(result["bootstrap"], again["bootstrap"])
        for section in ("shuffle", "bootstrap"):
            self.assertIsInstance(result[section]["p95_drawdown_cents"], int)
            self.assertIsInstance(result[section]["median_net_cents"], int)
            self.assertIn("p95_losing_streak_days", result[section])

    def test_degenerate_and_invalid_inputs_return_null_or_raise_cleanly(self):
        flat = {"flat": [0] * 30}
        result = validate(flat, train=10, test=5, purge=1, paths=2)
        self.assertIsNone(result["winner_sharpe"])
        self.assertIsNone(result["dsr"])
        self.assertIsNone(result["efficiency"])
        for bad in (
            {}, {"a": [1, 2], "b": [1]}, {"a": [1, True, 2]},
        ):
            with self.assertRaises(ValueError):
                validate(bad)
        with self.assertRaises(ValueError):
            validate({"a": [1] * 50}, paths=0)


if __name__ == "__main__":
    unittest.main()
