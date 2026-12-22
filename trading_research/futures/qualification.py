"""Offline qualification of one minute futures OHLCV sessions.

``qualify_csv`` returns a :class:`QualificationResult`. Accepted results contain
immutable replay ``Bar`` objects and a SHA-256 provenance record. Rejected input
returns no bars and a quarantine reason, while retaining the raw byte hash.
No files, providers, calendars, or services are accessed here.

``opening_range_targets`` returns one signed integer target per input bar. Each
target is known at that bar's close: the first close outside the frozen opening
range selects +1 or -1, held through the remaining bars; otherwise it is 0.
"""

from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from .contracts import contract
from .replay import Bar

MINUTE = timedelta(minutes=1)
FIELDS = ("timestamp", "symbol", "open", "high", "low", "close", "volume")


@dataclass(frozen=True, slots=True)
class QualificationResult:
    accepted: bool
    bars: tuple[Bar, ...]
    provenance: dict[str, str]
    quarantine_reason: str | None = None


def _utc_minute(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError(f"{name} must be timezone-aware UTC")
    value = value.astimezone(UTC)
    if value.second or value.microsecond:
        raise ValueError(f"{name} must be aligned to a UTC minute")
    return value


def qualify_csv(raw: bytes, *, symbol: str, start: datetime, cutoff: datetime,
                protected_from: datetime, source: str, revision: str) -> QualificationResult:
    """Validate an exact UTC minute session; rejected payloads are quarantined.

    The caller owns storage of the original bytes and returned metadata. A
    protected interval begins at ``protected_from`` and is never admitted.
    """
    digest = hashlib.sha256(raw).hexdigest() if isinstance(raw, bytes) else ""
    provenance = {"sha256": digest, "symbol": str(symbol), "source": str(source),
                  "revision": str(revision), "transform": "futures-minute-qualification-1"}
    try:
        if not isinstance(raw, bytes):
            raise ValueError("raw input must be bytes")
        if not isinstance(source, str) or not source.strip() or not isinstance(revision, str) or not revision.strip():
            raise ValueError("source and revision metadata are required")
        start = _utc_minute(start, "start")
        cutoff = _utc_minute(cutoff, "cutoff")
        protected_from = _utc_minute(protected_from, "protected_from")
        if cutoff < start:
            raise ValueError("cutoff precedes start")
        if start >= protected_from or cutoff >= protected_from:
            raise ValueError("session overlaps protected period")
        provenance.update(start=start.isoformat(), cutoff=cutoff.isoformat(),
                          protected_from=protected_from.isoformat())
        spec = contract(symbol)
        if not symbol or spec.symbol != symbol:
            raise ValueError("unknown or mismatched contract symbol")
        text = raw.decode("utf-8-sig", errors="strict")
        reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
        headers = reader.fieldnames or []
        if len(headers) != len(set(headers)) or tuple(headers) != FIELDS:
            raise ValueError("CSV header must be exactly timestamp,symbol,open,high,low,close,volume")

        expected_count = int((cutoff - start) / MINUTE) + 1
        bars: list[Bar] = []
        for line, row in enumerate(reader, start=2):
            if None in row or any(row.get(k) is None or not row[k].strip() for k in FIELDS):
                raise ValueError(f"row {line}: missing or extra field")
            stamp_text = row["timestamp"].strip()
            try:
                at = datetime.fromisoformat(stamp_text.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError(f"row {line}: invalid timestamp") from exc
            if at.tzinfo is None or at.utcoffset() != timedelta(0):
                raise ValueError(f"row {line}: timestamp must have UTC offset")
            at = at.astimezone(UTC)
            if at.second or at.microsecond:
                raise ValueError(f"row {line}: timestamp is not minute aligned")
            if row["symbol"].strip() != symbol:
                raise ValueError(f"row {line}: symbol mismatch")
            if at != start + (len(bars) * MINUTE):
                raise ValueError(f"row {line}: duplicate, unordered, out-of-window, or missing minute")
            try:
                o, h, l, c = (spec.price_to_ticks(row[k].strip()) for k in ("open", "high", "low", "close"))
                volume_text = row["volume"].strip()
                volume = int(volume_text)
                if str(volume) != volume_text or volume <= 0:
                    raise ValueError("replay requires positive whole volume")
            except (TypeError, ValueError, ArithmeticError) as exc:
                raise ValueError(f"row {line}: invalid/off-tick price or volume: {exc}") from exc
            if not (l <= min(o, c) <= max(o, c) <= h):
                raise ValueError(f"row {line}: inconsistent OHLC")
            bars.append(Bar(at, symbol, o, h, l, c))
        if len(bars) != expected_count:
            raise ValueError(f"expected exactly {expected_count} minute bars; received {len(bars)}")
        return QualificationResult(True, tuple(bars), provenance)
    except (ValueError, UnicodeError, csv.Error, AttributeError, TypeError) as exc:
        return QualificationResult(False, (), provenance, str(exc))


def opening_range_targets(bars: list[Bar] | tuple[Bar, ...], minutes: int = 5) -> list[int]:
    """Emit close-time targets using a frozen first-N-bar opening range."""
    if not isinstance(minutes, int) or isinstance(minutes, bool) or minutes <= 0:
        raise ValueError("minutes must be a positive integer")
    if len(bars) < minutes:
        raise ValueError("bars do not cover the opening range")
    for i, bar in enumerate(bars):
        if bar.at.tzinfo is None or bar.at.utcoffset() != timedelta(0):
            raise ValueError("bar timestamp must be timezone-aware UTC")
        if i and (bar.symbol != bars[0].symbol or bar.at != bars[i - 1].at + MINUTE):
            raise ValueError("bars must be one symbol on a contiguous UTC minute grid")
    range_high = max(b.high_ticks for b in bars[:minutes])
    range_low = min(b.low_ticks for b in bars[:minutes])
    side = 0
    targets = []
    for i, bar in enumerate(bars):
        if i >= minutes and side == 0:
            if bar.close_ticks > range_high:
                side = 1
            elif bar.close_ticks < range_low:
                side = -1
        targets.append(side)
    return targets
