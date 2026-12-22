"""Narrow Databento adapter for dated MNQ/MGC minute bars.

The SDK is deliberately optional: callers inject an already configured
Historical or Live client. This module never reads credentials or constructs
clients. Historical prices are normalized as decimal text before the offline
qualification layer converts them to integer contract ticks.
"""

from __future__ import annotations

import csv
import io
import re
import tempfile
import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Iterator

from .contracts import contract
from .replay import Bar

DATASET = "GLBX.MDP3"
SCHEMA = "ohlcv-1m"
MINUTE = timedelta(minutes=1)
_CANONICAL_FIELDS = ("timestamp", "symbol", "open", "high", "low", "close", "volume")
_DBN_PRICE_SCALE = Decimal(1_000_000_000)


def _utc_minute(value: datetime, label: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError(f"{label} must be timezone-aware UTC")
    value = value.astimezone(UTC)
    if value.second or value.microsecond:
        raise ValueError(f"{label} must be aligned to a UTC minute")
    return value


def _request(symbol: str, start: datetime, cutoff: datetime) -> tuple[datetime, datetime]:
    if contract(symbol).symbol != symbol:
        raise ValueError("symbol must be an exact dated MNQ or MGC contract")
    start = _utc_minute(start, "start")
    cutoff = _utc_minute(cutoff, "cutoff")
    if cutoff < start:
        raise ValueError("cutoff precedes start")
    return start, cutoff + MINUTE


def _raw_symbol(symbol: str, raw_symbol: str | None) -> str:
    """Validate a CME one/two digit year alias for an internal contract."""
    contract(symbol)
    if raw_symbol is None:
        return symbol
    match = re.fullmatch(r"(MNQ|MGC)([FGHJKMNQUVXZ])([0-9]{1,2})", raw_symbol)
    internal = re.fullmatch(r"(MNQ|MGC)([FGHJKMNQUVXZ])([0-9]{2})", symbol)
    if not match or not internal or match.group(1, 2) != internal.group(1, 2):
        raise ValueError("raw_symbol must be a matching CME dated contract")
    suffix = match.group(3)
    year = internal.group(3)
    if not year.endswith(suffix):
        raise ValueError("raw_symbol year does not map to the internal contract")
    return raw_symbol


def _money(value: object, name: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite nonnegative amount")
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"{name} must be a finite nonnegative amount") from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"{name} must be a finite nonnegative amount")
    return amount


def _cost(client: object, symbol: str, start: datetime, end: datetime) -> Decimal:
    metadata = getattr(client, "metadata", None)
    get_cost = getattr(metadata, "get_cost", None)
    if not callable(get_cost):
        raise RuntimeError("Databento client does not expose metadata.get_cost")
    return _money(get_cost(dataset=DATASET, start=start, end=end, symbols=symbol,
                           schema=SCHEMA, stype_in="raw_symbol"), "provider estimate")


def estimate(client: object, symbol: str, start: datetime, cutoff: datetime, *,
             raw_symbol: str | None = None) -> Decimal:
    """Estimate historical cost in USD for [start, cutoff] minute bars."""
    start, end = _request(symbol, start, cutoff)
    return _cost(client, _raw_symbol(symbol, raw_symbol), start, end)


def download(client: object, symbol: str, start: datetime, cutoff: datetime, *,
             max_cost: Decimal, raw_symbol: str | None = None) -> bytes:
    """Recheck cost, request one exact contract, return canonical CSV bytes.

    Databento's documented `limit` is a record-count limit, not a cost cap.
    No monetary limit is sent because the supported SDK request has none.
    """
    start, end = _request(symbol, start, cutoff)
    provider_symbol = _raw_symbol(symbol, raw_symbol)
    ceiling = _money(max_cost, "max_cost")
    quoted = _cost(client, provider_symbol, start, end)
    if quoted > ceiling:
        raise PermissionError("Databento estimate exceeds max_cost")
    get_range = getattr(getattr(client, "timeseries", None), "get_range", None)
    if not callable(get_range):
        raise RuntimeError("Databento client does not expose timeseries.get_range")
    kwargs = dict(dataset=DATASET, start=start, end=end, symbols=provider_symbol,
                  schema=SCHEMA, stype_in="raw_symbol")
    try:
        # DBNStore.to_csv writes to a path; use a private temporary location and
        # retain only canonical bytes in the return value.
        with tempfile.TemporaryDirectory(prefix="databento-futures-") as directory:
            path = f"{directory}/download.csv"
            result = get_range(**kwargs)
            to_csv = getattr(result, "to_csv", None)
            if callable(to_csv):
                to_csv(path, pretty_px=True, pretty_ts=True, map_symbols=True)
                with open(path, "rb") as stream:
                    raw = stream.read()
            else:
                raw = result
        if isinstance(raw, str):
            raw = raw.encode("utf-8")
        if not isinstance(raw, bytes):
            raise ValueError("Databento result did not produce CSV bytes or text")
        return normalize_csv(raw, symbol, raw_symbol=provider_symbol)
    except Exception as exc:
        if isinstance(exc, (ValueError, PermissionError, RuntimeError)):
            raise
        raise RuntimeError("Databento historical download failed") from exc


