"""Monte Carlo and stress tests on generated returns, with scratch log folders."""
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from trading_research.backtest import montecarlo as mc
from trading_research.dashboard import server

KW = dict(seed=3, paths=400, block=5, horizon=40, starting_cash=5000)


def frame(values, columns=("X",)):
    return pd.DataFrame(np.asarray(values).reshape(len(values), -1), index=pd.bdate_range("2020-01-01", periods=len(values)),
                        columns=list(columns))


def small(returns, **over):
    with mock.patch.object(mc, "RESAMPLES", 4):
        return mc.run(returns, synthetic=True, label="test", source_kind="synthetic", **{**KW, **over})


def stable(result):
    return {k: v for k, v in result.items() if k not in ("id", "created_utc")}


class Bootstrap(unittest.TestCase):
    returns = np.random.default_rng(1).normal(0.001, 0.01, 120)

    def test_same_seed_same_result_other_seed_differs(self):
        a, b = (mc.simulate(self.returns, **KW)["equity"] for _ in range(2))
        np.testing.assert_array_equal(a, b)
        self.assertFalse(np.array_equal(a, mc.simulate(self.returns, **{**KW, "seed": 4})["equity"]))
        data = frame(self.returns)
        self.assertEqual(stable(small(data)), stable(small(data)))
        self.assertNotEqual(stable(small(data)), stable(small(data, seed=4)))

    def test_constant_returns_collapse_every_percentile_onto_the_compounded_value(self):
        result = small(frame([0.001] * 60))
        for row in result["fan"]:
            expected = 5000 * 1.001 ** row["step"]
            for k in ("p5", "p50", "p95"):
                self.assertAlmostEqual(row[k], expected, places=3)
        base = result["scenarios"][0]
        self.assertAlmostEqual(base["p5_return"], base["p95_return"], places=3)
        self.assertAlmostEqual(base["p50_return"], 100 * (1.001 ** 40 - 1), places=3)
        self.assertEqual(result["drawdowns"]["worst"], 0)
        self.assertEqual(sum(b["count"] for b in result["drawdowns"]["bins"]), 400)
        self.assertEqual(result["uncertainty"]["p5_return_se"], 0)

    def test_two_value_series_matches_exact_enumeration(self):
        up_down = np.array([0.1, -0.1] * 15)  # 30 sessions, so each value is drawn with chance 1/2
        sim = mc.simulate(up_down, seed=5, paths=6000, block=1, horizon=2, starting_cash=100)
        end = Counter(np.round(sim["equity"][:, -1], 6))
        self.assertEqual(set(end), {121.0, 99.0, 81.0})  # (1.1)(1.1), (1.1)(0.9) either order, (0.9)(0.9)
        for value, chance in ((121.0, .25), (99.0, .5), (81.0, .25)):
            self.assertAlmostEqual(end[value] / 6000, chance, delta=.03)
        np.testing.assert_allclose(sim["equity"][:, 0], 100)

    def test_blocks_continue_in_order_and_wrap_around(self):
        idx = mc.indices(np.random.default_rng(0), 7, 50, 30, block=1_000_000)  # never jumps after the first step
        np.testing.assert_array_equal(idx, (idx[:, :1] + np.arange(30)) % 7)
        self.assertEqual(len(np.unique(mc.indices(np.random.default_rng(0), 7, 50, 30, 1)[:, 0])), 7)

    def test_columns_share_blocks_so_correlation_survives(self):
        x = np.random.default_rng(2).normal(0, .01, 400)
        hedge = np.column_stack([x, -x])
        sim = mc.simulate(hedge, **KW)  # an exact hedge nets to zero only if both columns use the same indices
        np.testing.assert_allclose(sim["raw"], 0, atol=1e-15)
        np.testing.assert_allclose(sim["equity"], 5000)
        y = 0.8 * x + np.random.default_rng(3).normal(0, .005, 400)
        idx = mc.indices(np.random.default_rng(1), 400, 200, 100, 5)
        self.assertAlmostEqual(np.corrcoef(x[idx].ravel(), y[idx].ravel())[0, 1], np.corrcoef(x, y)[0, 1], delta=.03)

    def test_longer_blocks_widen_the_range_when_returns_trend(self):
        trend = np.tile(np.r_[[0.01] * 60, [-0.01] * 60], 4)  # runs of 60 ups then 60 downs; independent draws hide the runs
        spread = {b["block"]: b["p95_return"] - b["p5_return"] for b in small(frame(trend), horizon=120)["block_sensitivity"]}
        self.assertEqual(sorted(spread), [1, 5, 10, 20, 60])
        self.assertGreater(spread[60], 2 * spread[1])
        self.assertIn(7, [b["block"] for b in small(frame(trend), block=7)["block_sensitivity"]])

    def test_rejects_short_history_and_bad_settings(self):
        with self.assertRaises(ValueError):
            mc.simulate(np.zeros(10), **KW)
        with self.assertRaises(ValueError):
            mc.simulate(np.array([np.nan] * 40), **KW)
        for bad in (dict(block=0), dict(paths=0), dict(horizon=0), dict(starting_cash=0)):
            with self.assertRaises(ValueError):
                mc.simulate(self.returns, **{**KW, **bad})


