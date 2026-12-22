"""Walk-forward validation on synthetic random-walk prices, with scratch log folders."""
from functools import cache
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from trading_research import config
from trading_research.backtest import forward, research, skeptic, study, walkforward
from trading_research.dashboard import server
from trading_research.strategies import daily

SPEC = dict(type="crossover", fast=5, slow=20)
WINDOW = dict(train=150, test=80, purge=3, scheme="rolling", protected_from="2023-01-01", synthetic=True,
              label="test", group="Synthetic")


@cache
def base():
    panel = walkforward.synthetic_panel()
    return panel[panel.date >= "2019-01-01"].reset_index(drop=True)


def run(panel, **over):
    plan = research.Plan(strategies={"X": SPEC})
    return walkforward.run(panel, "X", SPEC, plan, **{**WINDOW, **over})


def scramble(panel, after, seed=3):
    """Scale every OHLC row after `after` by its own random factor, so later prices differ."""
    p = panel.copy()
    late = p.date > pd.Timestamp(after)
    factor = np.random.default_rng(seed).uniform(0.9, 1.1, late.sum())
    p.loc[late, ["open", "high", "low", "close"]] = p.loc[late, ["open", "high", "low", "close"]].mul(factor, axis=0)
    return p


def leaky(close, spec):
    """Control: buys when the price three sessions ahead is higher."""
    ahead = (close.drop(columns="SPY").shift(-3) > close.drop(columns="SPY")).astype(bool)
    before = ahead.shift(fill_value=False).astype(bool)
    return ahead & ~before, ~ahead & before


def future_module():
    """A custom strategy type whose signal uses closes three sessions ahead."""
    def signals(close, spy, n):
        ahead = (close.shift(-3) > close).astype(bool)
        before = ahead.shift(fill_value=False).astype(bool)
        return ahead & ~before, ~ahead & before
    return SimpleNamespace(__file__=__file__, warmup=lambda n: n, signals=signals)


class FoldTests(unittest.TestCase):
    dates = pd.bdate_range("2020-01-01", periods=30)

    def check(self, fold, **expect):
        for key, position in expect.items():
            self.assertEqual(fold[key], self.dates[position] if position is not None else None, key)

    def test_rolling_boundaries(self):
        out = walkforward.folds(self.dates, 5, 2, 1, "rolling", warmup=3)
        self.assertEqual(len(out), 10)
        self.check(out[0], train_start=3, train_end=7, purge_start=8, purge_end=8, test_start=9, test_end=10)
        self.check(out[1], train_start=5, train_end=9, purge_start=10, purge_end=10, test_start=11, test_end=12)
        self.check(out[9], train_start=21, train_end=25, purge_start=26, purge_end=26, test_start=27, test_end=28)

    def test_expanding_boundaries(self):
        out = walkforward.folds(self.dates, 5, 2, 1, "expanding", warmup=3)
        self.assertEqual(len(out), 10)
        self.check(out[0], train_start=3, train_end=7, test_start=9, test_end=10)
        self.check(out[1], train_start=3, train_end=9, purge_start=10, test_start=11, test_end=12)
        self.check(out[9], train_start=3, train_end=25, test_start=27, test_end=28)

    def test_purge_gap_and_no_overlap(self):
        for scheme in walkforward.SCHEMES:
            out = walkforward.folds(self.dates, 5, 2, 3, scheme)
            for f, nxt in zip(out, out[1:]):
                self.assertGreater(nxt["test_start"], f["test_end"])
            for f in out:
                position = lambda d: self.dates.get_loc(d)
                self.assertEqual(position(f["purge_start"]), position(f["train_end"]) + 1)
                self.assertEqual(position(f["test_start"]), position(f["purge_end"]) + 1)
                self.assertEqual(position(f["purge_end"]) - position(f["purge_start"]) + 1, 3)
        self.check(walkforward.folds(self.dates, 5, 2, 0, "rolling")[0], purge_start=None, purge_end=None, test_start=5)

    def test_protected_dates_are_never_used(self):
        cut = self.dates[20]
        for scheme in walkforward.SCHEMES:
            out = walkforward.folds(self.dates, 5, 2, 1, scheme, protected_from=cut)
            self.assertTrue(out and all(f["test_end"] < cut for f in out))
            self.assertEqual(out[-1]["test_end"], self.dates[19])

    def test_impossible_windows_raise(self):
        for args, kw in [((5, 2, 1, "rolling"), dict(warmup=28)), ((40, 2, 1, "rolling"), {}), ((5, 0, 1, "rolling"), {}),
                         ((0, 2, 1, "rolling"), {}), ((5, 2, -1, "rolling"), {}), ((5, 2, 1, "centered"), {}),
                         ((5.5, 2, 1, "rolling"), {})]:
            with self.assertRaises(ValueError, msg=str((args, kw))):
                walkforward.folds(self.dates, *args, **kw)


