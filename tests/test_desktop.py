"""Local desktop API and quantitative report regression tests."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

import pandas as pd

from trading_research.dashboard import analytics, server


class DesktopTests(unittest.TestCase):
    def test_csv_trial_provenance_tracks_successful_updates_only(self):
        with TemporaryDirectory() as folder, patch.object(server.forward, "DB", Path(folder) / "trials.sqlite3"), \
                patch.object(server.forward, "evaluate") as evaluate:
            journal = Path(folder) / "trials.sources.jsonl"
            payload = dict(id="example", csv="test", csv_origin="Sample provider")
            evaluate.side_effect = ValueError("Bad dates")
            with self.assertRaisesRegex(ValueError, "Bad dates"):
                server.dispatch("update", payload)
            self.assertFalse(journal.exists())
            evaluate.side_effect = None
            evaluate.return_value = dict(end="2026-12-11", digest="abc")
            server.dispatch("update", payload)
            self.assertEqual(json.loads(journal.read_text()), dict(trial="example", provider="Sample provider",
                                                                    end="2026-12-11", digest="abc"))

    def test_calendar_compounding_and_peak(self):
        daily = pd.DataFrame({"date": ["2025-12-30", "2025-12-31", "2026-01-02"],
                              "A": [110., 99., 108.9], "SPY": [110., 99., 108.9]})
        result = analytics.analyze(daily, 100, "A", 21)
        self.assertAlmostEqual(result["monthly"]["2025-12"], -1)
        self.assertAlmostEqual(result["annual"]["2026"], 10)
        self.assertAlmostEqual(result["rolling"]["Drawdown"].iloc[1], -10)
        self.assertTrue(result["rolling"]["Sharpe"].isna().all())
        self.assertEqual(sum(result["counts"]), 3)

    def test_beta_and_flat_series(self):
        dates = pd.bdate_range("2024-01-02", periods=24)
        spy = pd.Series([.01, -.02, .01] * 8)
        daily = pd.DataFrame({"date": dates, "SPY": 100 * (1 + spy).cumprod(),
                              "A": 100 * (1 + spy * 2).cumprod(), "Flat": 100})
        result = analytics.analyze(daily, 100, "A", 21)
        self.assertAlmostEqual(result["rolling"].Beta.iloc[20], 2)
        self.assertAlmostEqual(result["correlation"].at["A", "SPY"], 1)
        flat = analytics.analyze(daily, 100, "Flat", 21)
        self.assertEqual(flat["flat"], 24)
        self.assertTrue(flat["rolling"].Sharpe.isna().all())
        self.assertTrue(flat["correlation"].Flat.isna().all())

    def test_simulation_round_trip(self):
        with TemporaryDirectory() as folder, patch.object(server, "RUNS", Path(folder)):
            state = server.dispatch("init", {})
            group = "Watchlist"
            raw = pd.DataFrame([dict(date=day, symbol=symbol, open=100, high=102,
                                     low=98, close=100, volume=500)
                                for day in pd.bdate_range("2024-01-01", periods=240)
                                for symbol in state["groups"][group]])
            payload = dict(group=group, risk=state["risk"], settings=dict(state, cash=6300),
                           csv=raw.to_csv(index=False))
            preview = server.dispatch("compare", payload)
            self.assertTrue(preview["development"])
            self.assertTrue(preview["summary"])
            self.assertEqual(server.dispatch("init", {})["runs"], [])
            self.assertEqual(server.dispatch("init", {})["inventory"]["development"], 1)
            with self.assertRaises(KeyError):
                server.dispatch("run", {"id": preview["id"]})
            with self.assertRaisesRegex(ValueError, "provider"):
                server.dispatch("update", dict(payload, id="missing", csv_origin="  "))
            with self.assertRaisesRegex(ValueError, "Alpaca"):
                server.dispatch("compare", dict(payload, final=True))
            key = server.dispatch("compare", dict(payload, csv_origin="Fixture provider"))
            run = server.dispatch("run", {"id": key})
            self.assertEqual(run["meta"]["csv_origin"], "Fixture provider")
            self.assertEqual(run["meta"]["environment"], "research")
            self.assertEqual(run["equity"][-1]["Cash"], 6300)
            self.assertIn("symbol", server.dispatch("orders", {"id": key}))
            self.assertEqual(server.dispatch("journal", {"id": key}), [])
            stats = server.dispatch("analytics", dict(id=key, window=21, rule="Breakout"))
            self.assertEqual(stats["flat"], len(run["equity"]))
            json.dumps([stats, run], allow_nan=False)
            with self.assertRaises(KeyError):
                server.dispatch("run", {"id": ".."})

    def test_archive_retains_exposure_without_restoring_active_reports(self):
        with TemporaryDirectory() as folder, patch.object(server, "RUNS", Path(folder) / "runs"), \
                patch.object(server.skeptic, "history", return_value=[]):
            root = Path(folder) / "archive/phase-0/runs"
            cfg = server.config.load()
            for name, source in [("legacy", None), ("sourced", "Alpaca SIP")]:
                path = root / name
                path.mkdir(parents=True)
                meta = dict(price_source=source, end="2026-12-11", plan=dict(strategies=cfg["strategies"]))
                (path / "settings.json").write_text(json.dumps(meta))
            state = server.dispatch("init", {})
            self.assertEqual(state["runs"], [])
            self.assertEqual(state["inventory"], dict(archived=2, alpaca=1, development=0))
            self.assertEqual(state["rechecked"], list(cfg["strategies"]))
            self.assertEqual(state["final_checks"], 0)

    def test_local_http_boundary(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as http:
            thread = Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                conn = HTTPConnection("127.0.0.1", http.server_port, timeout=5)
                for path in ("/", "/app.css", "/calendar.css", "/app.js"):
                    conn.request("GET", path)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertTrue(response.read())
                for origin, code in [("https://example.org", 403),
                                     (f"http://127.0.0.1:{http.server_port}", 200)]:
                    conn.request("POST", "/api/init", "{}", {"Origin": origin, "Content-Type": "application/json"})
                    response = conn.getresponse()
                    self.assertEqual(response.status, code)
                    response.read()
                conn.close()
            finally:
                http.shutdown()
                thread.join()