class Scenarios(unittest.TestCase):
    returns = np.random.default_rng(1).normal(0.001, 0.01, 120)
    params = {name: p for name, _, p in mc.SCENARIOS}

    def sim(self, params=None, **over):
        return mc.simulate(self.returns, params=params, **{**KW, **over})

    def test_cash_is_conserved_with_explicit_costs(self):
        for name, p in self.params.items():
            s = self.sim(p)
            self.assertTrue((s["cost"] >= 0).all(), name)
            np.testing.assert_allclose(s["equity"][:, -1], 5000 * np.prod(1 + s["raw"] - s["cost"], axis=1), rtol=1e-12)
            np.testing.assert_allclose(s["equity"][:, 0], 5000)
        base = self.sim()
        np.testing.assert_array_equal(base["cost"], 0)
        np.testing.assert_allclose(base["equity"][:, -1], 5000 * np.prod(1 + base["raw"], axis=1), rtol=1e-12)

    def test_spread_cost_is_bps_times_turnover(self):
        s = self.sim(dict(spread_bps=20))
        np.testing.assert_allclose(s["cost"], 20 / 1e4 * mc.TURNOVER)
        measured = self.sim(dict(spread_bps=20), turnover=np.full(120, 0.5))
        np.testing.assert_allclose(measured["cost"], 20 / 1e4 * 0.5)
        idle = self.sim(dict(spread_bps=20, latency_share_of_move=1), turnover=np.zeros(120))
        np.testing.assert_array_equal(idle["equity"], self.sim()["equity"])

    def test_depth_cost_applies_only_to_excess_and_inputs_change_identity(self):
        p = dict(depth_fraction=0.05, excess_impact_bps=50)
        for turnover, cost in ((0, 0), (.05, 0), (.25, .001)):
            sim = self.sim(p, turnover=np.full(120, turnover))
            np.testing.assert_allclose(sim["cost"], cost)
        data = frame(self.returns)
        def identity(t, b):
            return small(data, turnover=np.full(120, t), benchmark=pd.Series(b, index=data.index))["fingerprint"]
        self.assertEqual(len({identity(.1, .01), identity(.2, .01), identity(.2, .02)}), 3)

    def test_gap_events_follow_their_probability(self):
        s = self.sim(dict(gap_prob_per_session=0.05, gap_loss_pct=4), paths=2000, horizon=100)
        hit = s["cost"] > 0
        self.assertAlmostEqual(hit.mean(), 0.05, delta=.01)
        np.testing.assert_allclose(s["cost"][hit], 0.04)

    def test_crash_episodes_last_the_stated_sessions(self):
        s = self.sim(dict(crash_prob_per_session=0.01, crash_sessions=5, crash_loss_pct_per_session=2, crash_spread_bps=0),
                     paths=300, horizon=200)
        for row in (s["cost"] > 0)[:50]:
            runs = np.diff(np.flatnonzero(np.diff(np.r_[0, row.astype(int), 0])))[::2]
            self.assertTrue(all(n >= 5 for n in runs[:-1]))  # overlaps merge; only the last may be cut by the horizon
        self.assertTrue(((s["cost"] > 0).any(axis=1)).any())

    def test_larger_assumptions_cost_more_on_every_path(self):
        base = self.sim()["equity"][:, -1]
        for small_p, big_p in (
                (dict(spread_bps=5), dict(spread_bps=15)),
                (dict(gap_prob_per_session=0.01, gap_loss_pct=2), dict(gap_prob_per_session=0.01, gap_loss_pct=6)),
                (dict(latency_share_of_move=0.1), dict(latency_share_of_move=0.5)),
                (dict(crash_prob_per_session=0.004, crash_sessions=5, crash_loss_pct_per_session=1, crash_spread_bps=0),
                 dict(crash_prob_per_session=0.004, crash_sessions=5, crash_loss_pct_per_session=3, crash_spread_bps=0))):
            lo, hi = self.sim(small_p)["equity"][:, -1], self.sim(big_p)["equity"][:, -1]
            self.assertTrue((hi <= lo).all() and (lo <= base).all(), small_p)
            self.assertLess(hi.mean(), base.mean())

    def test_result_scenarios_are_ordered_and_recorded(self):
        result = small(frame(self.returns))
        names = [s["name"] for s in result["scenarios"]]
        self.assertEqual(names, [n for n, _, _ in mc.SCENARIOS])
        base = result["scenarios"][0]
        for s in result["scenarios"][1:]:
            self.assertLessEqual(s["p50_return"], base["p50_return"])
            self.assertLessEqual(s["p5_return"], base["p5_return"] + 1e-9)
            self.assertGreater(len(s["assumptions"]), 1)
        self.assertEqual({a["kind"] for a in result["assumptions"]}, {"observed", "assumption"})
        self.assertTrue(any("assumed, not measured" in a["value"] for a in result["assumptions"] if a["name"] == "Turnover"))
        measured = small(frame(self.returns), turnover=np.full(120, 0.2))
        self.assertEqual(measured["scenarios"][1]["assumptions"]["turnover_per_session"], "measured")
        self.assertIn("Joint crash", names)
        self.assertIn("Thin liquidity", names)
        self.assertTrue(any(a["name"] == "Correlation stress" and "same adverse shock" in a["value"]
                            for a in result["assumptions"]))
        with self.assertRaises(ValueError):  # turnover must match the returns and stay in 0..10
            small(frame(self.returns), turnover=np.full(119, 0.2))
        with self.assertRaises(ValueError):
            small(frame(self.returns), turnover=np.full(120, 11.))

    def test_latency_is_priced_on_the_benchmark_move(self):
        bench = np.random.default_rng(5).normal(0, 0.02, 120)
        p = dict(latency_share_of_move=0.5)
        s = self.sim(p, turnover=np.full(120, 0.2), benchmark=bench)
        idx = mc.indices(np.random.default_rng([KW["seed"], 0]), 120, KW["paths"], KW["horizon"], KW["block"])
        np.testing.assert_allclose(s["cost"], 0.5 * np.abs(bench)[idx] * 0.2)
        own = self.sim(p, turnover=np.full(120, 0.2))
        np.testing.assert_allclose(own["cost"], 0.5 * np.abs(own["raw"]) * 0.2)
        data = frame(self.returns)
        with_bench = small(data, benchmark=pd.Series(bench, index=data.index, name="SPY"))
        latency = next(s for s in with_bench["scenarios"] if s["name"] == "Latency")
        self.assertEqual(latency["assumptions"]["priced_on"], "the SPY benchmark")
        self.assertIn("SPY", latency["description"])
        basis = next(a for a in with_bench["assumptions"] if a["name"] == "Latency basis")
        self.assertNotIn("no benchmark", basis["value"])
        fallback = small(data)
        basis = next(a for a in fallback["assumptions"] if a["name"] == "Latency basis")
        self.assertEqual(basis["kind"], "assumption")
        self.assertIn("no benchmark", basis["value"])
        self.assertIn("the strategy itself", next(s for s in fallback["scenarios"] if s["name"] == "Latency")["description"])
        with self.assertRaises(ValueError):
            small(data, benchmark=pd.Series(bench[:-1], index=data.index[:-1]))

    def test_a_path_cannot_lose_more_than_everything(self):
        s = mc.simulate(np.full(40, -1.5), **KW)  # every return is worse than -100%
        self.assertTrue((s["equity"] >= 0).all())
        np.testing.assert_array_equal(s["equity"][:, 1:], 0)
        gap = self.sim(dict(gap_prob_per_session=1.0, gap_loss_pct=150))
        self.assertTrue((gap["equity"] >= 0).all())
        np.testing.assert_array_equal(gap["equity"][:, -1], 0)


