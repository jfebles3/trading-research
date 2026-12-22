"""Synthetic ticks and temporary directories only. No price here is market data."""
import contextlib
import io
import json
import lzma
import os
import struct
import threading
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from trading_research.xauusd import feed
from trading_research.xauusd.market import M5, load as load_csv

T0 = datetime(2019, 3, 4, 13, tzinfo=UTC)
MS0 = (T0 - feed.EPOCH) // timedelta(milliseconds=1)
FIVE = 300_000
NOW = datetime(2020, 1, 1, tzinfo=UTC)
REAL = {"retrieved_at": "2020-01-01T00:00:00Z", "entitlement": "unverified: test fixture"}
DUKA, OANDA = feed.CALENDARS["dukascopy-bi5"], feed.CALENDARS["oanda-v20"]


def stamp(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def tick_rows(buckets, start=T0, bump=None):
    """One tick per bucket at +10 s: bid 1000+i, ask 1000.4+i, so mid 1000.2+i."""
    return [((start + i * M5 + timedelta(seconds=10)), 1000 + i + (bump if bump == i else 0),
             1000.4 + i + (bump if bump == i else 0)) for i in buckets]


def write_ticks(folder, rows, name="ticks.csv", header="timestamp,bid,ask"):
    path = Path(folder) / name
    body = "".join(f"{t.strftime('%Y-%m-%dT%H:%M:%S.000Z') if isinstance(t, datetime) else t},{b},{a}\n"
                   for t, b, a in rows)
    path.write_text(f"{header}\n{body}")
    return path


def oanda(folder, rows, name="oanda.json", instrument="XAU_USD"):
    candles = [{"complete": c, "volume": 7, "time": t, "mid": {"o": str(o), "h": str(h), "l": str(l), "c": str(cl)}}
               for t, o, h, l, cl, c in rows]
    path = Path(folder) / name
    path.write_text(json.dumps({"instrument": instrument, "granularity": "M5", "candles": candles}))
    return path


def bi5(folder, records, name="13h_ticks.bi5"):
    raw = b"".join(struct.pack(">IIIff", *r) for r in records)
    path = Path(folder) / name
    path.write_bytes(lzma.compress(raw, format=lzma.FORMAT_ALONE))
    return path


def run(root, path, provider="dukascopy-csv", **kw):
    return feed.import_dataset(root, provider, [(path, kw.pop("params", {}))], now=NOW, **{**REAL, **kw})


def candle(t, price=1300.0):
    return feed.Candle(t, price, price + .1, price - .1, price, 1, .4, .4)


class Normalize(unittest.TestCase):
    def test_hand_calculated_midpoint_ohlc(self):
        ms = [MS0 + s * 1000 for s in (10, 60, 120, 200, 310)]
        quotes = [(1000.0, 1000.4), (1001.0, 1001.2), (999.0, 999.6), (1000.2, 1000.6), (1005.0, 1005.2)]
        candles, find = feed.normalize((m, b, a) for m, (b, a) in zip(ms, quotes))
        self.assertEqual(len(candles), 1)
        c = candles[0]
        # mids 1000.2, 1001.1, 999.3, 1000.4: first, max, min, last
        self.assertEqual((c.time, c.open, c.high, c.low, c.close), (T0, 1000.2, 1001.1, 999.3, 1000.4))
        self.assertEqual((c.ticks, c.spread_mean, c.spread_max), (4, 0.4, 0.6))
        self.assertEqual(find["incomplete_candles"], 1)

    def test_declared_coverage_completes_the_final_bucket(self):
        rows = [(MS0 + i * FIVE + 1, 1000.0, 1000.2) for i in range(12)]
        hour = [(MS0, MS0 + 3_600_000)]
        candles, find = feed.normalize(rows, hour)
        self.assertEqual((len(candles), find["incomplete_candles"]), (12, 0))
        candles, find = feed.normalize(rows, [(MS0, MS0 + 3_300_000)])  # coverage stops before the :55 bucket
        self.assertEqual((len(candles), find["incomplete_bucket"]), (11, stamp(T0 + 11 * M5)))

    def test_completeness_drops_final_bucket_only(self):
        rows = [(MS0 + i * FIVE + 1, 1000.0, 1000.2) for i in range(4)]
        candles, find = feed.normalize(rows)
        self.assertEqual([c.time for c in candles], [T0 + i * M5 for i in range(3)])
        self.assertEqual(find["incomplete_candles"], 1)

    def test_rejections_are_counted(self):
        rows = [(MS0 + 1, 1000.0, 1000.2), (MS0 + 1, 1000.0, 1000.2),      # duplicate
                (MS0 + 2, 1001.0, 1000.0),                                  # crossed
                (MS0 + 3, float("nan"), 1000.0), (MS0 + 4, 1000.0, float("inf")),
                (MS0 + 5, -1.0, 1000.0), (MS0 + 6, 0.0, 1000.0),
                (MS0 + 0, 1000.0, 1000.2),                                  # out of order
                (MS0 + FIVE, 1001.0, 1001.2), (MS0 + 2 * FIVE, 1002.0, 1002.2)]
        candles, find = feed.normalize(rows)
        self.assertEqual(find["rejected"], {"duplicate": 1, "crossed": 1, "non_finite": 2,
                                            "non_positive": 2, "out_of_order": 1})
        self.assertEqual(find["ticks_accepted"], 3)
        self.assertEqual([c.open for c in candles], [1000.1, 1001.1])

    def test_missing_interval_is_not_filled(self):
        candles, _ = feed.normalize((MS0 + i * FIVE + 5, 1000.0, 1000.2) for i in (0, 1, 4, 5))
        self.assertEqual([c.time for c in candles], [T0, T0 + M5, T0 + 4 * M5])

    def test_future_data_cannot_change_earlier_candles(self):
        rows = [(MS0 + i * FIVE + 5, 1000.0 + i, 1000.2 + i) for i in range(8)]
        first, _ = feed.normalize(rows[:5])
        later, _ = feed.normalize(rows)
        self.assertEqual(first, later[:len(first)])
        self.assertGreater(len(later), len(first))


class Importers(unittest.TestCase):
    def test_bi5_hand_built_record(self):
        with TemporaryDirectory() as d:
            path = bi5(d, [(1000, 1300500, 1300100, 1.5, 2.5), (301000, 1300700, 1300300, 1.0, 1.0)])
            ticks = feed.read_bi5(path.read_bytes(), "2019-03-04T13:00:00Z", "hour", 1000)
            self.assertEqual(ticks, [(MS0 + 1000, 1300.1, 1300.5), (MS0 + 301000, 1300.3, 1300.7)])
            candles, _ = feed.normalize(ticks)
            self.assertEqual((candles[0].open, candles[0].spread_mean), (1300.3, 0.4))
            self.assertEqual(feed.read_bi5(b"", "2019-03-04T13:00:00Z", "hour", 1000), [])

    def test_bi5_refusals(self):
        with TemporaryDirectory() as d:
            ok = bi5(d, [(1000, 1300500, 1300100, 1, 1)]).read_bytes()
            for malformed in (ok[:-1], ok + b"extra", ok + ok, b"corrupt" * 10):
                with self.assertRaisesRegex(ValueError, "LZMA"):
                    feed.read_bi5(malformed, "2019-03-04T13:00:00Z", "hour", 1000)
            with self.assertRaisesRegex(ValueError, "sanity band"):  # wrong divisor
                feed.read_bi5(ok, "2019-03-04T13:00:00Z", "hour", 100)
            with self.assertRaisesRegex(ValueError, "time base"):  # offset beyond the hour
                feed.read_bi5(bi5(d, [(3_600_000, 1300500, 1300100, 1, 1)]).read_bytes(),
                              "2019-03-04T13:00:00Z", "hour", 1000)
            with self.assertRaises(ValueError):  # base not on the hour
                feed.read_bi5(ok, "2019-03-04T13:30:00Z", "hour", 1000)
            partial = lzma.compress(b"\0" * 21, format=lzma.FORMAT_ALONE)
            with self.assertRaisesRegex(ValueError, "partial"):
                feed.read_bi5(partial, "2019-03-04T13:00:00Z", "hour", 1000)

    def test_csv_timestamp_and_identity(self):
        with TemporaryDirectory() as d:
            for bad in (write_ticks(d, [("2019-03-04T13:00:10", 1000, 1000.2)]),            # naive
                        write_ticks(d, [("1551704410", 1000, 1000.2)]),                      # epoch
                        write_ticks(d, [("2019-03-04T13:00:10Z", 1.1, 1.1002)])):            # EURUSD-like
                with self.assertRaises(ValueError):
                    feed.read_csv(bad.read_bytes())
            wrong = Path(d) / "wrong.csv"
            wrong.write_text("timestamp,bid,ask,symbol\n2019-03-04T13:00:10Z,1000,1000.2,EURUSD\n")
            with self.assertRaisesRegex(ValueError, "wrong instrument"):
                feed.read_csv(wrong.read_bytes())
            offset = write_ticks(d, [("2019-03-04T08:00:10-05:00", 1000, 1000.2)])
            self.assertEqual(feed.read_csv(offset.read_bytes())[0][0], MS0 + 10_000)

    def test_oanda_rules(self):
        t = "2019-03-04T13:00:00.000000000Z"
        with TemporaryDirectory() as d:
            ok = oanda(d, [(t, 1000, 1001, 999, 1000.5, True), ("2019-03-04T13:05:00.000000000Z", 1, 1, 1, 1, False)])
            candles, find = feed.read_oanda(ok.read_bytes())
            self.assertEqual([(c.time, c.close, c.ticks) for c in candles], [(T0, 1000.5, 7)])
            self.assertEqual(find["incomplete_dropped"], 1)
            self.assertIsNone(candles[0].spread_mean)
            for bad in (oanda(d, [(t, 1000, 999, 998, 1000.5, True)]),                          # high below low
                        oanda(d, [(t, "nan", "nan", "nan", "nan", True)]),                      # non-finite
                        oanda(d, [("1551704400.000000000", 1000, 1001, 999, 1000, True)]),      # epoch time
                        oanda(d, [("2019-03-04T13:02:00Z", 1000, 1001, 999, 1000, True)]),      # off grid
                        oanda(d, [(t, 1000, 1001, 999, 1000, True)], instrument="EUR_USD"),     # identity
                        oanda(d, [(t, 1.1, 1.2, 1.0, 1.1, True)])):                             # wrong scale
                with self.assertRaises(ValueError):
                    feed.read_oanda(bad.read_bytes())


class Calendars(unittest.TestCase):
    """Expected values below are UTC literals worked out by hand: New York is UTC-5 until 2019-03-10 02:00
    and from 2019-11-03 02:00, UTC-4 between. They do not call the calendar to produce the answer."""

    def reasons(self, cal, *times):
        return [cal.reason(datetime.fromisoformat(t + "+00:00")) for t in times]

    def test_dukascopy_march_dst(self):
        # Friday 17:00 New York closes the week, Sunday 18:00 New York opens it.
        self.assertEqual(self.reasons(DUKA, "2019-03-08T21:55:00", "2019-03-08T22:00:00",   # Fri 16:55 / 17:00 EST
                                      "2019-03-10T21:55:00", "2019-03-10T22:00:00",         # Sun 17:55 / 18:00 EDT
                                      "2019-03-03T22:55:00", "2019-03-03T23:00:00"),        # Sun 17:55 / 18:00 EST
                         [None, "weekend", "weekend", None, "weekend", None])
        self.assertEqual(self.reasons(DUKA, "2019-03-07T22:00:00", "2019-03-07T22:55:00", "2019-03-07T23:00:00",
                                      "2019-03-11T21:00:00", "2019-03-11T21:55:00", "2019-03-11T22:00:00"),
                         ["daily_break", "daily_break", None, "daily_break", "daily_break", None])

    def test_dukascopy_november_dst(self):
        self.assertEqual(self.reasons(DUKA, "2019-11-01T20:55:00", "2019-11-01T21:00:00",   # Fri 16:55 / 17:00 EDT
                                      "2019-11-03T22:55:00", "2019-11-03T23:00:00"),        # Sun 17:55 / 18:00 EST
                         [None, "weekend", "weekend", None])

    def test_oanda_break_and_week_open(self):
        # break 16:59-18:05 New York, week opens Sunday 18:05
        self.assertEqual(self.reasons(OANDA, "2019-03-11T20:55:00", "2019-03-11T21:00:00",  # Mon 16:55 / 17:00 EDT
                                      "2019-03-11T22:00:00", "2019-03-11T22:05:00",         # Mon 18:00 / 18:05 EDT
                                      "2019-03-08T21:55:00", "2019-03-08T22:00:00",         # Fri 16:55 / 17:00 EST
                                      "2019-03-10T22:00:00", "2019-03-10T22:05:00",         # Sun 18:00 / 18:05 EDT
                                      "2019-11-03T23:00:00", "2019-11-03T23:05:00"),        # Sun 18:00 / 18:05 EST
                         [None, "daily_break", "daily_break", None, None, "weekend", "weekend", None,
                          "weekend", None])

    def test_weekend_gap_lengths_follow_dst(self):
        for a, b, slots in (("2019-03-08T21:55", "2019-03-10T22:00", 576),    # Fri 22:00Z to Sun 22:00Z, 48 h
                            ("2019-11-01T20:55", "2019-11-03T23:00", 600)):   # Fri 21:00Z to Sun 23:00Z, 50 h
            report = feed.analyze([candle(datetime.fromisoformat(a + ":00+00:00")),
                                   candle(datetime.fromisoformat(b + ":00+00:00"))], DUKA)
            self.assertEqual([(g["reason"], g["slots"]) for g in report["gaps"]], [("weekend", slots)])

    def test_holidays_are_configurable(self):
        cal = feed.Calendar(holidays=[("2019-12-25T00:00:00+00:00", "2019-12-26T00:00:00+00:00", "Christmas")])
        self.assertEqual(cal.reason(datetime(2019, 12, 25, 12, tzinfo=UTC)), "holiday")
        self.assertIsNone(DUKA.reason(datetime(2019, 12, 25, 12, tzinfo=UTC)))
        self.assertNotEqual(cal.label(), DUKA.label())

    def test_calendars_are_per_provider_versioned_and_unverified(self):
        self.assertNotEqual(DUKA.label(), OANDA.label())
        self.assertIs(feed.CALENDARS["dukascopy-csv"], DUKA)
        for cal in (DUKA, OANDA):
            self.assertTrue(cal.facts and all(f["verified"] is False and f["source"] for f in cal.facts))
            self.assertIn("tzdata", cal.label())
            self.assertEqual(cal.params()["tzdata"], feed.tzdata_version())

    def test_unexplained_gap_stale_and_jump_flags(self):
        times = [datetime(2019, 3, 5, 10, tzinfo=UTC) + i * M5 for i in range(30)]
        candles = [candle(t) for t in times[:3]] + [candle(t) for t in times[5:]]   # two slots missing
        flat = [feed.Candle(t, 1300, 1300, 1300, 1300) for t in times[5:19]]        # 14 identical flat bars
        spike = feed.Candle(times[19], 1300, 1320, 1300, 1319)                      # 1.5% jump, kept
        report = feed.analyze(candles[:3] + flat + [spike], DUKA)
        self.assertEqual([(g["reason"], g["slots"]) for g in report["gaps"]], [("unexplained", 2)])
        self.assertEqual([(s["candles"], s["price"]) for s in report["stale_runs"]], [(14, 1300)])
        self.assertEqual([j["time"] for j in report["jumps"]], [stamp(times[19])])
        self.assertEqual(report["summary"]["candles"], 18)
        self.assertEqual([j["kind"] for j in report["jumps"]], ["jump"])

    def test_jump_across_a_closure_is_flagged_not_removed(self):
        before, after = datetime(2019, 3, 8, 21, 55, tzinfo=UTC), datetime(2019, 3, 10, 22, tzinfo=UTC)
        report = feed.analyze([candle(before, 1300.0), candle(after, 1330.0)], DUKA)  # +2.3% over the weekend
        self.assertEqual([(j["time"], j["kind"]) for j in report["jumps"]], [(stamp(after), "gap_jump")])
        self.assertEqual((report["summary"]["candles"], report["summary"]["gap_jumps"]), (2, 1))
        self.assertEqual([g["reason"] for g in report["gaps"]], ["weekend"])


class Cache(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name) / "cache"
        self.src = Path(self.tmp.name) / "src"
        self.src.mkdir()
        self.addCleanup(self.tmp.cleanup)

    def folder(self, provider="dukascopy-csv"):
        return feed.dataset_dir(self.root, "XAUUSD", provider)

    def versions(self, provider="dukascopy-csv"):
        return sorted(p.name for p in (self.folder(provider) / "versions").iterdir())

    def test_import_manifest_and_engine_compatibility(self):
        path = write_ticks(self.src, tick_rows(range(8)))
        result = run(self.root, path, note="owner licence on file")
        self.assertEqual((result["status"], result["added"]), ("created", 7))
        self.assertEqual(len(result["warnings"]), 1)  # the final :35 bucket has no later tick and no coverage
        self.assertIn(stamp(T0 + 7 * M5), result["warnings"][0])
        manifest, candles = feed.load(self.root, "XAUUSD", "dukascopy-csv")
        for key in ("provider", "instrument", "asset_class", "quote_currency", "units", "interval",
                    "quote_convention", "timestamp_convention", "source_timezone", "imported_at",
                    "dataset_version", "coverage", "source_files", "data_sha256", "transform_version",
                    "calendar_version", "missing_intervals", "quality_findings", "revision_history",
                    "entitlement_note", "synthetic", "instrument_facts", "entitlement", "retrieved_at",
                    "calendar_selection", "tzdata"):
            self.assertIn(key, manifest)
        self.assertEqual((manifest["entitlement"], manifest["retrieved_at"], manifest["calendar_selection"]),
                         (REAL["entitlement"], REAL["retrieved_at"], "provider default"))
        self.assertIn("dukascopy-gold-cal-1", manifest["calendar_version"])
        self.assertIn("tzdata", manifest["calendar_version"])
        self.assertTrue(manifest["instrument_facts"] and
                        all(f["verified"] is False for f in manifest["instrument_facts"].values()))
        self.assertEqual(manifest["source_files"][0]["sha256"], feed.sha(path.read_bytes()))
        self.assertEqual((manifest["synthetic"], manifest["entitlement_note"]), (False, "owner licence on file"))
        self.assertEqual(feed.read_raw(self.root, manifest["source_files"][0]["sha256"]), path.read_bytes())
        self.assertEqual([c.open for c in candles], [1000.2 + i for i in range(7)])
        rows, holes = load_csv(self.folder() / "versions" / manifest["dataset_version"] / "candles.csv")
        self.assertEqual((len(rows), holes), (7, []))

    def test_identical_overlapping_imports_are_idempotent(self):
        path = write_ticks(self.src, tick_rows(range(8)))
        first = run(self.root, path)
        again = run(self.root, path)
        copy = write_ticks(self.src, tick_rows(range(8)), name="copy.csv")
        overlap = write_ticks(self.src, tick_rows(range(3, 8)), name="overlap.csv")
        self.assertEqual(again["status"], "unchanged")
        self.assertEqual(run(self.root, copy)["status"], "unchanged")
        self.assertEqual(run(self.root, overlap)["status"], "unchanged")
        self.assertEqual(self.versions(), [first["version"]])

    def test_refresh_adds_candles_and_keeps_old_version_immutable(self):
        v1 = run(self.root, write_ticks(self.src, tick_rows(range(6))))["version"]
        vdir = self.folder() / "versions" / v1
        before = {p.name: p.read_bytes() for p in vdir.iterdir()}
        with self.assertRaises(PermissionError):
            (vdir / "candles.csv").open("ab")
        v2 = run(self.root, write_ticks(self.src, tick_rows(range(4, 10)), name="more.csv"))
        self.assertEqual((v2["status"], v2["added"]), ("created", 4))
        self.assertEqual(before, {p.name: p.read_bytes() for p in vdir.iterdir()})
        old, old_candles = feed.load(self.root, "XAUUSD", "dukascopy-csv", v1)
        new, new_candles = feed.load(self.root, "XAUUSD", "dukascopy-csv")
        self.assertEqual((len(old_candles), len(new_candles)), (5, 9))
        self.assertEqual(new_candles[:5], old_candles)  # future data did not change earlier candles
        self.assertEqual((new["parent_version"], [h["version"] for h in new["revision_history"]]),
                         (v1, [v1, v2["version"]]))

    def test_conflicting_revision_is_quarantined_not_applied(self):
        v1 = run(self.root, write_ticks(self.src, tick_rows(range(8))))
        revised = write_ticks(self.src, tick_rows(range(8), bump=2), name="revised.csv")
        result = run(self.root, revised)
        self.assertEqual((result["status"], len(result["quarantined"])), ("conflicts_only", 1))
        self.assertEqual(self.versions(), [v1["version"]])
        record = json.loads(next((self.folder() / "quarantine").iterdir()).read_text())
        self.assertEqual((record["kept"]["open"], record["rejected"]["open"]), (1002.2, 1004.2))
        self.assertEqual(run(self.root, revised)["quarantined"], result["quarantined"])
        self.assertEqual(len(list((self.folder() / "quarantine").iterdir())), 1)
        self.assertEqual(feed.load(self.root, "XAUUSD", "dukascopy-csv")[1][2].open, 1002.2)

    def test_conflicts_within_oanda_files_and_missing_intervals(self):
        t = lambda i: stamp(T0 + i * M5)
        a = oanda(self.src, [(t(0), 1, 2, 1, 1.5, True), (t(3), 1, 2, 1, 1.5, True)], name="a.json")
        b = oanda(self.src, [(t(0), 1, 2, 1, 1.6, True), (t(3), 1, 2, 1, 1.5, True)], name="b.json")
        result = feed.import_dataset(self.root, "oanda-v20", [(a, {}), (b, {})], now=NOW, band=(0.5, 10), **REAL)
        manifest, candles = feed.load(self.root, "XAUUSD", "oanda-v20")
        self.assertEqual((result["status"], len(result["quarantined"]), candles[0].close), ("created", 1, 1.5))
        self.assertEqual([(g["reason"], g["slots"]) for g in manifest["missing_intervals"]], [("unexplained", 2)])
        self.assertEqual(manifest["price_construction"], "provider-native midpoint (price=M), not tick-derived")
        self.assertEqual(manifest["asset_class"], "CFD price; underlying reference unverified")
        self.assertNotIn("spot", manifest["units"] + manifest["asset_class"])
        self.assertIn("oanda-gold-cal-1", manifest["calendar_version"])
        self.assertEqual([g["start"] for g in manifest["missing_intervals"]], [stamp(T0 + M5)])

    def test_failed_import_leaves_usable_version_and_recovers(self):
        v1 = run(self.root, write_ticks(self.src, tick_rows(range(6))))["version"]
        more = write_ticks(self.src, tick_rows(range(10)), name="more.csv")
        for target in ("versions", "CURRENT"):  # fail the version rename, then the CURRENT pointer write
            real, hit = os.replace, []

            def flaky(src, dst):
                if Path(dst).name == target or Path(dst).parent.name == target:
                    hit.append(Path(dst).name)
                    raise OSError("simulated interruption")
                return real(src, dst)

            with mock.patch.object(feed.os, "replace", flaky), self.assertRaises(OSError):
                run(self.root, more)
            self.assertEqual(len(hit), 1, target)  # the intended write was the one that failed
            manifest, candles = feed.load(self.root, "XAUUSD", "dukascopy-csv")
            self.assertEqual((manifest["dataset_version"], len(candles)), (v1, 5))
            self.assertFalse(list((self.folder() / "versions").glob(".tmp-*")))
        recovered = run(self.root, more)
        self.assertEqual((recovered["status"], recovered["added"]), ("created", 4))
        self.assertEqual(feed.load(self.root, "XAUUSD", "dukascopy-csv")[0]["dataset_version"], recovered["version"])
        self.assertEqual(len(feed.load(self.root, "XAUUSD", "dukascopy-csv")[1]), 9)
        self.assertFalse(list(self.folder().glob("*.tmp")))
        self.assertEqual(feed.load(self.root, "XAUUSD", "dukascopy-csv", v1)[0]["dataset_version"], v1)

    def test_bad_input_changes_nothing(self):
        v1 = run(self.root, write_ticks(self.src, tick_rows(range(6))))["version"]
        bad = write_ticks(self.src, [("2019-03-04T13:00:10", 1000, 1000.2)], name="naive.csv")
        with self.assertRaises(ValueError):
            run(self.root, bad)
        self.assertEqual((self.versions(), feed.load(self.root, "XAUUSD", "dukascopy-csv")[0]["dataset_version"]),
                         ([v1], v1))

    def test_corruption_is_detected_on_load(self):
        run(self.root, write_ticks(self.src, tick_rows(range(6))))
        manifest, _ = feed.load(self.root, "XAUUSD", "dukascopy-csv")
        vdir = self.folder() / "versions" / manifest["dataset_version"]
        for name in ("candles.csv", "quality.json", "manifest.json"):
            path = vdir / name
            original = path.read_bytes()
            os.chmod(path, 0o644)
            path.write_bytes(original.replace(b"1", b"2", 1))
            with self.assertRaises(feed.CorruptCache, msg=name):
                feed.load(self.root, "XAUUSD", "dukascopy-csv")
            path.write_bytes(original)
            os.chmod(path, 0o444)
        feed.load(self.root, "XAUUSD", "dukascopy-csv")
        current = self.folder() / "CURRENT"
        good = current.read_bytes()
        for damaged in (b"", b"{not json", b"{}"):
            current.write_bytes(damaged)
            with self.assertRaises(feed.CorruptCache):
                feed.load(self.root, "XAUUSD", "dukascopy-csv")
            with self.assertRaises(feed.CorruptCache):  # an import must not start a fresh history
                run(self.root, write_ticks(self.src, tick_rows(range(10)), name="again.csv"))
        current.write_bytes(good)
        raw = self.root / "raw" / manifest["source_files"][0]["sha256"]
        os.chmod(raw, 0o644)
        raw.write_bytes(b"tampered")
        with self.assertRaises(feed.CorruptCache):
            feed.read_raw(self.root, manifest["source_files"][0]["sha256"])

    def test_hashes_are_deterministic(self):
        path = write_ticks(self.src, tick_rows(range(8)))
        other = Path(self.tmp.name) / "other"
        a, b = run(self.root, path), run(other, path)
        self.assertEqual((a["version"], a["data_sha256"]), (b["version"], b["data_sha256"]))
        ma = feed.load(self.root, "XAUUSD", "dukascopy-csv")[0]
        mb = feed.load(other, "XAUUSD", "dukascopy-csv")[0]
        self.assertEqual(ma["quality_sha256"], mb["quality_sha256"])
        self.assertEqual(feed.synthetic_csv(), feed.synthetic_csv())

    def test_concurrent_imports_write_once(self):
        path = write_ticks(self.src, tick_rows(range(8)))
        real, barrier, outcomes = feed.write_version, threading.Barrier(2), []

        def slow(*args):
            time.sleep(0.3)
            return real(*args)

        def worker():
            barrier.wait()
            try:
                outcomes.append(run(self.root, path)["status"])
            except feed.ImportLocked:
                outcomes.append("locked")

        with mock.patch.object(feed, "write_version", slow):
            threads = [threading.Thread(target=worker) for _ in range(2)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual(outcomes.count("created"), 1)
        self.assertIn(sorted(outcomes), (["created", "locked"], ["created", "unchanged"]))
        self.assertEqual(len(self.versions()), 1)
        with feed.locked(self.folder()):  # released: the OS lock is gone even though the file stays
            pass

    def test_held_lock_blocks_and_a_crashed_holders_leftover_does_not(self):
        path = write_ticks(self.src, tick_rows(range(8)))
        with feed.locked(self.folder()):
            with self.assertRaises(feed.ImportLocked):
                run(self.root, path)
        self.assertFalse((self.folder() / "versions").exists() and self.versions())
        (self.folder() / "LOCK").write_text("1")  # what a killed import leaves: a file, no OS lock
        self.assertEqual(run(self.root, path)["status"], "created")

    def test_cli_synthetic_and_bi5(self):
        out = io.StringIO()
        synth = Path(self.tmp.name) / "synthetic"
        with contextlib.redirect_stdout(out):
            feed.main(["synthetic", "--root", str(synth)])
            feed.main(["synthetic", "--root", str(synth)])
        statuses = [json.loads(x + "}")["status"] for x in out.getvalue().split("}\n") if x.strip()]
        self.assertEqual(statuses, ["created", "unchanged"])
        path = bi5(self.src, [(i * FIVE + 1000, 1300500, 1300100, 1, 1) for i in range(3)])
        with contextlib.redirect_stdout(io.StringIO()):
            feed.main(["import", "--provider", "dukascopy-bi5", "--divisor", "1000", "--root", str(self.root),
                       "--retrieved-at", REAL["retrieved_at"], "--entitlement", REAL["entitlement"],
                       f"{path}@2019-03-04T13:00:00Z"])
        manifest, candles = feed.load(self.root, "XAUUSD", "dukascopy-bi5")
        self.assertEqual((len(candles), manifest["entitlement"]), (3, REAL["entitlement"]))  # file covers its hour
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):  # no entitlement given
            feed.main(["import", "--provider", "dukascopy-bi5", "--divisor", "1000", "--root", str(self.root),
                       "--retrieved-at", REAL["retrieved_at"], f"{path}@2019-03-04T13:00:00Z"])
        custom = Path(self.tmp.name) / "cal.json"
        custom.write_text('{"holidays": []}')  # a calendar file must name its version
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            feed.main(["import", "--provider", "dukascopy-bi5", "--divisor", "1000", "--root", str(self.root),
                       "--retrieved-at", REAL["retrieved_at"], "--entitlement", "x", "--calendar", str(custom),
                       f"{path}@2019-03-04T13:00:00Z"])

    def test_synthetic_isolation(self):
        synth = Path(self.tmp.name) / "synthetic"
        path = write_ticks(self.src, [(f"2019-03-04T13:00:{s:02d}.000Z", 1000, 1000.2) for s in range(0, 50, 10)]
                           + [("2019-03-04T13:06:00.000Z", 1001, 1001.2)], name="s.csv")
        result = feed.import_dataset(synth, "synthetic", [(path, {})], now=NOW)
        manifest, _ = feed.load(synth, "XAUUSD", "synthetic")
        self.assertTrue(manifest["synthetic"])
        self.assertIn("SYNTHETIC", (feed.dataset_dir(synth, "XAUUSD", "synthetic") / "versions" /
                                    result["version"] / "candles.csv").read_text())
        with self.assertRaisesRegex(ValueError, "refusing"):
            feed.import_dataset(synth, "dukascopy-csv", [(path, {})], now=NOW, **REAL)
        run(self.root, path)
        with self.assertRaisesRegex(ValueError, "refusing"):
            feed.import_dataset(self.root, "synthetic", [(path, {})], now=NOW)
        self.assertNotEqual(feed.SYNTHETIC, feed.REAL)
        with self.assertRaises(ValueError):
            feed.compare(feed.load(synth, "XAUUSD", "synthetic"), feed.load(self.root, "XAUUSD", "dukascopy-csv"))

    def test_bi5_import_records_parameters(self):
        path = bi5(self.src, [(i * FIVE + 1000, 1300500 + i, 1300100 + i, 1, 1) for i in range(4)])
        params = {"base": "2019-03-04T13:00:00Z", "span": "hour", "divisor": 1000}
        result = feed.import_dataset(self.root, "dukascopy-bi5", [(path, params)], now=NOW, **REAL)
        manifest, candles = feed.load(self.root, "XAUUSD", "dukascopy-bi5")
        self.assertEqual((result["added"], manifest["source_files"][0]["params"]), (4, params))  # coverage completes :15
        self.assertEqual(candles[0].open, 1300.3)

    def test_real_import_needs_retrieval_time_and_entitlement(self):
        path = write_ticks(self.src, tick_rows(range(6)))
        for missing in ({"retrieved_at": None}, {"entitlement": None}, {"retrieved_at": "2020-01-01T00:00:00"}):
            with self.assertRaises(ValueError):
                feed.import_dataset(self.root, "dukascopy-csv", [(path, {})], now=NOW, **{**REAL, **missing})
        self.assertFalse(self.root.exists())  # refused before anything was written

    def bi5_hour(self, hour, shift=0, name=None):
        records = [(i * FIVE + 1000, 1300500 + shift + i, 1300100 + shift + i, 1, 1) for i in range(12)]
        return bi5(self.src, records, name=name or f"{hour}h_ticks.bi5"), \
            {"base": f"2019-03-04T{hour}:00:00Z", "span": "hour", "divisor": 1000}

    def test_separate_hour_imports_keep_the_boundary_candle(self):
        for hour, shift in ((13, 0), (14, 10)):  # one hour file per run
            path, params = self.bi5_hour(hour, shift)
            result = feed.import_dataset(self.root, "dukascopy-bi5", [(path, params)], now=NOW, **REAL)
            self.assertEqual(result["warnings"], [])
        _, candles = feed.load(self.root, "XAUUSD", "dukascopy-bi5")
        self.assertEqual([c.time for c in candles], [T0 + i * M5 for i in range(24)])  # both :55 candles kept

    def test_bi5_file_order_does_not_drop_ticks(self):
        (a, pa), (b, pb) = self.bi5_hour(13), self.bi5_hour(14, 10)
        forward = feed.import_dataset(self.root, "dukascopy-bi5", [(a, pa), (b, pb)], now=NOW, **REAL)
        backward = feed.import_dataset(Path(self.tmp.name) / "other", "dukascopy-bi5", [(b, pb), (a, pa)], now=NOW, **REAL)
        self.assertEqual((forward["added"], forward["data_sha256"]), (24, backward["data_sha256"]))

    def test_identical_bi5_bytes_keep_distinct_bases_in_batch_and_append(self):
        a, b, c = [self.bi5_hour(i) for i in (13, 14, 15)]
        alias = a[0], {"divisor": 1000, "span": "hour", "base": "2019-03-04T14:00:00+01:00"}
        for files, count in (([b, a, alias], 24), ([b, c], 36)):
            feed.import_dataset(self.root, "dukascopy-bi5", files, now=NOW, **REAL)
            manifest, candles = feed.load(self.root, "XAUUSD", "dukascopy-bi5")
            self.assertEqual([bar.time for bar in candles], [T0 + i * M5 for i in range(count)])
            self.assertEqual([s["params"]["base"] for s in manifest["source_files"]],
                             [stamp(T0 + timedelta(hours=i)) for i in range(count // 12)])
            self.assertEqual(len({s["sha256"] for s in manifest["source_files"]}), 1)

    def test_truncated_bi5_refresh_leaves_current_untouched(self):
        first, params = self.bi5_hour(13)
        run(self.root, first, provider="dukascopy-bi5", params=params)
        before = feed.load(self.root, "XAUUSD", "dukascopy-bi5")
        path, params = self.bi5_hour(14)
        path.write_bytes(path.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, "LZMA"):
            run(self.root, path, provider="dukascopy-bi5", params=params)
        self.assertEqual(feed.load(self.root, "XAUUSD", "dukascopy-bi5"), before)

    def test_overlapping_files_are_refused_without_a_partial_version(self):
        day = bi5(self.src, [(13 * 3_600_000 + 1000, 1300500, 1300100, 1, 1),
                             (13 * 3_600_000 + 1_800_000, 1300600, 1300200, 1, 1)], name="day.bi5")
        hour, params = self.bi5_hour(13)  # its first tick (13:00:01) precedes the day file's last (13:30)
        with self.assertRaisesRegex(ValueError, "overlapping or out-of-order"):
            feed.import_dataset(self.root, "dukascopy-bi5", [
                (day, {"base": "2019-03-04T00:00:00Z", "span": "day", "divisor": 1000}), (hour, params)],
                now=NOW, **REAL)
        self.assertFalse((self.folder("dukascopy-bi5") / "CURRENT").exists())
        first, second = write_ticks(self.src, tick_rows(range(6, 9)), name="late.csv"), \
            write_ticks(self.src, tick_rows(range(0, 3)), name="early.csv")
        with self.assertRaisesRegex(ValueError, "overlapping or out-of-order"):  # csv files listed late-first
            feed.import_dataset(self.root, "dukascopy-csv", [(first, {}), (second, {})], now=NOW, **REAL)
        self.assertFalse((self.folder() / "CURRENT").exists())

    def test_quality_report_and_provider_comparison(self):
        synth = Path(self.tmp.name) / "synthetic"
        path = Path(self.src) / "synthetic.csv"
        path.write_bytes(feed.synthetic_csv())
        feed.import_dataset(synth, "synthetic", [(path, {})], now=NOW)
        manifest, candles = feed.load(synth, "XAUUSD", "synthetic")
        vdir = feed.dataset_dir(synth, "XAUUSD", "synthetic") / "versions" / manifest["dataset_version"]
        q = json.loads((vdir / "quality.json").read_text())
        self.assertEqual(manifest["quality_findings"]["import"]["rejected"], {"crossed": 1, "duplicate": 1})
        # Hand-written from the fixture's story, not derived from the calendar: Thu and Mon/Tue 17:00-18:00 New
        # York breaks (22:00Z in EST, 21:00Z in EDT), the weekend Fri 22:00Z to Sun 22:00Z, a 09:30-09:55Z outage.
        self.assertEqual([(g["start"], g["slots"], g["reason"]) for g in q["gaps"]],
                         [("2019-03-07T22:00:00Z", 12, "daily_break"), ("2019-03-08T22:00:00Z", 576, "weekend"),
                          ("2019-03-11T21:00:00Z", 12, "daily_break"), ("2019-03-12T09:30:00Z", 6, "unexplained"),
                          ("2019-03-12T21:00:00Z", 12, "daily_break")])
        self.assertIn("synthetic-fixture-cal-1", manifest["calendar_version"])
        self.assertEqual((manifest["entitlement"], manifest["instrument_facts"]["units"]["value"]),
                         ("synthetic", "synthetic"))
        daily = {d["date"]: d for d in q["daily"]}
        self.assertEqual((daily["2019-03-07"]["expected"], daily["2019-03-07"]["present"]), (276, 276))
        self.assertEqual(daily["2019-03-12"]["absent"]["unexplained"], 6)
        self.assertEqual(q["bars_in_closure"], 0)
        self.assertEqual(sum(map(sum, q["matrix"]["present"])), len(candles))
        self.assertEqual(len(q["matrix"]["present"]), 7)
        hours = {h["hour"]: h for h in q["spread_hourly"]}
        self.assertEqual(hours["2019-03-07T08:00:00Z"]["mean"], 0.25)
        self.assertEqual(hours["2019-03-07T20:00:00Z"]["max"], 0.55)
        # provider comparison: a second real provider shifted by +0.1 on three shared candles
        run(self.root, write_ticks(self.src, tick_rows(range(5)), name="a.csv"))
        t = lambda i: stamp(T0 + i * M5)
        shifted = oanda(self.src, [(t(i), 1000.3 + i, 1001 + i, 999 + i, 1000.3 + i, True) for i in (1, 2, 3, 9)])
        feed.import_dataset(self.root, "oanda-v20", [(shifted, {})], now=NOW, band=(0.5, 10000), **REAL)
        saved = feed.compare_all(self.root, "XAUUSD", "oanda-v20")
        result = json.loads((self.root / "compare" / saved[0]).read_text())
        self.assertEqual((result["aligned"], result["max_abs"]), (3, 0.1))
        self.assertEqual({d for _, d in result["series"]}, {0.1})
        self.assertEqual(result["closes"], [[t(i), 1000.2 + i, 1000.3 + i] for i in (1, 2, 3)])
        from trading_research.dashboard import gold
        target = dict(root=self.root, provider=result["a"]["provider"], version=result["a"]["dataset_version"])
        overlay = gold.comparisons(target)[0]
        self.assertEqual([r[0] for r in overlay["closes"]], [r[0] for r in overlay["series"]])
        self.assertEqual([r[1:] for r in overlay["closes"]], [r[1:] for r in result["closes"]])
        del result["closes"]
        (self.root / "compare" / saved[0]).write_text(json.dumps(result))
        self.assertEqual(gold.comparisons(target)[0]["closes"], [])


if __name__ == "__main__":
    unittest.main()