def _price_text(value: str) -> str:
    """Validate decimal CSV prices without binary float conversion."""
    value = value.strip()
    if not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,12})?", value):
        raise ValueError("invalid Databento decimal price")
    price = Decimal(value)
    if not price.is_finite() or price <= 0:
        raise ValueError("invalid Databento price")
    return format(price, "f")


def normalize_csv(raw: bytes, symbol: str, *, raw_symbol: str | None = None) -> bytes:
    """Map Databento CSV columns to qualification's canonical schema.

    Databento CSV price columns are rendered in decimal price units. The
    original source bytes remain with the caller for independent hashing.
    """
    if not isinstance(raw, bytes):
        raise ValueError("raw input must be bytes")
    if contract(symbol).symbol != symbol:
        raise ValueError("symbol must be an exact dated MNQ or MGC contract")
    provider_symbol = _raw_symbol(symbol, raw_symbol)
    try:
        text = raw.decode("utf-8-sig", errors="strict")
        reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
        headers = reader.fieldnames or []
        required = {"ts_event", "symbol", "open", "high", "low", "close", "volume"}
        if len(headers) != len(set(headers)) or not required.issubset(headers):
            raise ValueError("Databento CSV is missing required columns")
        out = io.StringIO(newline="")
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(_CANONICAL_FIELDS)
        seen: set[datetime] = set()
        for row in reader:
            if None in row or any(row.get(k) is None for k in required):
                raise ValueError("malformed Databento CSV row")
            if row["symbol"].strip() != provider_symbol:
                raise ValueError("Databento returned a different symbol")
            timestamp = row["ts_event"].strip()
            if re.search(r"[.,][0-9]*[1-9]", timestamp):
                raise ValueError("sub-minute Databento event timestamp")
            try:
                at = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("invalid Databento ts_event") from exc
            at = _utc_minute(at, "ts_event")
            if at in seen:
                raise ValueError("duplicate Databento event timestamp")
            seen.add(at)
            volume_text = row["volume"].strip()
            if not re.fullmatch(r"[0-9]+", volume_text) or int(volume_text) <= 0:
                raise ValueError("invalid Databento volume")
            writer.writerow([at.isoformat(), symbol,
                             *(_price_text(row[k]) for k in ("open", "high", "low", "close")),
                             str(int(volume_text))])
        if not seen:
            raise ValueError("Databento returned no bars")
        return out.getvalue().encode("utf-8")
    except (csv.Error, UnicodeError, KeyError, AttributeError, TypeError) as exc:
        raise ValueError("invalid Databento CSV") from exc


def _fixed_price(value: object) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("live Databento OHLC values must be fixed-point integers")
    price = Decimal(value) / _DBN_PRICE_SCALE
    if price <= 0:
        raise ValueError("live Databento price must be positive")
    return price


