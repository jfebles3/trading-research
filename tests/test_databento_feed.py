"""Offline fakes for the Databento futures boundary; no SDK/network needed."""

import csv
import io
from pathlib import Path
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trading_research.futures.databento_feed import download, estimate, live_bars, normalize_csv
from trading_research.futures.qualification import qualify_csv


START = datetime(2025, 1, 2, 14, 30, tzinfo=UTC)
SYMBOL = "MNQH25"
RAW_SYMBOL = "MNQH5"


def databento_csv(rows, *, symbol=RAW_SYMBOL):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["ts_event", "rtype", "publisher_id", "instrument_id", "symbol",
                     "open", "high", "low", "close", "volume"])
    for at, o, h, l, c, volume in rows:
        writer.writerow([at.isoformat(), 33, 1, 1001, symbol, o, h, l, c, volume])
    return stream.getvalue().encode()


class Result:
    def __init__(self, raw):
        self.raw = raw

    def to_csv(self, path, **kwargs):
        Path(path).write_bytes(self.raw)


class FakeHistorical:
    def __init__(self, cost="0.02", raw=None):
        self.cost = cost
        self.raw = raw or databento_csv([(START, "100.00", "100.50", "99.75", "100.25", 12)])
        self.cost_calls = []
        self.download_calls = []
        self.metadata = self
        self.timeseries = self

    def get_cost(self, **kwargs):
        self.cost_calls.append(kwargs)
        return self.cost

    def get_range(self, **kwargs):
        self.download_calls.append(kwargs)
        return Result(self.raw)


class SymbolMappingMsg:
    def __init__(self, instrument_id=1001, symbol=RAW_SYMBOL):
        self.instrument_id = instrument_id
        self.stype_in_symbol = symbol
        self.stype_out_symbol = symbol


class OHLCVMsg:
    def __init__(self, at, *, instrument_id=1001, values=(100, 100.5, 99.75, 100.25), volume=12):
        self.ts_event = int(at.timestamp() * 1_000_000_000)
        self.instrument_id = instrument_id
        self.open, self.high, self.low, self.close = [int(Decimal(str(x)) * 1_000_000_000) for x in values]
        self.volume = volume


class FakeLive:
    def __init__(self, records):
        self.records = records
        self.subscriptions = []
        self.stopped = False

    def subscribe(self, **kwargs):
        self.subscriptions.append(kwargs)

    def __iter__(self):
        return iter(self.records)

    def stop(self):
        self.stopped = True


class StopAfterBar(FakeLive):
    def __init__(self, records, stop_event):
        super().__init__(records)
        self.stop_event = stop_event

    def __iter__(self):
        yield from self.records
        self.stop_event.set()