class RunTests(unittest.TestCase):
    def test_result_shape_and_causal_windows(self):
        result = run(base())
        self.assertEqual(result["window"], dict(train=150, test=80, purge=3, warmup=25))
        self.assertEqual(result["axes"], ["fast", "slow"])
        self.assertGreater(len(result["folds"]), 5)
        dates = [(f[k]) for f in result["folds"] for k in ("train_start", "train_end", "purge_start", "test_start", "test_end")]
        self.assertTrue(all(d < "2023-01-01" for d in dates))
        self.assertEqual(result["folds"][0]["train_start"], str(base().date.drop_duplicates().iloc[25].date()))
        for f in result["folds"]:
            self.assertEqual(len(f["sweep"]), 15)
            best = max((s["sharpe"] for s in f["sweep"] if s["sharpe"] is not None), default=None)
            self.assertEqual(f["is_sharpe"], best)
            self.assertIn(f["regime"], walkforward.REGIMES)
            self.assertIn(f["chosen"], [s["settings"] for s in f["sweep"]])
        self.assertEqual(sum(g["folds"] for g in result["regimes"]), len(result["folds"]))
        json.dumps(result, allow_nan=False)

    def test_protected_prices_cannot_change_results(self):
        full = base()
        short = full[full.date < "2022-06-01"]
        late = full.copy()
        late.loc[late.date >= "2022-06-01", "close"] *= 1.0001  # still a valid panel, different protected prices
        a = run(short, protected_from="2022-06-01")
        b = run(late, protected_from="2022-06-01")
        self.assertEqual(a["folds"], b["folds"])
        self.assertEqual(a["fingerprint"], b["fingerprint"])
        self.assertTrue(all(f["test_end"] < "2022-06-01" for f in b["folds"]))

    def test_future_mutation_leaves_earlier_folds_identical(self):
        panel = base()
        a = run(panel)
        k = 2
        mutated = scramble(panel, a["folds"][k]["test_end"])
        b = run(mutated)
        self.assertEqual(a["folds"][:k + 1], b["folds"][:k + 1])
        self.assertNotEqual(a["folds"][k + 1:], b["folds"][k + 1:])

    def test_leaky_signal_is_flagged_and_run_still_blocks_later_prices(self):
        panel = base()
        plan = research.Plan(strategies={"X": SPEC})
        dates = panel.date.drop_duplicates().reset_index(drop=True)
        start, end, cut = dates[100], dates[300], dates[250]
        self.assertTrue(walkforward.causal(panel, "X", SPEC, plan, start, end, cut))
        with mock.patch.object(research, "signals", leaky):
            self.assertFalse(walkforward.causal(panel, "X", SPEC, plan, start, end, cut))
            # Windows are cut at their last session, so prices after a fold cannot reach it even through a leak.
            a = run(panel)
            b = run(scramble(panel, a["folds"][2]["test_end"]))
            self.assertEqual(a["folds"][:3], b["folds"][:3])

    def test_custom_leaky_strategy_type_is_rejected_by_run(self):
        spec = dict(type="leakyfuture", n=5)
        real = daily.module
        with mock.patch.object(daily, "module", lambda s: future_module() if s.get("type") == "leakyfuture" else real(s)):
            with self.assertRaisesRegex(ValueError, "changes earlier signals"):
                walkforward.run(base(), "L", spec, research.Plan(strategies={"L": spec}), **WINDOW)

    def test_fingerprints_and_ids_are_deterministic(self):
        a, b = run(base()), run(base())
        self.assertEqual(a["fingerprint"], b["fingerprint"])
        self.assertEqual(a["folds"], b["folds"])
        self.assertEqual(a["id"].split("-", 1)[1], b["id"].split("-", 1)[1])
        self.assertTrue(a["id"].endswith(walkforward.digest(*a["fingerprint"].values())[:8]))
        changed = run(base(), test=70)
        self.assertNotEqual(changed["fingerprint"]["config"], a["fingerprint"]["config"])
        self.assertEqual(changed["fingerprint"]["engine"], a["fingerprint"]["engine"])

    def test_fingerprint_covers_plan_limits_and_engine_files(self):
        a = run(base())
        for field in ({"cap": 0.05}, {"max_orders": 2}, {"loss_limit": 0.03}, {"starting_cash": 9_000}, {"gap_reserve": 0.02},
                      {"warn": 0.1, "pause": 0.2}):
            plan = research.Plan(strategies={"X": SPEC}, **field)
            b = walkforward.run(base(), "X", SPEC, plan, **WINDOW)
            self.assertNotEqual(b["fingerprint"]["config"], a["fingerprint"]["config"], field)
            self.assertEqual(b["fingerprint"]["engine"], a["fingerprint"]["engine"])
        for module in (skeptic, forward):
            with mock.patch.object(module, "__file__", __file__):
                self.assertNotEqual(run(base())["fingerprint"]["engine"], a["fingerprint"]["engine"], module.__name__)

    def test_none_scores_are_never_selected_and_efficiency_uses_comparable_folds(self):
        real, nan = walkforward.score, float("nan")
        first_end = run(base())["folds"][0]["test_end"]

        def fake(panel, name, spec, plan, start, end):
            stats, curve, trades = real(panel, name, spec, plan, start, end)
            if spec["fast"] == 5 or str(pd.Timestamp(end).date()) == first_end:  # base unscorable; fold 0 OOS unscorable
                stats = {**stats, "sharpe": nan}
            return stats, curve, trades
        with mock.patch.object(walkforward, "score", fake):
            result = run(base())
        rows = result["folds"]
        self.assertTrue(all(f["chosen"]["fast"] != 5 and f["is_sharpe"] is not None for f in rows))
        self.assertEqual({f["chosen_reason"] for f in rows}, {"best finite in-sample Sharpe"})
        self.assertIsNone(rows[0]["oos_sharpe"])
        both = [f for f in rows if f["oos_sharpe"] is not None]
        self.assertEqual(result["efficiency_folds"], len(both))
        ins, oos = (np.mean([f[k] for f in both]) for k in ("is_sharpe", "oos_sharpe"))
        if ins > 0:
            self.assertAlmostEqual(result["efficiency"], oos / ins)
        else:
            self.assertIsNone(result["efficiency"])

    def test_regime_is_unknown_without_enough_history(self):
        idx = pd.bdate_range("2020-01-01", periods=300)
        spy = pd.Series(np.linspace(100, 130, 300), index=idx)
        self.assertEqual(walkforward.regime(spy, idx[198]), "Unknown")
        self.assertIn(walkforward.regime(spy, idx[-1]), walkforward.REGIMES[:4])
        self.assertIn("Unknown", walkforward.REGIMES)

    def test_flat_prices_give_null_sharpes_and_strict_json(self):
        panel = base().copy()
        panel[["open", "high", "low", "close"]] = 100.
        panel["high"], panel["low"] = 101., 99.
        result = run(panel)
        self.assertTrue(all(f["oos_sharpe"] is None and f["is_sharpe"] is None for f in result["folds"]))
        self.assertIsNone(result["efficiency"])
        self.assertEqual(result["efficiency_folds"], 0)
        self.assertEqual({f["chosen_reason"] for f in result["folds"]}, {"no finite in-sample Sharpe, base setting kept"})
        self.assertTrue(all(f["chosen"] == dict(fast=5, slow=20) for f in result["folds"]))
        json.dumps(result, allow_nan=False)


