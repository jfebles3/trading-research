from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

from trading_research.futures.execution import ExecutionStore, Intent, Limits, exercise


def intent(cid, symbol="MNQH27", quantity=1, price=100, *, approved=True, synthetic=False,
           at=None, stop=None, protective=True):
    at = at or datetime.now(timezone.utc).isoformat()
    return Intent(cid, symbol, quantity, price, approved, synthetic, at, stop, protective)


class FuturesExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "exec.sqlite3"
        self.store = ExecutionStore(self.path, limits=Limits(starting_cash_cents=1_000_000,
            max_abs_position=2, max_total_abs_position=2, max_loss_cents=1_000_000,
            max_daily_loss_cents=1_000_000))

    def tearDown(self):
        self.temp.cleanup()

    def test_persisted_idempotent_simulated_fill_and_signed_close(self):
        order = intent("open", stop=90)
        first = self.store.submit(order)
        reopened = ExecutionStore(self.path, limits=self.store.limits)
        second = reopened.submit(order)
        self.assertEqual(first, second)
        self.assertEqual(reopened.snapshot()["positions"][0]["quantity"], 1)
        closed = reopened.submit(intent("close", quantity=-1, price=103, stop=110))
        self.assertEqual(closed["state"], "filled")
        snap = reopened.snapshot()
        self.assertEqual(snap["positions"], [])
        self.assertEqual(snap["cash_cents"], 1_000_150)  # MNQ: 3 ticks x 50 cents

    def test_unknown_is_frozen_even_after_delayed_negative_lookup(self):
        self.store.record_unknown(intent("uncertain", stop=90))
        for _ in range(2):
            self.assertEqual(self.store.lookup_result("uncertain", False)["state"], "unknown")
        with self.assertRaisesRegex(ValueError, "freezes"):
            self.store.submit(intent("another", stop=90))
        got = self.store.lookup_result("uncertain", True, {"event_id": "found", "status": "filled",
            "filled_quantity": 1, "average_price_ticks": 100, "fee_cents": 0,
            "protective_confirmed": True})
        self.assertEqual(got["state"], "filled")

    def test_cumulative_partial_fills_event_dedup_and_fees(self):
        self.store.record_unknown(intent("partial", quantity=2, stop=90))
        args = ("partial", "e1", "working", 1, 100, 10, True)
        self.store.ingest_event(*args)
        self.store.ingest_event(*args)  # duplicate delivery is harmless
        self.store.ingest_event("partial", "e2", "filled", 2, 101, 20, True)
        snap = self.store.snapshot()
        self.assertEqual(len(snap["events"]), 2)
        self.assertEqual(snap["positions"][0]["quantity"], 2)
        self.assertEqual(snap["cash_cents"], 999_980)
        self.assertEqual(snap["intents"][0]["filled_notional"], 202)

    def test_unprotected_partial_fill_freezes_new_exposure_until_confirmed(self):
        self.store.record_unknown(intent("unprotected", stop=90))
        self.store.ingest_event("unprotected", "fill", "filled", 1, 100, 0, False)
        self.assertEqual(self.store.get_intent("unprotected")["state"], "unprotected")
        with self.assertRaisesRegex(ValueError, "unprotected"):
            self.store.submit(intent("blocked", stop=90))
        self.store.ingest_event("unprotected", "protect", "filled", 1, 100, 0, True)
        self.assertEqual(self.store.get_intent("unprotected")["state"], "filled")

    def test_external_gate_synthetic_approval_and_hard_disabled_route(self):
        with self.assertRaisesRegex(ValueError, "approved, non-synthetic"):
            self.store.record_unknown(intent("bad", approved=False))
        with self.assertRaisesRegex(ValueError, "approved, non-synthetic"):
            self.store.record_unknown(intent("synthetic", synthetic=True))
        with self.assertRaisesRegex(RuntimeError, "hard-disabled"):
            self.store.submit(intent("external"), external=True)
        with self.assertRaisesRegex(RuntimeError, "only the local simulated"):
            self.store.submit(intent("adapter"), adapter=object())

    def test_shared_mnq_mgc_caps_stale_data_and_duplicate_event_id(self):
        self.store.submit(intent("mnq", quantity=2, stop=90))
        with self.assertRaisesRegex(ValueError, "shared MNQ/MGC"):
            self.store.submit(intent("mgc", symbol="MGCG27", stop=90))
        old = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
        # Closing exposure is still blocked on stale input; all orders need current data.
        with self.assertRaisesRegex(ValueError, "stale"):
            self.store.submit(intent("stale", quantity=-1, at=old, stop=110))
        other = ExecutionStore(Path(self.temp.name) / "other.sqlite3", limits=self.store.limits)
        other.record_unknown(intent("unknown", stop=90))
        other.ingest_event("unknown", "global-id", "working", 0, 0, 0)

    def test_kill_switch_survives_restart_and_order_id_cannot_change(self):
        original = intent("stable", stop=90)
        self.store.submit(original)
        with self.assertRaisesRegex(ValueError, "different intent"):
            self.store.submit(intent("stable", price=101, stop=90))
        self.store.set_kill_switch(True, "operator stop")
        reopened = ExecutionStore(self.path, limits=self.store.limits)
        self.assertTrue(reopened.snapshot()["kill_switch"])
        with self.assertRaisesRegex(ValueError, "kill switch"):
            reopened.submit(intent("blocked", stop=90))
        reopened.set_kill_switch(False)
        self.assertFalse(reopened.snapshot()["kill_switch"])

    def test_kill_allows_only_reduction_and_no_reversal(self):
        self.store.submit(intent("open", stop=90))
        self.store.set_kill_switch(True)
        with self.assertRaisesRegex(ValueError, "kill switch"):
            self.store.submit(intent("flip", quantity=-2, stop=110))
        self.store.submit(intent("flatten", quantity=-1, protective=False))
        self.assertFalse(self.store.snapshot()["positions"])
        self.assertTrue(self.store.snapshot()["kill_switch"])

    def test_late_fill_is_booked_and_quarantined(self):
        self.store.record_unknown(intent("late", stop=90))
        self.store.ingest_event("late", "cancel", "canceled", 0, 0, 0)
        self.store.ingest_event("late", "unexpected", "filled", 1, 100, 0, True)
        self.assertEqual(self.store.snapshot()["positions"][0]["quantity"], 1)
        with self.assertRaisesRegex(ValueError, "Late fill"):
            self.store.submit(intent("retry", stop=90))
        self.store.submit(intent("exit", quantity=-1, protective=False))

    def test_future_timestamp_and_terminal_regression_are_rejected(self):
        future = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
        with self.assertRaisesRegex(ValueError, "future"):
            self.store.submit(intent("future", at=future, stop=90))
        self.store.record_unknown(intent("terminal", stop=90))
        self.store.ingest_event("terminal", "cancel", "canceled", 0, 0, 0)
        with self.assertRaisesRegex(ValueError, "cannot regress"):
            self.store.ingest_event("terminal", "late-working", "working", 0, 0, 0)

    def test_overfill_fee_only_updates_and_fifo_cash_reconciliation(self):
        self.store.submit(intent("first-lot", quantity=1, price=100, stop=90))
        self.store.submit(intent("second-lot", quantity=1, price=102, stop=92))
        before = self.store.snapshot()["cash_cents"]
        self.store.record_unknown(intent("fee-only", quantity=-1, price=101, stop=110))
        self.store.ingest_event("fee-only", "fee", "working", 0, 0, 0)
        self.store.ingest_event("fee-only", "fee2", "working", 0, 0, 25)
        self.assertEqual(self.store.snapshot()["cash_cents"], before - 25)
        with self.assertRaisesRegex(ValueError, "exceeds"):
            self.store.ingest_event("fee-only", "overfill", "filled", 2, 100, 25, True)
        # Canceled fee-only order releases the pending lock; a FIFO close realizes
        # the first long lot's one tick, while the other lot stays open.
        self.store.ingest_event("fee-only", "cancel", "canceled", 0, 0, 25)
        self.store.submit(intent("fifo-close", quantity=-1, price=101, stop=111))
        snap = self.store.snapshot()
        self.assertEqual(snap["positions"][0]["quantity"], 1)
        self.assertEqual(snap["cash_cents"], before - 25 + 50)

    def test_risk_increase_cannot_disable_protection(self):
        with self.assertRaisesRegex(ValueError, "confirmed protective"):
            self.store.submit(intent("no-protect", stop=90, protective=False))

    def test_shared_loss_cap_uses_marks_but_still_allows_reducing_exit(self):
        path = Path(self.temp.name) / "loss.sqlite3"
        limits = Limits(starting_cash_cents=1_000_000, max_abs_position=2,
                        max_total_abs_position=4, max_loss_cents=1_000,
                        max_daily_loss_cents=1_000)
        store = ExecutionStore(path, limits=limits)
        store.submit(intent("held", price=100, stop=90))
        store.mark_prices({"MNQH27": 1}, datetime.now(timezone.utc).isoformat())
        with self.assertRaisesRegex(ValueError, "loss cap"):
            store.submit(intent("other-market", symbol="MGCG27", price=100, stop=90))
        closed = store.submit(intent("exit", quantity=-1, price=1))
        self.assertEqual(closed["state"], "filled")
        self.assertEqual(store.snapshot()["positions"], [])

    def test_synthetic_exercise_is_repeatable(self):
        a = exercise(self.path)
        b = exercise(self.path)
        self.assertEqual(len(a["intents"]), 4)
        self.assertEqual(len(b["intents"]), 4)
        self.assertEqual(b["positions"], [])
        self.assertEqual(len(b["events"]), 4)
        self.assertIn("not market evidence", b["example"])


if __name__ == "__main__":
    unittest.main()
