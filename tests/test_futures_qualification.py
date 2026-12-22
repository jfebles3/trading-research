"""Synthetic in-memory coverage for futures data qualification and OR targets."""

import csv
import hashlib
import io
import unittest
from datetime import UTC, datetime, timedelta

from trading_research.futures.qualification import opening_range_targets, qualify_csv
from trading_research.futures.replay import Bar


START = datetime(2025, 1, 2, 14, 30, tzinfo=UTC)
SYMBOL = "MNQH27"


def csv_bytes(rows, fields=("timestamp", "symbol", "open", "high", "low", "close", "volume")):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(fields)
    writer.writerows(rows)
    return stream.getvalue().encode()


def rows_for(times=None):
    times = times or [START + timedelta(minutes=i) for i in range(3)]
    return [[t.isoformat(), SYMBOL, "100.00", "100.50", "99.75", "100.25", "12"] for t in times]


def qualify(raw, **overrides):
    args = dict(symbol=SYMBOL, start=START, cutoff=START + timedelta(minutes=2),
                protected_from=START + timedelta(days=1), source="synthetic-fixture", revision="r1")
    args.update(overrides)
    return qualify_csv(raw, **args)


class FuturesQualificationTests(unittest.TestCase):
    def test_accepts_exact_session_and_records_raw_hash(self):
        raw = csv_bytes(rows_for())
        result = qualify(raw)
        self.assertTrue(result.accepted, result.quarantine_reason)
        self.assertEqual(len(result.bars), 3)
        self.assertEqual(result.bars[0], Bar(START, SYMBOL, 400, 402, 399, 401))
        self.assertEqual(result.provenance["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(result.provenance["source"], "synthetic-fixture")

    def test_supports_mgc_contract_tick_size(self):
        symbol = "MGCH27"
        rows = [[START.isoformat(), symbol, "2500.0", "2500.2", "2499.9", "2500.1", "1"]]
        result = qualify(csv_bytes(rows), symbol=symbol,
                         cutoff=START, protected_from=START + timedelta(days=1))
        self.assertTrue(result.accepted, result.quarantine_reason)
        self.assertEqual(result.bars[0].close_ticks, 25001)

    def test_quarantines_gaps_duplicates_and_wrong_window(self):
        bad_sets = [rows_for([START, START + timedelta(minutes=2), START + timedelta(minutes=3)]),
                    rows_for([START, START, START + timedelta(minutes=2)]),
                    rows_for([START - timedelta(minutes=1), START, START + timedelta(minutes=1)])]
        for rows in bad_sets:
            with self.subTest(rows=rows):
                result = qualify(csv_bytes(rows))
                self.assertFalse(result.accepted)
                self.assertEqual(result.bars, ())
                self.assertTrue(result.quarantine_reason)

    def test_quarantines_off_tick_bad_ohlc_and_bad_volume(self):
        for index, value in [(2, "100.01"), (3, "99.00"), (6, "-1"), (6, "0")]:
            rows = rows_for()
            rows[0][index] = value
            result = qualify(csv_bytes(rows))
            self.assertFalse(result.accepted)

    def test_quarantines_bad_metadata_header_and_protected_session(self):
        raw = csv_bytes(rows_for())
        self.assertFalse(qualify(raw, source=" ").accepted)
        self.assertFalse(qualify(raw, revision="").accepted)
        self.assertFalse(qualify(raw, protected_from=START + timedelta(minutes=1)).accepted)
        self.assertFalse(qualify(csv_bytes(rows_for(), fields=("time", "symbol", "open", "high", "low", "close", "volume"))).accepted)

    def test_opening_range_freezes_first_breakout_without_lookahead(self):
        bars = [Bar(START + timedelta(minutes=i), SYMBOL, 100, high, low, close)
                for i, (high, low, close) in enumerate([
                    (102, 98, 100), (103, 99, 101), (101, 97, 99), (102, 98, 100),
                    (101, 99, 100), (104, 100, 104), (110, 101, 108), (109, 100, 105)])]
        targets = opening_range_targets(bars, minutes=5)
        self.assertEqual(targets, [0, 0, 0, 0, 0, 1, 1, 1])
        changed_future = bars[:6] + [Bar(b.at, b.symbol, b.open_ticks, 999, 1, 1) for b in bars[6:]]
        self.assertEqual(opening_range_targets(changed_future, minutes=5)[:6], targets[:6])

    def test_opening_range_short_and_invalid_grid(self):
        bars = [Bar(START + timedelta(minutes=i), SYMBOL, 100, high, low, close)
                for i, (high, low, close) in enumerate([(103, 98, 100)] * 5 + [(101, 96, 97), (102, 95, 96)])]
        self.assertEqual(opening_range_targets(bars), [0, 0, 0, 0, 0, -1, -1])
        with self.assertRaises(ValueError):
            opening_range_targets(bars[:5] + [Bar(START + timedelta(minutes=8), SYMBOL, 100, 101, 99, 100)])


if __name__ == "__main__":
    unittest.main()