class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(mock.patch.object(walkforward, "LOGS", self.root))
        self.enterContext(mock.patch.object(skeptic, "LOG", self.root / "research.jsonl"))
        self.enterContext(mock.patch.object(skeptic, "NOTES", self.root / "research.md"))
        self.result = run(base())

    def test_round_trip_atomic_and_never_rewritten(self):
        path = walkforward.save(self.result)
        self.assertEqual(path.parent, self.root / "synthetic" / "walkforward")
        self.assertEqual([p.name for p in path.parent.iterdir()], [path.name])  # no temp file left
        self.assertEqual(walkforward.load(self.result["id"]), self.result)
        with self.assertRaises(ValueError):
            walkforward.save(self.result)
        self.assertEqual([p.name for p in path.parent.iterdir()], [path.name])  # the failed save left no temp file
        real = dict(self.result, synthetic=False, id="20200101T000000Z-x-real")
        self.assertEqual(walkforward.save(real).parent, self.root / "walkforward")
        self.assertEqual([r["id"] for r in walkforward.runs()], [real["id"], self.result["id"]])

    def test_failed_save_removes_its_temp_file(self):
        with mock.patch.object(walkforward.os, "link", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                walkforward.save(self.result)
        self.assertEqual(list((self.root / "synthetic" / "walkforward").iterdir()), [])

    def test_corrupt_files_are_skipped_and_counted(self):
        path = walkforward.save(self.result)
        (path.parent / "broken.json").write_text("{not json", encoding="utf8")
        (path.parent / "partial.json").write_text('{"id": "x"}', encoding="utf8")
        runs, bad = walkforward.scan()
        self.assertEqual([r["id"] for r in runs], [self.result["id"]])
        self.assertEqual(bad, 2)
        self.assertEqual(server.dispatch("walkforward-runs", {})["corrupt"], 2)

    def test_protected_manifest_refused_before_price_access(self):
        with mock.patch.object(walkforward.data, "manifest", return_value={"end": "2023-01-01"}), \
                mock.patch.object(walkforward.data, "source") as source:
            with self.assertRaisesRegex(ValueError, "isolated cache"):
                walkforward.development_panel(self.root, ["SPY"], "2023-01-01")
            source.assert_not_called()

    def test_moved_or_ambiguous_demo_is_never_market_evidence(self):
        path = walkforward.save(self.result)
        other = walkforward.folder(False) / path.name
        other.parent.mkdir()
        other.write_bytes(path.read_bytes())
        self.assertEqual(walkforward.scan(), ([], 2))
        with self.assertRaises(ValueError):
            walkforward.load(path.stem)
        path.unlink()
        self.assertEqual(walkforward.tried(), set())
        with self.assertRaises(ValueError):
            walkforward.load(other.stem)

    def test_only_real_runs_count_as_tried(self):
        walkforward.save(self.result)
        self.assertEqual(walkforward.tried(), set())
        real = dict(self.result, synthetic=False, id="20200101T000000Z-x-real")
        walkforward.save(real)
        expected = {study.setting({**SPEC, **s["settings"]}) for f in real["folds"] for s in f["sweep"]}
        self.assertEqual(len(expected), 15)
        self.assertEqual(walkforward.tried(), expected)

    def test_unknown_and_path_ids_are_rejected(self):
        walkforward.save(self.result)
        for key in ("missing", "../research", "..\\..\\x", self.result["id"] + ".json", ""):
            with self.assertRaises(ValueError, msg=key):
                walkforward.load(key)

    def test_nan_cannot_be_saved(self):
        with self.assertRaises(ValueError):
            walkforward.save(dict(self.result, efficiency=float("nan")))
        self.assertFalse((self.root / "synthetic").exists())

    def test_server_actions_with_empty_folders(self):
        self.assertEqual(server.dispatch("walkforward-runs", {}), dict(runs=[], sweeps=[], missing_sweeps=0, corrupt=0))
        with self.assertRaises(ValueError):
            server.dispatch("walkforward-run", {"id": "missing"})
        self.assertFalse(any(self.root.iterdir()))  # opening writes nothing

    def test_server_actions_with_saved_data(self):
        walkforward.save(self.result)
        chosen = dict(fast=5, slow=20)
        entry = dict(time="2026-01-01T00:00:00+00:00", name="X", spec=SPEC, group="G", verdict="Failed", note="",
                     checks=[], settings=[], sweep=[dict(settings=chosen, sharpe=0.5)], axes=["fast", "slow"])
        skeptic.save(entry)
        skeptic.save({k: v for k, v in entry.items() if k not in ("sweep", "axes")})
        runs = server.dispatch("walkforward-runs", {})
        self.assertEqual(runs["runs"], [dict(id=self.result["id"], created_utc=self.result["created_utc"], synthetic=True,
                                             label="test", strategy="X", scheme="rolling",
                                             folds=len(self.result["folds"]), efficiency=self.result["efficiency"])])
        self.assertEqual(runs["missing_sweeps"], 1)
        self.assertEqual(runs["sweeps"], [dict(time=entry["time"], name="X", verdict="Failed", spec=SPEC,
                                               axes=["fast", "slow"], sweep=entry["sweep"], chosen_sharpe=0.5)])
        self.assertEqual(server.dispatch("walkforward-run", {"id": self.result["id"]}), self.result)
        json.dumps(runs, allow_nan=False)


class SkepticSweepTests(unittest.TestCase):
    def test_entries_keep_sweep_scores(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.object(skeptic, "LOG", Path(tmp.name) / "research.jsonl"))
        self.enterContext(mock.patch.object(skeptic, "NOTES", Path(tmp.name) / "research.md"))
        dates = pd.bdate_range("2019-01-01", "2024-06-28")  # the skeptic needs held-out sessions after 2023
        rng = np.random.default_rng(1)
        rows = [dict(date=d, symbol=s, open=c, high=c * 1.01, low=c * 0.99, close=c, volume=1000)
                for s in ("SYNA", "SYNB", "SYNC", "SPY")
                for d, c in zip(dates, 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, len(dates)))))]
        panel = research.validate(pd.DataFrame(rows))
        self.enterContext(mock.patch.object(skeptic, "prices", lambda symbols: panel))
        cfg = config.load()
        cfg["groups"] = {"A": ["SYNA", "SYNB", "SYNC", "SPY"]}
        cfg["study"].update(default_group="A", hindsight_groups=[], other_group={})
        entry = skeptic.check(cfg, "Fast breakout", dict(type="breakout", entry=20, exit=10))
        self.assertEqual(entry["axes"], ["entry", "exit"])
        self.assertEqual(len(entry["sweep"]), 25)
        self.assertEqual(entry["sweep"][0]["settings"], dict(entry=20, exit=10))
        self.assertEqual(sorted(json.dumps(s["settings"], sort_keys=True) for s in entry["sweep"]),
                         sorted(json.dumps(json.loads(s), sort_keys=True) for s in
                                (json.dumps({k: v for k, v in json.loads(x).items() if k != "type"}) for x in entry["settings"])))
        self.assertTrue(all(s["sharpe"] is None or np.isfinite(s["sharpe"]) for s in entry["sweep"]))
        self.assertEqual(skeptic.history()[0]["sweep"], entry["sweep"])
        json.dumps(entry, allow_nan=False)


if __name__ == "__main__":
    unittest.main()