class Result(unittest.TestCase):
    returns = np.random.default_rng(1).normal(0.001, 0.01, 120)

    def test_shape_and_observed_path_stay_separate(self):
        result = small(frame(self.returns))
        self.assertEqual(len(result["fan"]), 41)
        self.assertEqual(result["fan"][0], dict(step=0, p5=5000, p50=5000, p95=5000))
        self.assertTrue(all(r["p5"] <= r["p50"] <= r["p95"] for r in result["fan"]))
        observed = result["observed"]
        self.assertEqual(observed[0], dict(step=0, equity=5000))
        self.assertAlmostEqual(observed[-1]["equity"], 5000 * np.prod(1 + self.returns[-40:]), places=3)
        self.assertEqual(result["source"]["observations"], 120)
        self.assertIn("In-sample", result["observed_note"])
        too_long = small(frame(self.returns), horizon=200)
        self.assertIsNone(too_long["observed"])
        self.assertIsNone(too_long["observed_note"])
        d = result["drawdowns"]
        self.assertEqual(sum(b["count"] for b in d["bins"]), 400)
        self.assertLessEqual(d["p50"], d["p95"])
        self.assertLessEqual(d["p95"], d["worst"])
        self.assertEqual(d["bins"][-1]["hi"], d["worst"])

    def test_strict_json(self):
        result = small(frame(self.returns))
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)

    def test_synthetic_generator_is_deterministic_and_fat_tailed(self):
        a, bench = mc.synthetic_returns(11)
        pd.testing.assert_frame_equal(a, mc.synthetic_returns(11)[0])
        pd.testing.assert_series_equal(bench, mc.synthetic_returns(11)[1])
        self.assertFalse(a.equals(mc.synthetic_returns(12)[0]))
        self.assertAlmostEqual(float(a.std().iloc[0]), 0.01, delta=.001)
        self.assertTrue(a.index.equals(bench.index))
        self.assertGreater(np.corrcoef(a["Synthetic"], bench)[0, 1], 0.3)
        own = 0.0004 + 0.01 * np.random.default_rng([11, 9]).standard_t(4, len(a)) / np.sqrt(2)
        np.testing.assert_allclose(a["Synthetic"], own)  # its own stream, not the bootstrap's

    def folder(self, tmp, curve, spy=(1, 2, 3), index=None, cash=1000, orders=None):
        folder = Path(tmp)
        (folder / "settings.json").write_text(json.dumps(dict(plan=dict(starting_cash=cash))))
        pd.DataFrame({"A": curve, "SPY": spy}, index=pd.Index(
            pd.bdate_range("2020-01-01", periods=len(curve)) if index is None else index, name="date")).to_csv(folder / "equity.csv")
        if orders is not None:
            pd.DataFrame(orders).to_csv(folder / "orders.csv", index=False)
        return folder

    def test_returns_from_a_saved_run_folder(self):
        with TemporaryDirectory() as tmp:
            folder = self.folder(tmp, [1100., 1210., 1089.])
            r, extras = mc.run_returns(folder)
            np.testing.assert_allclose(r["A"], [0.1, 0.1, -0.1])
            self.assertEqual(extras["starting_cash"], 1000)
            np.testing.assert_allclose(extras["benchmark"], [-0.999, 1., 0.5])  # SPY 1, 2, 3 from cash 1000
            self.assertEqual(extras["benchmark"].name, "SPY")
            self.assertNotIn("turnover", extras)  # no orders.csv: the run falls back to the labelled assumption
            self.assertEqual(list(mc.run_returns(folder, "SPY")[0].columns), ["SPY"])

    def test_turnover_is_measured_from_the_orders_file(self):
        with TemporaryDirectory() as tmp:
            orders = [dict(rule="A", session="2020-01-01", symbol="X", side="buy", open=10., qty=50., status="filled"),
                      dict(rule="A", session="2020-01-01", symbol="Y", side="buy", open=10., qty=50., status="filled"),
                      dict(rule="A", session="2020-01-03", symbol="X", side="sell", open=20., qty=20., status="filled"),
                      dict(rule="A", session="2020-01-02", symbol="X", side="buy", open=99., qty=0., status="no capacity"),
                      dict(rule="B", session="2020-01-02", symbol="X", side="buy", open=10., qty=7., status="filled")]
            folder = self.folder(tmp, [1100., 1210., 1089.], orders=orders)
            _, extras = mc.run_returns(folder)
            np.testing.assert_allclose(extras["turnover"], [1000 / 1000, 0, 400 / 1210])  # notional over prior equity
            self.assertIn("measured", extras["turnover_note"])
            self.assertNotIn("turnover", mc.run_returns(folder, "SPY")[1])  # no orders for the benchmark column
            bad = self.folder(tmp, [1100., 1210., 1089.], orders=orders[:2] + [dict(orders[0], session="2021-06-01")])
            with self.assertRaises(ValueError):
                mc.run_returns(bad)

    def test_missing_fill_inputs_cannot_become_zero_turnover(self):
        order = dict(rule="A", session="2020-01-01", open=10., qty=50., status="filled")
        for change in (dict(qty=None), dict(open=np.nan), dict(open=0), dict(qty=-1),
                       dict(session=None), dict(status=None), dict(rule=None)):
            with self.subTest(change=change), TemporaryDirectory() as tmp:
                path = self.folder(tmp, [1000, 1000, 1000], orders=[order, dict(order, **change)])
                with self.assertRaises(ValueError):
                    mc.run_returns(path)

    def test_equity_file_is_a_trust_boundary(self):
        dates = list(pd.bdate_range("2020-01-01", periods=3))
        cases = {
            "nan": dict(curve=[1100., np.nan, 1089.]),
            "negative": dict(curve=[1100., -5., 1089.]),
            "zero": dict(curve=[1100., 0., 1089.]),
            "infinite": dict(curve=[1100., np.inf, 1089.]),
            "unsorted": dict(curve=[1100., 1210., 1089.], index=[dates[0], dates[2], dates[1]]),
            "duplicate": dict(curve=[1100., 1210., 1089.], index=[dates[0], dates[1], dates[1]]),
            "bad benchmark": dict(curve=[1100., 1210., 1089.], spy=(1, 0, 3)),
            "no cash": dict(curve=[1100., 1210., 1089.], cash=0),
        }
        for name, case in cases.items():
            with self.subTest(name), TemporaryDirectory() as tmp:
                with self.assertRaises(ValueError):
                    mc.run_returns(self.folder(tmp, **case))

    def test_run_refuses_gaps_and_bad_dates_instead_of_dropping_them(self):
        data = frame(self.returns)
        gap = data.copy()
        gap.iloc[5] = np.nan
        with self.assertRaises(ValueError):
            small(gap)
        with self.assertRaises(ValueError):
            small(data.iloc[::-1])
        with self.assertRaises(ValueError):
            small(pd.concat([data, data.iloc[-1:]]))


