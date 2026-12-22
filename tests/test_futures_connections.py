"""Generated vendor-shaped inputs and simulated paper sessions only."""
from contextlib import closing, redirect_stderr
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from trading_research.futures import development as dev, connections, pipeline
from trading_research.futures.discovery import window_for, session


def plan(count=1):
    windows = []
    for i in range(count):
        w = window_for("MNQ", i)
        windows.append(dict(symbol=w.symbol, raw_symbol=w.symbol,
                            **{field: getattr(w, field).isoformat() for field in
                               ("start", "cutoff", "known_at", "exchange_stop", "broker_stop")}))
    return dict(root="MNQ", revision="test", calendar_revision="test", storage_approved=True,
                protected_from="2027-04-01T00:00:00Z", costs=pipeline.COSTS.copy(), sessions=windows)


def vendor_csv(i):
    rows = ["ts_event,symbol,open,high,low,close,volume"]
    for b in session("MNQ", i, "unit-test").bars:
        values = ",".join(str(Decimal(t) / 4) for t in (b.open_ticks, b.high_ticks, b.low_ticks, b.close_ticks))
        rows.append(f"{b.at.isoformat()},{b.symbol},{values},20")
    return "\n".join(rows).encode()


class ConnectionTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "history.sqlite3"

    def test_protected_expired_bad_order_and_unchangeable_windows(self):
        spec = plan()
        for key, value in (("storage_approved", False), ("calendar_revision", ""),
                           ("protected_from", spec["sessions"][0]["cutoff"])):
            with self.assertRaises(ValueError):
                dev.register(self.path, dict(spec, **{key:value}))
        for field, value in (("symbol", "MNQH19"), ("raw_symbol", "MGCJ27"),
                             ("known_at", spec["sessions"][0]["cutoff"]),
                             ("exchange_stop", spec["sessions"][0]["cutoff"])):
            bad = plan()
            bad["sessions"][0][field] = value
            with self.assertRaises(ValueError):
                dev.register(self.path, bad)
        self.assertFalse(self.path.exists())
        dev.register(self.path, spec)
        with self.assertRaises(ValueError):
            dev.register(self.path, dict(spec, revision="changed"))
        with self.assertRaises(ValueError):
            dev.study(self.path, "MNQ")

    def test_append_only_preserves_collected_sessions(self):
        dev.register(self.path, plan())
        dev.collect(self.path, "MNQ", 1, csv=vendor_csv(0))
        dev.register(self.path, plan(2))
        self.assertEqual(dev.inventory(self.path)[0]["ready"], 1)
        with self.assertRaises(ValueError):
            dev.register(self.path, plan())
        with self.assertRaises(ValueError):
            dev.register(self.path, dict(plan(3), revision="changed"))

    def test_estimate_does_not_download_and_pending_blocks_retry(self):
        dev.register(self.path, plan())
        get_range = Mock(side_effect=RuntimeError("lost connection"))
        client = NS(metadata=NS(get_cost=lambda **kw: 0.01), timeseries=NS(get_range=get_range))
        result = dev.collect(self.path, "MNQ", 1, client=client)
        self.assertFalse(result["submitted"])
        with self.assertRaises(ValueError):
            dev.collect(self.path, "MNQ", 1, client=client, max_cost=Decimal("0"))
        get_range.assert_not_called()
        with self.assertRaises(RuntimeError):
            dev.collect(self.path, "MNQ", 1, client=client, max_cost=Decimal("0.01"))
        with self.assertRaises(sqlite3.IntegrityError):
            dev.collect(self.path, "MNQ", 1, client=client, max_cost=Decimal("0.01"))
        self.assertEqual(dev.inventory(self.path)[0]["pending"], 1)
        self.assertEqual(get_range.call_count, 1)

    def test_rejected_paid_download_is_kept_but_never_ready(self):
        dev.register(self.path, plan())
        incomplete = b"\n".join(vendor_csv(0).splitlines()[:-1])
        client = NS(metadata=NS(get_cost=lambda **kw: 0.01), timeseries=NS(get_range=lambda **kw: incomplete))
        with self.assertRaisesRegex(ValueError, "minute bars"):
            dev.collect(self.path, "MNQ", 1, client=client, max_cost=Decimal("0.01"))
        with closing(sqlite3.connect(self.path)) as db:
            state, data = db.execute("SELECT state,data FROM sessions").fetchone()
        self.assertEqual(state, "pending")
        self.assertIn(b"MNQ", data)

    def test_development_is_separate_and_repeatable(self):
        dev.register(self.path, plan(93))
        for i in range(93):
            dev.collect(self.path, "MNQ", i + 1, csv=vendor_csv(i))
        with self.assertRaises(ValueError):
            dev.study(self.path, "MNQ", proposals=[{"invalid": True}])
        with patch.object(pipeline, "final_exam", side_effect=AssertionError):
            report = dev.study(self.path, "MNQ")
        self.assertFalse(report["routing"] or report["approval"])
        self.assertEqual(report["origin"], "observed-development")
        self.assertEqual(report["forward"], [])
        self.assertEqual(len(report["oos"]), 50)
        self.assertGreater(report["trials"], 81)
        self.assertEqual(report, dev.study(self.path, "MNQ"))
        with self.assertRaisesRegex(ValueError, "frozen"):
            dev.study(self.path, "MNQ", proposals=[])
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE sessions SET data=? WHERE ordinal=1", (b"changed",))
        with self.assertRaisesRegex(ValueError, "altered"):
            dev.study(self.path, "MNQ")

    def test_private_values_do_not_reach_http_status_or_sdk(self):
        with patch.object(connections, "credential", return_value="dummy-private"), \
                patch.object(dev, "DB", self.path), patch.object(connections, "provider", side_effect=AssertionError):
            result = connections.readiness()
        self.assertNotIn("dummy-private", str(result))
        self.assertEqual([row["root"] for row in result["loop"]], ["MNQ", "MGC"])
        self.assertFalse(result["routing"])
        self.assertFalse(self.path.exists())
        with patch.object(connections, "EXAMPLE", self.path):
            example = connections.rehearsal()
            self.assertEqual(example, connections.rehearsal())
            self.assertEqual(example["fills"], 4)
            self.assertEqual(example["open_positions"], 0)

    def test_history_commands_need_confirmation_and_quotes_never_submit(self):
        with patch.object(connections, "provider", side_effect=AssertionError):
            for args in (["history-download", "MNQ", "--max-usd", "1"], ["history-study", "MNQ"]):
                with self.assertRaises(SystemExit), redirect_stderr(StringIO()):
                    connections.command(args)
            with patch.object(connections.history, "DIRECTORY", self.path.parent / "none"):
                self.assertIn("rationale", connections.command(["idea-prompt", "MNQ"])["prompt"])
        client = NS(metadata=NS(get_cost=lambda **kw: 0.5))
        with patch.object(connections, "provider", return_value=client),                 patch.object(connections.history, "quote", return_value=dict(total=Decimal(4), chunks=[1], pending=[])):
            self.assertFalse(connections.command(["history-quote", "MNQ"])["submitted"])

    def test_readonly_paper_check_rejects_account_mismatch_and_live_port(self):
        paper = Mock()
        paper.managedAccounts.return_value = ["DU999999"]
        paper.reqPositions.return_value = []
        paper.reqAllOpenOrders.return_value = []
        with self.assertRaises(ValueError):
            connections.paper_check(paper, "DU999999", port=7496)
        paper.connect.assert_not_called()
        with self.assertRaises(ValueError):
            connections.paper_check(paper, "DU888888")
        paper.reqPositions.assert_not_called()
        self.assertTrue(paper.connect.call_args.kwargs["readonly"])
        self.assertEqual(paper.disconnect.call_count, 1)
        result = connections.paper_check(paper, "DU999999")
        self.assertFalse(result["routing"] or result["review_required"])
        paper.placeOrder.assert_not_called()

    def test_actual_dbnstore_historical_decoding_no_remote_access(self):
        try:
            import databento as db
        except ImportError:
            self.skipTest("Optional Databento SDK absent")
        at = datetime(2025, 1, 2, 14, 30, tzinfo=UTC)
        ns = int(at.timestamp()) * 1_000_000_000
        interval = NS(start_date=at.date(), end_date=at.date()+timedelta(days=1), symbol="1001")
        meta = db.Metadata("GLBX.MDP3", ns, db.SType.RAW_SYMBOL, db.SType.INSTRUMENT_ID,
                           db.Schema.OHLCV_1M, symbols=["MNQH5"], end=ns+60_000_000_000,
                           mappings=[NS(raw_symbol="MNQH5", intervals=[interval])])
        record = db.OHLCVMsg(33, 1, 1001, ns, 100_000_000_000, 100_500_000_000,
                             99_750_000_000, 100_250_000_000, 12)
        store = db.DBNStore.from_bytes(meta.encode()+bytes(record))
        client = NS(metadata=NS(get_cost=lambda **kw:0), timeseries=NS(get_range=lambda **kw:store))
        data = dev.feed.download(client, "MNQH25", at, at, raw_symbol="MNQH5", max_cost=Decimal(0))
        self.assertIn(b"MNQH25,100.000000000", data)
