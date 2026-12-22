from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from trading_research.futures import history

MINUTE = 60_000_000_000
TICK = 250_000_000


def dbn(rows):
    import databento as db
    import zstandard
    ns = rows[0][0] if rows else 0
    meta = db.Metadata("GLBX.MDP3", ns, db.SType.CONTINUOUS, db.SType.INSTRUMENT_ID, db.Schema.OHLCV_1M,
                       symbols=["NQ.v.0"], end=ns + MINUTE, mappings=[])
    body = b"".join(bytes(db.OHLCVMsg(33, 1, i, t, o, h, lo, c, 5)) for t, i, o, h, lo, c in rows)
    return zstandard.ZstdCompressor().compress(meta.encode() + body)


class Client:
    def __init__(self, files=None, fail=None):
        self.costs, self.ranges, self.resolves = [], [], []
        self.files, self.fail = files or (lambda start: b"raw " + start.encode()), fail
        self.price = Decimal("1.25")
        self.metadata = NS(get_cost=self.get_cost)
        self.timeseries = NS(get_range=self.get_range)
        self.symbology = NS(resolve=self.resolve)
        split = history.START + timedelta(days=2)
        a, b, end = history.START.isoformat(), split.isoformat(), history.PROTECTED.isoformat()
        self.continuous = {"result": {"NQ.v.0": [{"d0": a, "d1": b, "s": "100"}, {"d0": b, "d1": end, "s": "200"}]},
                           "partial": [], "not_found": [], "status": 0}
        self.raw = {"result": {"100": [{"d0": a, "d1": b, "s": "NQU4"}, {"d0": b, "d1": end, "s": "WHATEVER"}],
                               "200": [{"d0": a, "d1": b, "s": "ESU4"}, {"d0": b, "d1": end, "s": "NQU4"}]},
                    "partial": ["300"], "not_found": [], "status": 1}

    def get_cost(self, **kw):
        self.costs.append(kw)
        return self.price

    def get_range(self, **kw):
        self.ranges.append(kw)
        if self.fail and kw["start"] == self.fail:
            raise RuntimeError("network died")
        data = self.files(kw["start"])
        Path(kw["path"]).write_bytes(data)

    def resolve(self, **kw):
        self.resolves.append(kw)
        return self.continuous if kw["stype_in"] == "continuous" else self.raw


