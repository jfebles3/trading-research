"""Gold workspace actions on synthetic fixtures in a scratch directory. No price here is market data."""
import builtins
import contextlib
import hashlib
import io
import json
import os
import socket
import sqlite3
import unittest
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from trading_research.dashboard import gold, server
from trading_research.xauusd import __main__ as engine_cli
from trading_research.xauusd import feed
from trading_research.xauusd.market import aggregate, Bar, load as load_bars

NOW = datetime(2019, 3, 13, tzinfo=UTC)
ACTIONS = ("gold-datasets", "gold-dataset", "gold-candles", "gold-reports", "gold-report")


def tree(root):
    """Every file under root with its content hash."""
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(root).rglob("*")) if p.is_file()}


class GoldDesk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.real, cls.synthetic, cls.logs = base / "real", base / "synthetic", base / "logs"
        ticks = base / "ticks.csv"
        ticks.write_bytes(feed.synthetic_csv())
        feed.import_dataset(cls.synthetic, "synthetic", [(ticks, {})], now=NOW)
        # A "real" route import of invented ticks: it only exercises the real-versus-synthetic split.
        feed.import_dataset(cls.real, "dukascopy-csv", [(ticks, {})], now=NOW, retrieved_at="2020-01-01T00:00:00Z",
                            entitlement="unverified: test fixture")
        cls.synthetic_id = next(d["id"] for d in cls.listing_for(cls.real, cls.synthetic, cls.logs)["datasets"] if d["synthetic"])
        cls.patches = [mock.patch.object(gold, "LOGS", cls.logs), mock.patch.object(feed, "REAL", cls.real),
                       mock.patch.object(feed, "SYNTHETIC", cls.synthetic)]
        for p in cls.patches:
            p.start()
        with contextlib.redirect_stdout(io.StringIO()):
            engine_cli.run(None, cls.logs / "gold-demo")
            version = next((cls.synthetic / "datasets/XAUUSD/M5/synthetic/versions").iterdir())
            engine_cli.run(version / "candles.csv", cls.logs / "gold-linked")

    @classmethod
    def listing_for(cls, real, synthetic, logs):
        with mock.patch.object(gold, "LOGS", logs), mock.patch.object(feed, "REAL", real), mock.patch.object(feed, "SYNTHETIC", synthetic):
            return gold.listing()

    @classmethod
    def tearDownClass(cls):
        for p in cls.patches:
            p.stop()
        cls.tmp.cleanup()

    def test_listing_separates_real_and_synthetic_and_names_every_version(self):
        out = server.dispatch("gold-datasets", {})
        by_kind = {d["kind"]: d for d in out["datasets"]}
        self.assertEqual(out["real"], 1)
        self.assertTrue(by_kind["synthetic"]["synthetic"] and not by_kind["real"]["synthetic"])
        self.assertTrue(all(d["current"] for d in out["datasets"]))
        self.assertEqual(out["assumed"], {"spread": 0.2, "slip": 0.03, "fee": 0.02})
        self.assertEqual(by_kind["synthetic"]["quality"]["unexplained_runs"], 1)

    def test_dataset_returns_the_whole_manifest_and_quality_report(self):
        out = server.dispatch("gold-dataset", {"id": self.synthetic_id})
        stored = json.loads(next((self.synthetic / "datasets/XAUUSD/M5/synthetic/versions").iterdir()).joinpath("manifest.json").read_text())
        self.assertEqual(out["manifest"], stored)
        self.assertTrue(out["synthetic"])
        self.assertEqual(len(out["quality"]["matrix"]["present"]), 7)
        self.assertEqual(out["comparisons"], [])
        json.dumps(out, allow_nan=False)

    def test_ids_are_matched_against_listings_never_joined_into_paths(self):
        for action in ("gold-dataset", "gold-candles"):
            for bad in ("../../real", "synthetic/synthetic/../../../x", "", "report:../gold-demo", "report:"):
                with self.assertRaises(ValueError, msg=(action, bad)):
                    server.dispatch(action, {"id": bad})
        with self.assertRaises(ValueError):
            server.dispatch("gold-report", {"id": "../logs"})
        with self.assertRaisesRegex(ValueError, "Unknown operation"):
            server.dispatch("gold-nope", {})

    def test_candles_and_h4_follow_the_engine_aggregation(self):
        out = server.dispatch("gold-candles", {"id": self.synthetic_id})
        m5 = {r[0]: r for r in out["m5"]}
        self.assertEqual(len(m5), 1109)
        self.assertEqual(out["columns"][:5], ["time", "open", "high", "low", "close"])
        expected = {}
        for t in sorted(m5):
            expected.setdefault(t - t % 14400, []).append(t)
        want = {}
        for open_, times in expected.items():
            window = [Bar(datetime.fromtimestamp(t, UTC), *m5[t][1:5]) for t in times]
            four = aggregate(window)
            if four:
                want[open_] = [open_, four.open, four.high, four.low, four.close]
        self.assertEqual({r[0]: r for r in out["h4"]}, want)
        self.assertTrue(want and all(t % 14400 == 0 for t in want))
        self.assertEqual(out["levels"], [])  # 19 H4 bars with gaps hold no five-bar pivot run

    def test_partial_h4_excluded_at_window_end(self):
        out = server.dispatch("gold-candles", {"id": self.synthetic_id, "end": "2019-03-08T02:00:00Z"})
        self.assertTrue(out["h4"])
        self.assertTrue(all(row[0] + 14400 <= out["window"]["end"] for row in out["h4"]))

    def test_window_start_end_and_cap(self):
        start, end = "2019-03-08T00:00:00Z", "2019-03-09T00:00:00Z"
        out = server.dispatch("gold-candles", {"id": self.synthetic_id, "start": start, "end": end})
        self.assertTrue(all(feed.utc(start).timestamp() <= r[0] < feed.utc(end).timestamp() for r in out["m5"]))
        self.assertFalse(out["window"]["truncated"])
        with mock.patch.object(gold, "MAX_M5", 100):
            capped = server.dispatch("gold-candles", {"id": self.synthetic_id})
        self.assertEqual((capped["window"]["returned"], capped["window"]["total"], capped["window"]["truncated"]), (100, 1109, True))
        self.assertEqual(capped["m5"][-1][0], server.dispatch("gold-candles", {"id": self.synthetic_id})["m5"][-1][0])
        with self.assertRaises(ValueError):
            server.dispatch("gold-candles", {"id": self.synthetic_id, "start": "2019-03-08T00:00:00"})  # no offset
        with self.assertRaisesRegex(ValueError, "No candles"):
            server.dispatch("gold-candles", {"id": self.synthetic_id, "start": "2030-01-01T00:00:00Z"})

    def test_reports_list_parse_and_link_to_the_dataset_by_hash(self):
        listing = {r["id"]: r for r in server.dispatch("gold-reports", {})["reports"]}
        self.assertEqual(set(listing), {"gold-demo", "gold-linked"})
        self.assertEqual(listing["gold-linked"]["dataset_id"], self.synthetic_id)
        self.assertEqual(listing["gold-linked"]["candles_id"], "report:gold-linked")
        self.assertEqual(listing["gold-demo"]["candles_id"], "report:gold-demo")
        self.assertTrue(listing["gold-demo"]["synthetic"] and listing["gold-demo"]["has_test"])
        out = server.dispatch("gold-report", {"id": "gold-demo"})
        self.assertFalse(out["sidecar"])
        self.assertEqual(len(out["trades"]), listing["gold-demo"]["trades"])
        t = out["trades"][0]
        self.assertTrue(all(isinstance(t[k], int) for k in gold.TIME_FIELDS))
        self.assertLessEqual(t["first"], t["entry_bar"])
        self.assertIn("Illustrative / Baseline / 2.5R", out["config"]["variants"])
        self.assertTrue(out["h4_levels"])
        candles = server.dispatch("gold-candles", {"id": "report:gold-demo"})
        self.assertTrue(candles["synthetic"])
        bars, _ = load_bars(self.logs / "gold-demo" / "SYNTHETIC.csv")
        self.assertEqual(candles["window"]["total"], len(bars))
        # The engine's saved H4 levels are the ones the page recomputes.
        saved = sorted((p["confirmed"], p["type"], p["price"]) for p in out["h4_levels"])
        self.assertEqual(saved, sorted((l["confirmed"], l["type"], l["price"]) for l in candles["levels"]))
        for level in candles["levels"]:  # known only at an H4 close, after the pivot bar
            self.assertEqual(level["confirmed"] % 14400, 0)
            self.assertGreater(level["confirmed"], level["pivot"])
        json.dumps(out, allow_nan=False)

    def test_linked_report_uses_frozen_width_and_only_evaluated_candles(self):
        path = self.logs / "gold-linked/config.json"
        old = path.read_bytes()
        try:
            cfg = json.loads(old)
            cfg["settings"]["width"] = 3
            path.write_text(json.dumps(cfg))
            report = server.dispatch("gold-candles", {"id": "report:gold-linked"})
            self.assertEqual(report["level_width"], 3)
            self.assertEqual(report["window"]["total"], cfg["splits"][2])
            self.assertLess(report["window"]["total"], cfg["splits"][3])
            real = next(r for r in gold.listing()["datasets"] if not r["synthetic"])
            self.assertEqual(gold.candles({"id": real["id"]})["window"]["total"], cfg["splits"][2])
        finally:
            path.write_bytes(old)

    def test_a_report_whose_candles_changed_is_refused(self):
        folder = self.logs / "gold-demo" / "SYNTHETIC.csv"
        original = folder.read_bytes()
        try:
            folder.write_bytes(original + b"\n")
            with self.assertRaisesRegex(ValueError, "recorded hash"):
                server.dispatch("gold-candles", {"id": "report:gold-demo"})
        finally:
            folder.write_bytes(original)

    def test_provider_comparison_is_matched_and_thinned_keeping_spikes(self):
        version = self.synthetic_id.split("/")[-1]
        doc = {"a": {"provider": "synthetic", "dataset_version": version, "price_construction": "x"},
               "b": {"provider": "other", "dataset_version": "0001-abc", "price_construction": "y"},
               "aligned": 5000, "mean": 0.0, "mean_abs": 0.1, "max_abs": 9.0,
               "series": [["2019-03-07T%02d:%02d:00Z" % (i // 60 % 24, i % 60), 0.1 if i != 2501 else -9.0] for i in range(5000)]}
        folder = self.synthetic / "compare"
        folder.mkdir()
        path = folder / f"synthetic-{version}__other-0001-abc.json"
        (folder / "unrelated__pair.json").write_text("{}")
        path.write_text(json.dumps(doc))
        try:
            out = server.dispatch("gold-dataset", {"id": self.synthetic_id})
            self.assertEqual(len(out["comparisons"]), 1)
            c = out["comparisons"][0]
            self.assertEqual(c["series_total"], 5000)
            self.assertLessEqual(len(c["series"]), gold.MAX_SERIES)
            self.assertIn(-9.0, [d for _, d in c["series"]])
        finally:
            for p in folder.iterdir():
                p.unlink()
            folder.rmdir()

    def test_a_corrupt_cached_version_is_reported_not_served(self):
        vdir = next((self.synthetic / "datasets/XAUUSD/M5/synthetic/versions").iterdir())
        path = vdir / "quality.json"
        original = path.read_bytes()
        os.chmod(path, 0o644)
        try:
            path.write_bytes(original + b" ")
            with self.assertRaises(feed.CorruptCache):
                server.dispatch("gold-dataset", {"id": self.synthetic_id})
        finally:
            path.write_bytes(original)
            os.chmod(path, 0o444)

    def every_call(self):
        return [("gold-datasets", {}), ("gold-dataset", {"id": self.synthetic_id}), ("gold-candles", {"id": self.synthetic_id}),
                ("gold-candles", {"id": self.synthetic_id, "start": "2019-03-08T00:00:00Z", "end": "2019-03-09T00:00:00Z"}),
                ("gold-candles", {"id": "report:gold-demo"}), ("gold-reports", {}), ("gold-report", {"id": "gold-demo"}),
                ("gold-report", {"id": "gold-linked"})]

    def test_gold_actions_leave_init_counts_unchanged(self):
        self.assertEqual({a for a, _ in self.every_call()}, set(ACTIONS))
        with TemporaryDirectory() as folder, mock.patch.object(server, "RUNS", Path(folder) / "runs"), \
                mock.patch.object(server.skeptic, "history", return_value=[]):
            keys = ("tried", "final_checks", "runs", "trials")
            before = {k: server.dispatch("init", {})[k] for k in keys}
            for action, payload in self.every_call() * 2:
                server.dispatch(action, payload)
            after = {k: server.dispatch("init", {})[k] for k in keys}
        self.assertEqual(before, after)

    def test_gold_actions_write_nothing_and_never_open_a_database(self):
        writes, connects = [], []
        real_open, real_io_open, real_os_open = builtins.open, io.open, os.open

        def watch(opener):
            def wrapped(file, mode="r", *args, **kwargs):
                if isinstance(mode, str) and any(c in mode for c in "wax+"):
                    writes.append(("open", str(file), mode))
                return opener(file, mode, *args, **kwargs)
            return wrapped

        def watch_os(file, flags, *args, **kwargs):
            if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC):
                writes.append(("os.open", str(file), flags))
            return real_os_open(file, flags, *args, **kwargs)

        def record(name):
            return lambda *a, **k: writes.append((name, a)) or (_ for _ in ()).throw(AssertionError(name))

        before = tree(self.tmp.name)
        with mock.patch.object(builtins, "open", watch(real_open)), mock.patch.object(io, "open", watch(real_io_open)), \
                mock.patch.object(os, "open", watch_os), mock.patch.object(os, "replace", record("replace")), \
                mock.patch.object(os, "rename", record("rename")), mock.patch.object(os, "mkdir", record("mkdir")), \
                mock.patch.object(os, "makedirs", record("makedirs")), mock.patch.object(os, "remove", record("remove")), \
                mock.patch.object(os, "unlink", record("unlink")), mock.patch.object(os, "rmdir", record("rmdir")), \
                mock.patch.object(sqlite3, "connect", lambda *a, **k: connects.append(a)):
            for action, payload in self.every_call():
                server.dispatch(action, payload)
        self.assertEqual(writes, [])
        self.assertEqual(connects, [])
        self.assertEqual(tree(self.tmp.name), before)

    def test_gold_actions_never_touch_the_network(self):
        def refuse(*a, **k):
            raise AssertionError("network used")
        with mock.patch.object(socket.socket, "connect", refuse), mock.patch.object(socket.socket, "connect_ex", refuse), \
                mock.patch.object(socket, "create_connection", refuse), mock.patch.object(socket, "getaddrinfo", refuse), \
                mock.patch.object(socket, "gethostbyname", refuse):
            for action, payload in self.every_call():
                server.dispatch(action, payload)


class Empty(unittest.TestCase):
    def test_nothing_imported_is_an_honest_empty_listing(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            with mock.patch.object(gold, "LOGS", base / "logs"), mock.patch.object(feed, "REAL", base / "real"), \
                    mock.patch.object(feed, "SYNTHETIC", base / "synthetic"):
                self.assertEqual(server.dispatch("gold-datasets", {})["datasets"], [])
                self.assertEqual(server.dispatch("gold-datasets", {})["real"], 0)
                self.assertEqual(server.dispatch("gold-reports", {}), {"reports": []})
                self.assertEqual(list(base.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
