from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from trading_research.dashboard.server import desk_status, dispatch
from trading_research.paper import runner, execution


class DeskTest(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.folder = Path(root.name)
        self.enterContext(patch.object(runner, "RUNS", self.folder / "runs.sqlite3"))
        self.enterContext(patch.object(runner, "LEDGER", self.folder / "ledger.jsonl"))

    def test_closed_holiday_and_early_close_without_creating_files(self):
        for day, hour, opened in [(26, 16, False), (27, 16, True), (27, 18, False)]:
            state = desk_status(datetime(2026, 11, day, hour, tzinfo=timezone.utc))
            self.assertEqual(state["market_open"], opened)
            self.assertEqual(state["paper"], [])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_local_snapshots_do_not_trigger_broker_sync(self):
        with execution.ledger(runner.LEDGER) as db:
            for key, status in enumerate(["filled", "pending_new"]):
                execution.save(db, dict(client_order_id=str(key), broker_status=status))
        db = runner.connect()
        try:
            with db:
                db.executemany("INSERT INTO runs VALUES ('2026-12-11', ?, 5100, 0, '')",
                               [(runner.PORTFOLIO,), ("Example",)])
        finally:
            db.close()
        with patch.object(execution, "sync", side_effect=AssertionError):
            state = desk_status()
        self.assertEqual(state["unresolved"], 1)
        self.assertEqual(state["paper"], [dict(date="2026-12-11", equity=5100, paused=False)])

    def test_broken_ledger_does_not_hide_market_or_paper_status(self):
        runner.LEDGER.with_suffix(".sqlite3").write_bytes(b"invalid database")
        state = desk_status()
        self.assertIsNone(state["unresolved"])
        self.assertIn("market_open", state)
        self.assertEqual(state["paper"], [])

    def test_broker_clock_is_explicit_and_read_only(self):
        with patch("trading_research.dashboard.market.client") as client:
            dispatch("desk-status", {})
            client.assert_not_called()
            client.return_value.market_open.return_value = False
            self.assertFalse(dispatch("broker-clock", {})["market_open"])
            client.return_value.market_open.assert_called_once_with()
            client.return_value.submit_order.assert_not_called()