class Base(unittest.TestCase):
    start, protected = date(2024, 7, 1), date(2024, 7, 8)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "h"
        for name, value in (("START", self.start), ("PROTECTED", self.protected)):
            patcher = patch.object(history, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def archive(self, mutate=None):
        dates, opens, closes = history._sessions()
        split = history.START + timedelta(days=2)
        day = {}
        for d, o, c in zip(dates, opens.tolist(), closes.tolist()):
            iid = 100 if d < split else 200
            day[d] = [[o + i * MINUTE, iid, 80000 * TICK, 80002 * TICK, 79999 * TICK, 80001 * TICK]
                      for i in range((c - o) // MINUTE)]
        if mutate:
            mutate(day)
        rows = sorted(r for v in day.values() for r in v)
        client = Client(lambda start: dbn(rows))
        history.download(client, "MNQ", max_cost=Decimal(10), directory=self.dir)
        return client

    def loaded(self, mutate=None):
        self.archive(mutate)
        return history.load("MNQ", self.dir)


class Purchase(Base):
    def test_guard_refuses_protected_and_early(self):
        for a, b in ((history.START, history.PROTECTED + timedelta(days=1)),
                     (history.START - timedelta(days=1), history.START + timedelta(days=1))):
            with self.assertRaises(ValueError):
                history._guard(a, b)
        client = Client()
        with self.assertRaises(ValueError):
            history._cost(client, "NQ", history.START, history.PROTECTED + timedelta(days=1))
        self.assertEqual(client.costs, [])

    def test_real_chunks_cover_development_only(self):
        with patch.object(history, "START", date(2016, 12, 21)), patch.object(history, "PROTECTED", date(2024, 12, 21)):
            pieces = history.chunks()
        self.assertEqual((len(pieces), pieces[0][0], pieces[-1][1]), (8, date(2016, 12, 21), date(2024, 12, 21)))
        self.assertTrue(all(a[1] == b[0] for a, b in zip(pieces, pieces[1:])))

    def test_quote_spends_nothing(self):
        client = Client()
        q = history.quote(client, "MNQ", self.dir)
        self.assertEqual((q["total"], len(q["chunks"]), q["pending"]), (Decimal("1.25"), 1, []))
        self.assertEqual(client.costs[0]["symbols"], "NQ.v.0")
        self.assertEqual((client.ranges, client.resolves, self.dir.exists()), ([], [], False))
        self.assertEqual(history.inventory(self.dir), [])
        self.assertFalse(self.dir.exists())

    def test_cap_blocks_before_get_range(self):
        client = Client()
        with self.assertRaises(PermissionError):
            history.download(client, "MNQ", max_cost=Decimal("1.00"), directory=self.dir)
        self.assertEqual((client.ranges, self.dir.exists()), ([], False))

    def test_failure_stays_pending_and_is_never_requested_again(self):
        with patch.object(history, "START", date(2023, 7, 1)):
            client = Client(fail="2024-07-01")
            with self.assertRaises(RuntimeError):
                history.download(client, "MNQ", max_cost=Decimal(10), directory=self.dir)
            self.assertEqual([r["start"] for r in client.ranges], ["2023-07-01", "2024-07-01"])
            q = history.quote(client, "MNQ", self.dir)
            self.assertEqual((q["pending"], q["chunks"]), (["2024-07-01"], []))
            self.assertEqual(history.inventory(self.dir), [{"root": "MNQ", "ready": 1, "pending": 1, "total": 2}])
            with self.assertRaisesRegex(ValueError, "2024-07-01"):
                history.download(client, "MNQ", max_cost=Decimal(10), directory=self.dir)
            self.assertEqual(len(client.ranges), 2)
            with self.assertRaises(ValueError):
                history.load("MNQ", self.dir)

    def test_resume_downloads_only_missing(self):
        with patch.object(history, "START", date(2023, 7, 1)):
            client = Client(fail="2024-07-01")
            with self.assertRaises(RuntimeError):
                history.download(client, "MNQ", max_cost=Decimal(10), directory=self.dir)
            again = Client()
            (self.dir / "NQ_2024-07-01.dbn.zst").write_bytes(b"partial")
            with self.assertRaises(PermissionError):
                history.download(again, "MNQ", max_cost=Decimal(1), directory=self.dir, retry_pending=True)
            history.download(again, "MNQ", max_cost=Decimal(10), directory=self.dir, retry_pending=True)
            self.assertEqual([r["start"] for r in again.ranges], ["2024-07-01"])
            self.assertEqual(again.ranges[0]["stype_in"], "continuous")
            self.assertTrue((self.dir / "NQ_2023-07-01.dbn.zst").is_file())
            self.assertEqual(history.inventory(self.dir)[0]["ready"], 2)
            self.assertEqual(len(history.fingerprint("MNQ", self.dir)), 64)
            self.assertEqual(history.quote(again, "MNQ", self.dir)["total"], 0)

    def test_mapping_reused_ids_and_years(self):
        found = history.mapping(Client(), "MNQ")
        self.assertEqual([(m["id"], m["raw"], m["symbol"]) for m in found],
                         [(100, "NQU4", "MNQU24"), (200, "NQU4", "MNQU24")])
        self.assertEqual(history._micro("MNQ", "NQH7", date(2016, 12, 21)), "MNQH17")
        self.assertEqual(history._micro("MGC", "GCZ9", date(2019, 6, 3)), "MGCZ19")
        self.assertEqual(history._micro("MNQ", "NQH17", date(2016, 12, 21)), "MNQH17")
        with self.assertRaises(ValueError):
            history._micro("MNQ", "NQH7", date(2017, 6, 1))

    def test_bad_mapping_fails_before_spend(self):
        def broken(change):
            client = Client()
            change(client)
            with self.assertRaises(ValueError):
                history.download(client, "MNQ", max_cost=Decimal(10), directory=self.dir)
            self.assertEqual(client.ranges, [])

        broken(lambda c: c.raw["result"].update({"200": [{"d0": "2024-07-03", "d1": "2024-07-08", "s": "ESU4"}]}))
        broken(lambda c: c.raw["result"]["100"][0].update(s="ESU4"))
        broken(lambda c: c.continuous.update(not_found=["NQ.v.0"]))
        broken(lambda c: c.continuous["result"]["NQ.v.0"][1].update(d0="2024-07-04"))
        broken(lambda c: c.continuous["result"]["NQ.v.0"][1].update(d1="2024-07-05"))
        broken(lambda c: c.raw["result"]["100"][0].update(s="NQU9"))


class Loading(Base):
    def test_clean_days_early_close_and_types(self):
        days, rejected = self.loaded()
        self.assertEqual(rejected, [])
        self.assertEqual([(d.date, len(d.bars), d.filled) for d in days],
                         [(date(2024, 7, 1), 390, 0), (date(2024, 7, 2), 390, 0),
                          (date(2024, 7, 3), 210, 0), (date(2024, 7, 5), 390, 0)])
        bar = days[2].bars[0]
        self.assertEqual((bar.at, bar.symbol, bar.open_ticks, bar.high_ticks, bar.low_ticks, bar.close_ticks),
                         (datetime(2024, 7, 3, 13, 30, tzinfo=UTC), "MNQU24", 80000, 80002, 79999, 80001))
        self.assertIs(type(bar.open_ticks), int)
        self.assertIs(bar.at.tzinfo, UTC)
        self.assertEqual(days[2].bars[-1].at, datetime(2024, 7, 3, 16, 59, tzinfo=UTC))
        self.assertEqual(len(history.fingerprint("MNQ", self.dir)), 64)

    def test_gap_filled_causally(self):
        def drop(day):
            rows = day[date(2024, 7, 1)]
            rows[10][5] = 80003 * TICK
            rows[10][3] = 80003 * TICK
            del rows[11:13]
        days, rejected = self.loaded(drop)
        self.assertEqual((rejected, days[0].filled), ([], 2))
        flat = days[0].bars[11]
        self.assertEqual((flat.open_ticks, flat.high_ticks, flat.low_ticks, flat.close_ticks), (80003,) * 4)
        self.assertEqual(days[0].bars[12].close_ticks, 80003)
        self.assertEqual(days[0].bars[13].close_ticks, 80001)

    def test_rejections(self):
        def damage(day):
            del day[date(2024, 7, 1)][20:26]                 # run of 6
            del day[date(2024, 7, 2)][5::15]                 # more than 5% scattered
            del day[date(2024, 7, 3)][0]                     # first minute
            day[date(2024, 7, 5)][3][2] = 80001 * TICK + 7   # off tick
        days, rejected = self.loaded(damage)
        self.assertEqual(days, [])
        self.assertEqual([d for d, _ in rejected], [date(2024, 7, d) for d in (1, 2, 3, 5)])
        reasons = [r for _, r in rejected]
        self.assertIn("gap", reasons[0])
        self.assertIn("minutes missing", reasons[1])
        self.assertIn("first minute", reasons[2])
        self.assertIn("off-tick", reasons[3])

    def test_other_rejections(self):
        def damage(day):
            day[date(2024, 7, 1)][4][1] = 200                # wrong instrument
            day[date(2024, 7, 2)].insert(5, list(day[date(2024, 7, 2)][5]))   # duplicate
            day[date(2024, 7, 3)][4][4] = 80005 * TICK       # low above open
            day[date(2024, 7, 5)][4][2] = 0
        days, rejected = self.loaded(damage)
        self.assertEqual(days, [])
        self.assertEqual([r for _, r in rejected],
                         ["instrument does not match mapping", "duplicate timestamps",
                          "inconsistent OHLC", "nonpositive price"])

    def test_dst_sessions(self):
        with patch.object(history, "START", date(2024, 3, 8)), patch.object(history, "PROTECTED", date(2024, 3, 13)):
            days, rejected = self.loaded()
        self.assertEqual(rejected, [])
        self.assertEqual([d.bars[0].at.hour for d in days], [14, 13, 13])
        self.assertEqual([d.bars[0].at.minute for d in days], [30, 30, 30])

    def test_altered_file_refused(self):
        self.archive()
        with open(self.dir / "NQ_2024-07-01.dbn.zst", "ab") as f:
            f.write(b"x")
        with self.assertRaisesRegex(ValueError, "altered"):
            history.load("MNQ", self.dir)
        with self.assertRaises(ValueError):
            history.load("MGC", self.dir)

    def test_protected_rows_refused(self):
        def leak(day):
            ts = int(datetime(2024, 7, 8, tzinfo=UTC).timestamp()) * 1_000_000_000
            day[date(2024, 7, 5)].append([ts, 200, 80000 * TICK, 80002 * TICK, 79999 * TICK, 80001 * TICK])
        self.archive(leak)
        with self.assertRaisesRegex(ValueError, "protected"):
            history.load("MNQ", self.dir)


if __name__ == "__main__":
    unittest.main()