def live_bars(client: object, symbol: str, *, raw_symbol: str | None = None,
              max_staleness_seconds: float = 120,
              stop_event: threading.Event | None = None,
              now=None) -> Iterator[Bar]:
    """Yield completed, contiguous bars from an exact dated live subscription.

    Normal stream termination is treated as disconnect. Set ``stop_event`` to
    request clean shutdown; closing the generator also stops the client.
    """
    provider_symbol = _raw_symbol(symbol, raw_symbol)
    if isinstance(max_staleness_seconds, bool) or not isinstance(max_staleness_seconds, (int, float)) or max_staleness_seconds <= 0:
        raise ValueError("max_staleness_seconds must be positive")
    if max_staleness_seconds != max_staleness_seconds or max_staleness_seconds == float("inf"):
        raise ValueError("max_staleness_seconds must be finite")
    now = now or (lambda: datetime.now(UTC))
    subscribe = getattr(client, "subscribe", None)
    if not callable(subscribe):
        raise RuntimeError("Databento Live client does not expose subscribe")
    subscribe(dataset=DATASET, schema=SCHEMA, symbols=provider_symbol, stype_in="raw_symbol")
    iterator = iter(client)
    id_to_symbol: dict[int, str] = {}
    previous: datetime | None = None
    try:
        for record in iterator:
            if stop_event is not None and stop_event.is_set():
                return
            name = type(record).__name__.lower()
            if "error" in name or "error" in str(getattr(record, "code", "")).lower():
                raise RuntimeError("Databento live stream reported an error")
            if "symbolmapping" in name or (hasattr(record, "stype_in_symbol") and hasattr(record, "instrument_id")):
                in_symbol = getattr(record, "stype_in_symbol", None)
                out_symbol = getattr(record, "stype_out_symbol", None)
                instrument_id = getattr(record, "instrument_id", None)
                # Live mappings always resolve to the raw symbol, unlike historical ones.
                if (in_symbol != provider_symbol or out_symbol != provider_symbol
                        or type(instrument_id) is not int or instrument_id <= 0):
                    raise RuntimeError("Databento live symbol mapping does not match the requested contract")
                if id_to_symbol and instrument_id not in id_to_symbol:
                    raise RuntimeError("Unexpected instrument change during a single contract stream")
                id_to_symbol[instrument_id] = symbol
                continue
            if not all(hasattr(record, key) for key in ("ts_event", "instrument_id", "open", "high", "low", "close", "volume")):
                continue
            instrument_id = record.instrument_id
            if id_to_symbol.get(instrument_id) != symbol:
                raise RuntimeError("live bar arrived without verified requested-symbol mapping")
            timestamp_ns = getattr(record, "ts_event")
            if isinstance(timestamp_ns, bool) or not isinstance(timestamp_ns, int):
                raise RuntimeError("Databento live timestamp must be integer nanoseconds")
            minute_ns = 60_000_000_000
            if timestamp_ns % minute_ns:
                raise RuntimeError("Databento live timestamp is not minute aligned")
            at = datetime.fromtimestamp(timestamp_ns // 1_000_000_000, UTC)
            at = _utc_minute(at, "live ts_event")
            observed = now()
            if (not isinstance(observed, datetime) or observed.tzinfo is None
                    or observed.utcoffset() != timedelta(0)):
                raise RuntimeError("live clock must return timezone-aware UTC")
            age = (observed.astimezone(UTC) - (at + MINUTE)).total_seconds()
            if age > max_staleness_seconds or age < 0:
                raise RuntimeError("Databento live bar is stale or unfinished")
            if previous is not None and at != previous + MINUTE:
                raise RuntimeError("Databento live stream has a duplicate or missing minute")
            prices = [_fixed_price(getattr(record, key)) for key in ("open", "high", "low", "close")]
            ticks = [contract(symbol).price_to_ticks(format(value, "f")) for value in prices]
            volume = getattr(record, "volume")
            if isinstance(volume, bool) or not isinstance(volume, int) or volume <= 0:
                raise RuntimeError("Databento live bar has invalid volume")
            if not (ticks[2] <= min(ticks[0], ticks[3]) <= max(ticks[0], ticks[3]) <= ticks[1]):
                raise RuntimeError("Databento live bar has inconsistent OHLC")
            previous = at
            yield Bar(at, symbol, *ticks)
        if stop_event is None or not stop_event.is_set():
            raise RuntimeError("Databento live stream disconnected")
    except (ValueError, TypeError, AttributeError) as exc:
        raise RuntimeError("invalid Databento live record") from exc
    finally:
        stop = getattr(client, "stop", None)
        if callable(stop):
            stop()
