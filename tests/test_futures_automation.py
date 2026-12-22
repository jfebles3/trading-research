"""Synthetic integration tests. Only temporary evidence vaults."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from trading_research.futures import automation, pipeline
from trading_research.futures.discovery import forward_sample, session
from trading_research.futures.server import Handler

NOW = datetime(2026, 12, 22, tzinfo=UTC)


class AutomatedResearchTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "synthetic.sqlite3"

    def test_parallel_requests_share_one_registration_and_report(self):
        with ThreadPoolExecutor(2) as pool:
            a, b = pool.map(lambda _: automation.run(self.db, now=NOW), range(2))
        self.assertEqual(a["report"], b["report"])
        self.assertEqual(len(a["history"]), 1)
        report = a["report"]
        self.assertFalse(report["routing"])
        self.assertTrue(report["synthetic"])
        self.assertEqual([m["root"] for m in report["markets"]], ["MNQ", "MGC"])
        for m in report["markets"]:
            self.assertEqual(len(m["series"]), 81 + len(m["generated"]))
            self.assertTrue(0 < len(m["generated"]) <= 36)
            self.assertEqual(set(m["generated"]) | set(pipeline.IDEAS), set(m["series"]))
            self.assertEqual(m["selection"]["trial_count"], len(m["series"]))
            self.assertEqual(len(m["oos"]), 50)
            self.assertEqual(len(m["folds"]), 5)
            self.assertEqual(len(m["sources"]), 93)
            self.assertEqual(m["oos"], [r["net_cents"] for r in m["unseen"]])
            self.assertEqual(sum(m["oos"]), m["net_cents"])
            if m["reasons"]:
                self.assertFalse(m["forward"])
        with patch.object(automation, "cycle", side_effect=AssertionError):
            self.assertEqual(automation.run(self.db, now=NOW), a)
        with closing(sqlite3.connect(self.db)) as db, self.assertRaises(sqlite3.IntegrityError):
            db.execute("DELETE FROM evidence")

    def test_pause_and_resume_do_not_reopen_completed_stages(self):
        automation.pause(self.db, True)
        with self.assertRaisesRegex(ValueError, "paused"):
            automation.run(self.db, now=NOW)
        automation.pause(self.db, False)
        real = pipeline.research
        def interrupt(root, batch, check):
            if root == "MGC":
                raise RuntimeError("disconnect")
            return real(root, batch, check)
        with patch.object(pipeline, "research", side_effect=interrupt), self.assertRaises(RuntimeError):
            automation.run(self.db, now=NOW)
        self.assertIsNone(automation.status(self.db)["report"])
        with patch.object(automation, "registration", return_value={}), self.assertRaisesRegex(ValueError, "changed"):
            automation.run(self.db, now=NOW)
        with patch.object(pipeline, "research", wraps=real) as research:
            result = automation.run(self.db, now=NOW)
            self.assertEqual([call.args[0] for call in research.call_args_list], ["MGC"])
        self.assertEqual(automation.status(self.db, result["report"]["id"]), result)
        with self.assertRaises(ValueError):
            automation.status(self.db, "../outside")

    def test_rejected_ideas_do_not_access_later_sessions(self):
        with patch.object(pipeline, "session", wraps=session) as feed, \
                patch.object(pipeline, "failures", return_value=["blocked"]):
            result = pipeline.cycle("rejection", lambda key, fn: fn(), lambda: None)
        self.assertEqual(max(c.args[1] for c in feed.call_args_list), pipeline.FINAL_START - 1)
        self.assertEqual(result["portfolio"]["ledger"], [])
        self.assertTrue(all(m["final_cents"] is None for m in result["markets"]))

    def test_eligible_fixture_forward_cash_and_restart(self):
        # Force eligibility to isolate accounting from the statistical acceptance test.
        def frozen(root, batch, check):
            return dict(root=root, winner="Breakout · 5m · 10t · fixed · 2R",
                        model={}, reasons=[], forward=[], verdict="Frozen")
        original = pipeline.forward_sample
        def disconnected(root, index, batch):
            if index == pipeline.FORWARD_START + 1:
                raise RuntimeError("offline")
            return original(root, index, batch)
        with patch.object(pipeline, "research", side_effect=frozen), \
                patch.object(pipeline, "final_exam", return_value=[dict(net_cents=10)]) as final, \
                patch.object(pipeline, "forward_sample", side_effect=disconnected), self.assertRaises(RuntimeError):
            automation.run(self.db, now=NOW)
        self.assertEqual(final.call_count, 2)
        with patch.object(pipeline, "final_exam", side_effect=AssertionError):
            result = automation.run(self.db, now=NOW)["report"]
        daily = result["portfolio"]["ledger"]
        self.assertTrue(daily)
        self.assertEqual(daily[-1]["balance_cents"], pipeline.STARTING + result["portfolio"]["net_cents"])
        for market in result["markets"]:
            rows = market["forward"]
            self.assertEqual(len(rows), len({r["date"] for r in rows}))
            for row in rows:
                self.assertLessEqual(row["risk_cents"], pipeline.TRADE_CAP)
                self.assertEqual(sum(f["quantity"] for f in row["fills"]), 0)

    def test_stale_missing_or_cross_batch_bars_are_blocked(self):
        index = pipeline.FORWARD_START
        expected = session("MNQ", index, "current")
        for bad in [session("MNQ", index, "other"), session("MNQ", index - 1, "current"),
                    replace(expected, bars=expected.bars[1:]), replace(expected, bars=expected.bars[:-1])]:
            with patch("trading_research.futures.discovery.session", return_value=bad), self.assertRaises(ValueError):
                forward_sample("MNQ", index, "current")
        with self.assertRaises(ValueError):
            forward_sample("MGC", index - 1, "current")

    def test_daily_limit_and_integrity_failure(self):
        def loss(sample, idea, model, *, capital, risk):
            symbol = sample.bars[0].symbol
            exit_price = 600 if symbol.startswith("MNQ") else 700
            return dict(symbol=symbol, risk_cents=risk, net_cents=-10000, fills=[
                dict(at="a", symbol=symbol, quantity=1, fee_cents=0, balance_cents=capital, price_ticks=800),
                dict(at="b", symbol=symbol, quantity=-1, fee_cents=0, balance_cents=capital-10000, price_ticks=exit_price)])
        markets = [dict(root=root, model={}, verdict="Passed synthetic final", forward=[],
                        winner=next(iter(pipeline.IDEAS))) for root in pipeline.ROOTS]
        with patch.object(pipeline, "trade", side_effect=loss):
            book = pipeline.forward_book(markets, "loss", lambda key, fn: fn())
        self.assertTrue(book["paused"])
        self.assertEqual(len(book["ledger"]), 1)
        row = markets[0]["forward"][0]
        row["fills"].pop()
        with self.assertRaises(ValueError):
            pipeline.reconcile(row, pipeline.BOOK_CAPITAL, pipeline.TRADE_CAP)

    def test_no_http_input_override_and_operator_controls(self):
        with patch.object(automation, "DATABASE", self.db), ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
            thread = Thread(target=http.serve_forever, daemon=True)
            thread.start()
            conn = HTTPConnection("127.0.0.1", http.server_port, timeout=15)
            def request(route, payload, expected, section="research"):
                conn.request("POST", f"/api/{section}/" + route, json.dumps(payload),
                             {"Origin": f"http://127.0.0.1:{http.server_port}", "Content-Type": "application/json"})
                response = conn.getresponse()
                self.assertEqual(response.status, expected)
                body = response.read()
                return json.loads(body) if expected == 200 else None
            try:
                self.assertIsNone(request("status", {}, 200)["report"])
                request("status", {"routing": True}, 400, "connections")
                for action in ("download", "observe", "study", "paper-check", "order"):
                    request(action, {}, 404, "connections")
                request("run", {"risk_cents": 999999}, 400)
                request("run", {"routing": True}, 400)
                request("history", {"id": "../outside"}, 409)
                self.assertTrue(request("pause", {}, 200)["paused"])
                request("run", {}, 409)
                self.assertFalse(request("resume", {}, 200)["paused"])
                report = request("run", {}, 200)["report"]
                self.assertEqual(report, request("history", {"id": report["id"]}, 200)["report"])
            finally:
                conn.close()
                http.shutdown()
                thread.join()