class Storage(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(mock.patch.object(mc, "LOGS", self.root))
        self.result = small(frame(np.random.default_rng(1).normal(0.001, 0.01, 120)))
        self.replay = dict(self.result, synthetic=False, id=self.result["id"].replace("-synthetic-", "-run-"),
                           source=dict(self.result["source"], kind="run", id="fixture"))

    def test_save_is_atomic_and_never_rewrites(self):
        path = mc.save(self.result)
        self.assertEqual(path.parent, self.root / "synthetic" / "montecarlo")
        self.assertEqual(json.loads(path.read_text(encoding="utf8")), self.result)
        with self.assertRaises(ValueError):
            mc.save(self.result)
        bad = {**self.result, "id": "bad", "fan": [dict(step=0, p5=float("nan"))]}
        with self.assertRaises(ValueError):
            mc.save(bad)
        self.assertEqual([p.name for p in path.parent.iterdir()], [path.name])  # no partial or temp file left
        self.assertEqual(mc.save(self.replay).parent, self.root / "montecarlo")

    def test_mislabeled_and_ambiguous_runs_are_refused(self):
        for change in (dict(synthetic=False), dict(source=self.replay["source"]), dict(id="../bad")):
            with self.assertRaises(ValueError):
                mc.save(dict(self.result, **change))
        path = mc.save(self.result)
        copy = self.root / "montecarlo" / path.name
        copy.parent.mkdir()
        copy.write_bytes(path.read_bytes())
        self.assertEqual(mc.runs(), dict(runs=[], corrupt=2))
        with self.assertRaises(ValueError):
            mc.load(path.stem)
        copy.unlink()
        path.write_text(json.dumps(dict(self.result, synthetic=False)))
        self.assertEqual(mc.runs(), dict(runs=[], corrupt=1))
        with self.assertRaises(ValueError):
            mc.load(path.stem)

    def test_load_matches_listed_ids_only(self):
        mc.save(self.result)
        self.assertEqual(mc.load(self.result["id"]), self.result)
        for key in ("missing", "../research", "..\\..\\x", self.result["id"] + ".json", ""):
            with self.assertRaises(ValueError, msg=key):
                mc.load(key)

    def test_runs_list_real_first_then_synthetic(self):
        self.assertEqual(mc.runs(), dict(runs=[], corrupt=0))
        mc.save(self.result)
        mc.save(self.replay)
        listing = mc.runs()["runs"]
        self.assertEqual([r["synthetic"] for r in listing], [False, True])
        self.assertEqual(set(listing[0]), {"id", "created_utc", "synthetic", "label", "paths", "block", "horizon"})

    def test_one_corrupt_file_is_skipped_and_counted(self):
        mc.save(self.result)
        target = self.root / "synthetic" / "montecarlo"
        (target / "broken.json").write_text("{not json", encoding="utf8")
        (target / "partial.json").write_text(json.dumps({"id": "partial"}), encoding="utf8")
        (target / "list.json").write_text("[]", encoding="utf8")
        listing = server.dispatch("montecarlo-runs", {})
        self.assertEqual([r["id"] for r in listing["runs"]], [self.result["id"]])
        self.assertEqual(listing["corrupt"], 3)

    def test_server_actions(self):
        self.assertEqual(server.dispatch("montecarlo-runs", {}), dict(runs=[], corrupt=0))
        with self.assertRaises(ValueError):
            server.dispatch("montecarlo-run", {"id": "missing"})
        mc.save(self.result)
        self.assertEqual(server.dispatch("montecarlo-runs", {})["runs"][0]["id"], self.result["id"])
        self.assertEqual(server.dispatch("montecarlo-run", {"id": self.result["id"]}), self.result)
        with self.assertRaises(ValueError):
            server.dispatch("montecarlo-run", {"id": "../../config"})


if __name__ == "__main__":
    unittest.main()
