"""Durable, broker-neutral paper execution ledger.

Only :class:`SimulatedAdapter` may submit orders here. Connector code can record
an uncertain submission and ingest broker events, but this module never sends
an order to a broker or enables a live route.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from contextlib import contextmanager
from pathlib import Path
import sqlite3
from typing import Any

from .contracts import contract


LIVE_ROUTE_ENABLED = False


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _integer(value: Any, label: str, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or (minimum is not None and value < minimum):
        raise ValueError(f"{label} must be an integer" + (f" >= {minimum}" if minimum is not None else ""))
    return value


@dataclass(frozen=True)
class Limits:
    starting_cash_cents: int = 10_000_000
    max_abs_position: int = 3
    max_total_abs_position: int = 4
    max_loss_cents: int = 100_000
    max_daily_loss_cents: int = 25_000
    stale_after_seconds: int = 120


@dataclass(frozen=True)
class Intent:
    client_order_id: str
    symbol: str
    quantity: int  # signed target delta; + buys, - sells
    price_ticks: int
    approved: bool
    synthetic: bool
    data_at: str
    protective_stop_ticks: int | None = None
    protective_required: bool = True


class SimulatedAdapter:
    """Deterministic local adapter; no network or broker access."""

    def submit(self, intent: Intent) -> dict:
        return {"status": "accepted", "filled_quantity": abs(intent.quantity),
                "average_price_ticks": intent.price_ticks, "fee_cents": 0,
                "protective_confirmed": intent.protective_required}


class ExecutionStore:
    def __init__(self, path: str | Path, *, limits: Limits | None = None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.limits = limits or Limits()
        _integer(self.limits.starting_cash_cents, "starting_cash_cents", 1)
        for key in ("max_abs_position", "max_total_abs_position", "max_loss_cents", "max_daily_loss_cents", "stale_after_seconds"):
            _integer(getattr(self.limits, key), key, 0)
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS intents (
                    client_order_id TEXT PRIMARY KEY, data TEXT NOT NULL,
                    state TEXT NOT NULL, filled_qty INTEGER NOT NULL DEFAULT 0,
                    filled_notional INTEGER NOT NULL DEFAULT 0, fee_cents INTEGER NOT NULL DEFAULT 0,
                    protective_confirmed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    event_id TEXT PRIMARY KEY, client_order_id TEXT NOT NULL,
                    data TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS positions (
                    symbol TEXT PRIMARY KEY, quantity INTEGER NOT NULL,
                    avg_price_ticks INTEGER NOT NULL, mark_ticks INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS lots (
                    lot_id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL,
                    quantity INTEGER NOT NULL, price_ticks INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            db.execute("INSERT OR IGNORE INTO meta VALUES ('cash_cents', ?)", (str(self.limits.starting_cash_cents),))
            db.execute("INSERT OR IGNORE INTO meta VALUES ('starting_cash_cents', ?)", (str(self.limits.starting_cash_cents),))
            db.execute("INSERT OR IGNORE INTO meta VALUES ('day_start_equity_cents', ?)", (str(self.limits.starting_cash_cents),))
            db.execute("INSERT OR IGNORE INTO meta VALUES ('day', ?)", (_now()[:10],))
            db.execute("INSERT OR IGNORE INTO meta VALUES ('kill_switch', '0')")
            db.execute("INSERT OR IGNORE INTO meta VALUES ('kill_reason', '')")

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _rows(self, db):
        return [dict(r) for r in db.execute("SELECT * FROM intents ORDER BY created_at, client_order_id")]

    def _positions(self, db):
        return [dict(r) for r in db.execute("SELECT * FROM positions ORDER BY symbol")]

    def _cash(self, db):
        return int(db.execute("SELECT value FROM meta WHERE key='cash_cents'").fetchone()[0])

    def _check(self, db, intent: Intent, external: bool):
        instrument = contract(intent.symbol)
        _integer(intent.quantity, "quantity")
        if intent.quantity == 0:
            raise ValueError("quantity must not be zero")
        _integer(intent.price_ticks, "price_ticks", 1)
        if not intent.client_order_id or len(intent.client_order_id) > 128:
            raise ValueError("client_order_id is required")
        if not isinstance(intent.approved, bool) or not isinstance(intent.synthetic, bool):
            raise ValueError("approved and synthetic must be booleans")
        if external and (not intent.approved or intent.synthetic):
            raise ValueError("external orders require approved, non-synthetic intent")
        if intent.protective_stop_ticks is not None:
            _integer(intent.protective_stop_ticks, "protective_stop_ticks", 1)
            if intent.quantity > 0 and intent.protective_stop_ticks >= intent.price_ticks:
                raise ValueError("long protective stop must be below entry")
            if intent.quantity < 0 and intent.protective_stop_ticks <= intent.price_ticks:
                raise ValueError("short protective stop must be above entry")
        try:
            stamp = datetime.fromisoformat(intent.data_at.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            raise ValueError("data_at must be an ISO timestamp with timezone") from None
        if stamp.tzinfo is None or (datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds() > self.limits.stale_after_seconds:
            raise ValueError("stale or timezone-naive data")
        if stamp.astimezone(timezone.utc) > datetime.now(timezone.utc):
            raise ValueError("future data timestamp")
        held = {p["symbol"]: p["quantity"] for p in self._positions(db)}
        current = held.get(intent.symbol, 0)
        proposed = current + intent.quantity
        if current:
            db.execute("UPDATE positions SET mark_ticks=? WHERE symbol=?", (intent.price_ticks, intent.symbol))
        risk_increasing = abs(proposed) > abs(current) or (current * proposed < 0)
        if risk_increasing and (intent.protective_stop_ticks is None or not intent.protective_required):
            raise ValueError("risk-increasing intents require a confirmed protective stop")
        if abs(proposed) > self.limits.max_abs_position:
            raise ValueError("position cap exceeded")
        if sum(abs(q) for q in held.values()) - abs(held.get(intent.symbol, 0)) + abs(proposed) > self.limits.max_total_abs_position:
            raise ValueError("shared MNQ/MGC position cap exceeded")
        rows = self._rows(db)
        if risk_increasing and db.execute("SELECT value FROM meta WHERE key='kill_switch'").fetchone()[0] == "1":
            reason = db.execute("SELECT value FROM meta WHERE key='kill_reason'").fetchone()[0]
            raise ValueError("kill switch is active" + (f": {reason}" if reason else ""))
        if any(x["state"] in {"submitting", "unknown", "accepted", "working", "partially_filled"}
               or (x["state"] == "unprotected" and
                   (risk_increasing or x["filled_qty"] < abs(json.loads(x["data"])["quantity"])))
               for x in rows):
            raise ValueError("unresolved or unprotected intent freezes new submissions")
        equity = self._equity(db)
        utc_day = datetime.now(timezone.utc).date().isoformat()
        recorded_day = db.execute("SELECT value FROM meta WHERE key='day'").fetchone()[0]
        if recorded_day != utc_day:
            db.execute("UPDATE meta SET value=? WHERE key='day_start_equity_cents'", (str(equity),))
            db.execute("UPDATE meta SET value=? WHERE key='day'", (utc_day,))
        day_start = int(db.execute("SELECT value FROM meta WHERE key='day_start_equity_cents'").fetchone()[0])
        if risk_increasing:
            starting_cash = int(db.execute("SELECT value FROM meta WHERE key='starting_cash_cents'").fetchone()[0])
            if starting_cash - equity >= self.limits.max_loss_cents:
                raise ValueError("total loss cap reached")
            if day_start - equity >= self.limits.max_daily_loss_cents:
                raise ValueError("daily loss cap reached")
        # Validate contract is used for price/cash conversion and its integer tick value.
        _integer(instrument.tick_cents, "contract tick cents", 1)

    def submit(self, intent: Intent, adapter: SimulatedAdapter | None = None, *, external: bool = False) -> dict:
        """Persist before simulated submit. External submission is always disabled."""
        if external or LIVE_ROUTE_ENABLED:
            raise RuntimeError("live/external submit route is hard-disabled")
        if adapter is not None and type(adapter) is not SimulatedAdapter:
            raise RuntimeError("only the local simulated adapter can submit")
        adapter = adapter or SimulatedAdapter()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT * FROM intents WHERE client_order_id=?", (intent.client_order_id,)).fetchone()
            if prior:
                existing = json.loads(prior["data"])
                requested = asdict(intent)
                for field in ("data_at",):
                    existing.pop(field, None)
                    requested.pop(field, None)
                if existing != requested:
                    raise ValueError("client_order_id already belongs to a different intent")
                return self._intent_result(prior)
            self._check(db, intent, external=False)
            db.execute("INSERT INTO intents VALUES (?,?, 'submitting',0,0,0,0,?)",
                       (intent.client_order_id, json.dumps(asdict(intent), allow_nan=False), _now()))
        try:
            result = adapter.submit(intent)
        except Exception:
            with self._db() as db:
                db.execute("UPDATE intents SET state='unknown' WHERE client_order_id=? AND state='submitting'", (intent.client_order_id,))
            return {"client_order_id": intent.client_order_id, "state": "unknown"}
        return self.ingest_event(intent.client_order_id, "sim-" + intent.client_order_id,
                                 result["status"], result["filled_quantity"], result["average_price_ticks"],
                                 result["fee_cents"], result.get("protective_confirmed", False))

    def record_unknown(self, intent: Intent) -> dict:
        """Durably record a submission whose connector outcome is uncertain."""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM intents WHERE client_order_id=?", (intent.client_order_id,)).fetchone():
                return self._intent_result(db.execute("SELECT * FROM intents WHERE client_order_id=?", (intent.client_order_id,)).fetchone())
            self._check(db, intent, external=True)
            db.execute("INSERT INTO intents VALUES (?,?, 'unknown',0,0,0,0,?)",
                       (intent.client_order_id, json.dumps(asdict(intent), allow_nan=False), _now()))
        return {"client_order_id": intent.client_order_id, "state": "unknown"}

    def lookup_result(self, client_order_id: str, found: bool, event: dict | None = None) -> dict:
        """Positive lookup may reconcile; negative lookup deliberately leaves lock intact."""
        if not found:
            return self.get_intent(client_order_id)
        if not isinstance(event, dict):
            raise ValueError("positive lookup requires an order event")
        return self.ingest_event(client_order_id, event["event_id"], event.get("status", "working"),
                                 event.get("filled_quantity", 0), event.get("average_price_ticks", 0),
                                 event.get("fee_cents", 0), event.get("protective_confirmed", False))

    def ingest_event(self, client_order_id: str, event_id: str, status: str,
                     filled_quantity: int, average_price_ticks: int, fee_cents: int,
                     protective_confirmed: bool = False) -> dict:
        """Ingest cumulative broker-neutral state; repeated event IDs are no-ops."""
        if not event_id or not isinstance(status, str) or type(protective_confirmed) is not bool:
            raise ValueError("event_id and status are required")
        _integer(filled_quantity, "filled_quantity", 0)
        _integer(average_price_ticks, "average_price_ticks", 0)
        _integer(fee_cents, "fee_cents", 0)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM intents WHERE client_order_id=?", (client_order_id,)).fetchone()
            if row is None:
                raise KeyError(client_order_id)
            event = dict(status=status, filled_quantity=filled_quantity, average_price_ticks=average_price_ticks,
                         fee_cents=fee_cents, protective_confirmed=protective_confirmed)
            duplicate = db.execute("SELECT client_order_id,data FROM events WHERE event_id=?", (event_id,)).fetchone()
            if duplicate:
                if duplicate["client_order_id"] != client_order_id:
                    raise ValueError("event_id already belongs to another order")
                if json.loads(duplicate["data"]) != event:
                    raise ValueError("Conflicting duplicate execution event")
                return self._intent_result(row)
            intent = Intent(**json.loads(row["data"]))
            if filled_quantity < row["filled_qty"] or fee_cents < row["fee_cents"]:
                raise ValueError("cumulative fill and fee cannot decrease")
            if filled_quantity > abs(intent.quantity):
                raise ValueError("cumulative fill exceeds requested quantity")
            terminal = {"filled", "canceled", "rejected", "expired"}
            incoming = status.lower()
            if incoming not in terminal | {"accepted", "working", "partially_filled"}:
                raise ValueError("Unsupported execution status")
            if incoming == "filled" and filled_quantity != abs(intent.quantity):
                raise ValueError("Filled status requires the full requested quantity")
            if incoming == "partially_filled" and not 0 < filled_quantity < abs(intent.quantity):
                raise ValueError("Inconsistent partial fill")
            if row["state"] in terminal and incoming in {"working", "accepted", "partially_filled"} and filled_quantity == row["filled_qty"]:
                raise ValueError("terminal order state cannot regress")
            if filled_quantity and average_price_ticks <= 0:
                raise ValueError("filled order requires positive average price")
            delta = filled_quantity - row["filled_qty"]
            new_notional = filled_quantity * average_price_ticks
            old_notional = row["filled_notional"]
            delta_notional = new_notional - old_notional
            if delta == 0 and new_notional != old_notional:
                raise ValueError("cumulative notional cannot change without a new fill")
            if delta and delta_notional % delta:
                raise ValueError("cumulative average does not resolve to integer tick fills")
            fill_price = delta_notional // delta if delta else 0
            if delta and fill_price <= 0:
                raise ValueError("new fill price must be positive")
            delta_fee = fee_cents - row["fee_cents"]
            if delta:
                self._apply_fill(db, intent.symbol, (1 if intent.quantity > 0 else -1) * delta, fill_price, delta_fee)
                if row["state"] in terminal:
                    # A late fill is real exposure even after cancellation. Retain it
                    # and quarantine further entries until an operator reconciles.
                    db.execute("UPDATE meta SET value='1' WHERE key='kill_switch'")
                    db.execute("UPDATE meta SET value='Late fill after terminal status' WHERE key='kill_reason'")
            elif delta_fee:
                cash = self._cash(db) - delta_fee
                if cash < 0:
                    raise ValueError("fill fees exceed available cash")
                db.execute("UPDATE meta SET value=? WHERE key='cash_cents'", (str(cash),))
            confirmed = protective_confirmed if delta else bool(row["protective_confirmed"] or protective_confirmed)
            state = incoming
            if filled_quantity:
                if filled_quantity == abs(intent.quantity):
                    state = "filled"
                elif incoming not in terminal:
                    state = "partially_filled"
                if intent.protective_required and not confirmed:
                    state = "unprotected"
            db.execute("INSERT INTO events VALUES (?,?,?,?)", (event_id, client_order_id,
                       json.dumps(event, allow_nan=False), _now()))
            db.execute("UPDATE intents SET state=?, filled_qty=?, filled_notional=?, fee_cents=?, protective_confirmed=? WHERE client_order_id=?",
                       (state, filled_quantity, new_notional, fee_cents, int(confirmed), client_order_id))
            return self._intent_result(db.execute("SELECT * FROM intents WHERE client_order_id=?", (client_order_id,)).fetchone())

    def _apply_fill(self, db, symbol: str, delta: int, price: int, fee: int):
        instr = contract(symbol)
        row = db.execute("SELECT * FROM positions WHERE symbol=?", (symbol,)).fetchone()
        oldq = row["quantity"] if row else 0
        cash = self._cash(db) - fee
        closing = min(abs(oldq), abs(delta)) if oldq * delta < 0 else 0
        if closing:
            remaining = closing
            for lot in db.execute("SELECT lot_id, quantity, price_ticks FROM lots WHERE symbol=? ORDER BY lot_id", (symbol,)).fetchall():
                if not remaining:
                    break
                lot_qty = lot["quantity"]
                amount = min(remaining, abs(lot_qty))
                cash += (price - lot["price_ticks"]) * instr.tick_cents * amount * (1 if lot_qty > 0 else -1)
                left = abs(lot_qty) - amount
                if left:
                    db.execute("UPDATE lots SET quantity=? WHERE lot_id=?", ((1 if lot_qty > 0 else -1) * left, lot["lot_id"]))
                else:
                    db.execute("DELETE FROM lots WHERE lot_id=?", (lot["lot_id"],))
                remaining -= amount
        newq = oldq + delta
        opening = abs(delta) - closing
        if opening:
            db.execute("INSERT INTO lots(symbol,quantity,price_ticks) VALUES (?,?,?)",
                       (symbol, (1 if delta > 0 else -1) * opening, price))
        if cash < 0:
            raise ValueError("fill fees and realized loss exceed cash")
        if newq:
            basis = db.execute("SELECT SUM(ABS(quantity) * price_ticks) FROM lots WHERE symbol=?", (symbol,)).fetchone()[0] or 0
            avg = basis // abs(newq)
            db.execute("INSERT INTO positions VALUES (?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET quantity=excluded.quantity, avg_price_ticks=excluded.avg_price_ticks, mark_ticks=excluded.mark_ticks",
                       (symbol, newq, avg, price))
        else:
            db.execute("DELETE FROM positions WHERE symbol=?", (symbol,))
        db.execute("UPDATE meta SET value=? WHERE key='cash_cents'", (str(cash),))

    def _equity(self, db):
        cash = self._cash(db)
        marks = {p["symbol"]: p["mark_ticks"] for p in self._positions(db)}
        return cash + sum((marks[r["symbol"]] - r["price_ticks"]) * contract(r["symbol"]).tick_cents * r["quantity"]
                          for r in db.execute("SELECT symbol,quantity,price_ticks FROM lots"))

    def get_intent(self, client_order_id: str) -> dict:
        with self._db() as db:
            row = db.execute("SELECT * FROM intents WHERE client_order_id=?", (client_order_id,)).fetchone()
            if row is None:
                raise KeyError(client_order_id)
            return self._intent_result(row)

    def set_kill_switch(self, enabled: bool, reason: str = "") -> dict:
        """Durably block/unblock new submits; never alters existing orders or positions."""
        if not isinstance(enabled, bool) or not isinstance(reason, str):
            raise ValueError("enabled must be boolean and reason must be text")
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE meta SET value=? WHERE key='kill_switch'", ("1" if enabled else "0",))
            db.execute("UPDATE meta SET value=? WHERE key='kill_reason'", (reason if enabled else "",))
        return {"active": enabled, "reason": reason if enabled else ""}

    def mark_prices(self, marks: dict[str, int], data_at: str) -> dict:
        """Refresh every held market before loss-cap checks; values are contract ticks."""
        try:
            stamp = datetime.fromisoformat(data_at.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            raise ValueError("data_at must be an ISO timestamp with timezone") from None
        age = (datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds() if stamp.tzinfo else float("inf")
        if stamp.tzinfo is None or age < 0 or age > self.limits.stale_after_seconds:
            raise ValueError("stale or future mark data")
        if not isinstance(marks, dict):
            raise ValueError("marks must map dated symbols to integer ticks")
        for symbol, price in marks.items():
            contract(symbol)
            _integer(price, "mark price_ticks", 1)
        with self._db() as db:
            held = {p["symbol"] for p in self._positions(db)}
            if not held.issubset(marks):
                raise ValueError("fresh marks are required for every open position")
            for symbol in held:
                db.execute("UPDATE positions SET mark_ticks=? WHERE symbol=?", (marks[symbol], symbol))
            return {"equity_cents": self._equity(db), "marked_symbols": sorted(held)}

    @staticmethod
    def _intent_result(row):
        return {"client_order_id": row["client_order_id"], "state": row["state"],
                "filled_quantity": row["filled_qty"], "filled_notional": row["filled_notional"],
                "fee_cents": row["fee_cents"], "protective_confirmed": bool(row["protective_confirmed"])}

    def snapshot(self) -> dict:
        with self._db() as db:
            intents = self._rows(db)
            positions = self._positions(db)
            events = [json.loads(r[0]) | {"event_id": r[1], "client_order_id": r[2]}
                      for r in db.execute("SELECT data,event_id,client_order_id FROM events ORDER BY created_at,event_id")]
            return {"cash_cents": self._cash(db), "equity_cents": self._equity(db),
                    "positions": positions, "intents": intents, "events": events,
                    "unknown_count": sum(x["state"] == "unknown" for x in intents),
                    "unprotected_count": sum(x["state"] == "unprotected" for x in intents),
                    "kill_switch": db.execute("SELECT value FROM meta WHERE key='kill_switch'").fetchone()[0] == "1",
                    "filled_count": sum(x["state"] == "filled" for x in intents)}


def exercise(path: str | Path) -> dict:
    """Run an isolated, repeatable MNQ/MGC open-and-close synthetic example."""
    store = ExecutionStore(path, limits=Limits(starting_cash_cents=5_000_000,
                                               max_abs_position=2, max_total_abs_position=2,
                                               max_loss_cents=100_000, max_daily_loss_cents=50_000))
    now = _now()
    specs = (("MNQH27", 100, 102), ("MGCG27", 100, 98))
    for symbol, entry, exit_price in specs:
        open_id = f"exercise-{symbol}-open"
        close_id = f"exercise-{symbol}-close"
        if not any(x["client_order_id"] == open_id for x in store.snapshot()["intents"]):
            store.submit(Intent(open_id, symbol, 1, entry, False, True, now, entry - 10))
        if store.get_intent(open_id)["filled_quantity"]:
            if not any(x["client_order_id"] == close_id for x in store.snapshot()["intents"]):
                store.submit(Intent(close_id, symbol, -1, exit_price, False, True, now, exit_price + 10))
    result = store.snapshot()
    result["example"] = "isolated synthetic MNQ/MGC fills and exits; not market evidence"
    return result