class DatabentoFeedTests(unittest.TestCase):
    def test_estimate_uses_exact_dataset_symbol_and_inclusive_cutoff_as_exclusive_end(self):
        client = FakeHistorical()
        self.assertEqual(estimate(client, SYMBOL, START, START, raw_symbol=RAW_SYMBOL), Decimal("0.02"))
        self.assertEqual(client.cost_calls[0], {
            "dataset": "GLBX.MDP3", "start": START, "end": START + timedelta(minutes=1),
            "symbols": RAW_SYMBOL, "schema": "ohlcv-1m", "stype_in": "raw_symbol"})

    def test_download_rechecks_cost_and_emits_qualification_csv(self):
        client = FakeHistorical()
        result = download(client, SYMBOL, START, START, max_cost=Decimal("0.02"), raw_symbol=RAW_SYMBOL)
        self.assertEqual(len(client.cost_calls), 1)
        self.assertEqual(client.download_calls[0]["symbols"], RAW_SYMBOL)
        self.assertNotIn("stype_out", client.download_calls[0])
        qualified = qualify_csv(result, symbol=SYMBOL, start=START, cutoff=START,
                                protected_from=START + timedelta(days=1),
                                source="databento", revision="recorded-externally")
        self.assertTrue(qualified.accepted, qualified.quarantine_reason)

    def test_cost_limit_and_provider_failure_fail_closed(self):
        client = FakeHistorical(cost="0.03")
        with self.assertRaises(PermissionError):
            download(client, SYMBOL, START, START, max_cost=Decimal("0.02"))
        self.assertEqual(client.download_calls, [])
        client.cost = "NaN"
        with self.assertRaises(ValueError):
            estimate(client, SYMBOL, START, START)
        with self.assertRaises(ValueError):
            estimate(FakeHistorical(), "MNQH5", START, START)
        with self.assertRaises(ValueError):
            estimate(FakeHistorical(), SYMBOL, START.replace(tzinfo=None), START)

    def test_normalize_checks_mapping_timestamps_and_required_fields(self):
        raw = databento_csv([(START, "100", "100.50", "99.75", "100.25", "12")])
        normalized = normalize_csv(raw, SYMBOL, raw_symbol=RAW_SYMBOL)
        self.assertIn(b"2025-01-02T14:30:00+00:00,MNQH25,100,100.50,99.75,100.25,12", normalized)
        with self.assertRaisesRegex(ValueError, "different symbol"):
            normalize_csv(databento_csv([(START, "100", "101", "99", "100", 1)], symbol="MNQH6"), SYMBOL, raw_symbol=RAW_SYMBOL)
        with self.assertRaises(ValueError):
            normalize_csv(b"ts_event,symbol,open,high,low,close,volume\n", SYMBOL)
        with self.assertRaises(ValueError):
            normalize_csv(databento_csv([(START.replace(tzinfo=None), "100", "101", "99", "100", 1)]), SYMBOL)
        with self.assertRaises(ValueError):
            normalize_csv(databento_csv([(START, "0", "101", "99", "100", 1)]), SYMBOL)
        with self.assertRaises(ValueError):
            normalize_csv(databento_csv([(START, "100", "101", "99", "100", -1)]), SYMBOL)

    def test_live_subscription_maps_short_raw_symbol_and_yields_completed_bar(self):
        import threading

        at = START.replace(year=2025)
        stop_event = threading.Event()
        client = StopAfterBar([SymbolMappingMsg(), OHLCVMsg(at)], stop_event)
        bars = list(live_bars(client, SYMBOL, raw_symbol=RAW_SYMBOL,
                              now=lambda: at + timedelta(minutes=1), stop_event=stop_event))
        self.assertEqual(client.subscriptions[0], {
            "dataset": "GLBX.MDP3", "schema": "ohlcv-1m", "symbols": RAW_SYMBOL,
            "stype_in": "raw_symbol"})
        self.assertEqual((bars[0].symbol, bars[0].open_ticks, bars[0].close_ticks), (SYMBOL, 400, 401))
        self.assertTrue(client.stopped)

    def test_live_bad_mapping_stale_gap_and_disconnect_stop_fail_closed(self):
        scenarios = [
            ([SymbolMappingMsg(symbol="MNQH6")], START + timedelta(minutes=1), "mapping"),
            ([SymbolMappingMsg(), OHLCVMsg(START)], START + timedelta(minutes=10), "stale"),
            ([SymbolMappingMsg(), OHLCVMsg(START), OHLCVMsg(START + timedelta(minutes=2))],
             START + timedelta(minutes=3), "missing minute"),
            ([SymbolMappingMsg(), OHLCVMsg(START)], START + timedelta(minutes=1), "disconnected"),
        ]
        for records, current, reason in scenarios:
            with self.subTest(reason=reason):
                client = FakeLive(records)
                with self.assertRaisesRegex(RuntimeError, reason):
                    list(live_bars(client, SYMBOL, raw_symbol=RAW_SYMBOL, now=lambda: current))
                self.assertTrue(client.stopped)

    def test_installed_sdk_dbn_records_are_accepted_offline(self):
        try:
            import databento as db
        except ImportError:
            self.skipTest("optional Databento SDK is not installed")
        mapping = db.SymbolMappingMsg(1, 1001, 0, db.SType.RAW_SYMBOL, RAW_SYMBOL,
                                      db.SType.RAW_SYMBOL, RAW_SYMBOL, 0, 2**64 - 1)
        record = db.OHLCVMsg(33, 1, 1001, int(START.timestamp()) * 1_000_000_000,
                             100_000_000_000, 100_500_000_000, 99_750_000_000,
                             100_250_000_000, 12)
        stop_event = __import__("threading").Event()
        client = StopAfterBar([mapping, record], stop_event)
        bars = list(live_bars(client, SYMBOL, raw_symbol=RAW_SYMBOL,
                              now=lambda: START + timedelta(minutes=1), stop_event=stop_event))
        self.assertEqual(bars[0].close_ticks, 401)


if __name__ == "__main__":
    unittest.main()
