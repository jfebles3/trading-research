"""Synthetic candles and disposable directories only. No real protected interval is touched."""
import csv
from dataclasses import replace
from contextlib import closing, redirect_stderr
from datetime import timedelta
from multiprocessing import Pool
from pathlib import Path
import io
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

from trading_research.xauusd import claim
from trading_research.xauusd.__main__ import run
from trading_research.xauusd.market import M5, demo, load


def final(store, file, root, name="final", dev="dev"):
    run(file, root/name, frozen=root/dev/"config.json", claims=store)


def init(store):
    with redirect_stderr(io.StringIO()):
        return claim.init(store)


def count(store):
    with closing(sqlite3.connect(store)) as db:
        return db.execute("SELECT count(*) FROM claims").fetchone()[0]


def attempt(args):
    store, bars = args
    try:
        claim._claim(store, bars, "d", "f.csv", "c", "SYNTHETIC")
        return "ok"
    except ValueError:
        return "refused"


class FinalClaim(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = self.root/"claims.sqlite3"
        self.file = self.root/"SYNTHETIC.csv"
        demo(self.file)
        init(self.store)
        run(self.file, self.root/"dev", claims=self.store)

    def refused(self, file, name, pattern="already claimed", dev="dev"):
        with self.assertRaisesRegex(ValueError, pattern):
            final(self.store, file, self.root, name, dev)
        self.assertFalse((self.root/name).exists())

    def status(self):
        with closing(sqlite3.connect(self.store)) as db:
            return [r[0] for r in db.execute("SELECT status FROM claims ORDER BY id")]

    def test_frozen_replay_cannot_move_an_earlier_claim_into_training(self):
        bars, _ = load(self.file)
        claim._claim(self.store, bars[:50], "d", "earlier.csv", "c", "SYNTHETIC")
        self.refused(self.file, "replay")
        self.assertEqual(count(self.store), 1)

    def test_development_does_not_claim(self):
        self.assertEqual(count(self.store), 0)

    def test_missing_store_refuses_final_and_is_not_recreated(self):
        missing = self.root/"missing.sqlite3"
        with self.assertRaisesRegex(ValueError, "missing"):
            final(missing, self.file, self.root, "nostore")
        self.assertFalse(missing.exists() or (self.root/"nostore").exists())

    def test_init_refuses_existing_and_records_time(self):
        with self.assertRaisesRegex(ValueError, "already exists"):
            init(self.store)
        with closing(sqlite3.connect(self.store)) as db:
            when = db.execute("SELECT value FROM meta WHERE key='initialized_at'").fetchone()[0]
        buffer = io.StringIO()
        with redirect_stderr(buffer):
            fresh = claim.init(self.root/"fresh.sqlite3")
        self.assertTrue(when.startswith("20") and fresh.startswith("20"))
        self.assertIn("deliberate reset", buffer.getvalue())

    def test_store_without_init_record_fails_closed(self):
        bare = self.root/"bare.sqlite3"
        sqlite3.connect(bare).close()
        with self.assertRaisesRegex(ValueError, "unusable"):
            final(bare, self.file, self.root, "bare")

    def test_development_cannot_overlap_a_claimed_window(self):
        final(self.store, self.file, self.root)
        extended = self.root/"extended.csv"
        shutil.copy(self.file, extended)
        last = load(self.file)[0][-1]
        with extended.open("a", newline="") as stream:
            for i in range(1, 300):
                t = last.time + i*M5
                stream.write(f"{t.isoformat()},{last.close},{last.close},{last.close},{last.close},SYNTHETIC\n")
        with self.assertRaisesRegex(ValueError, "overlaps a claimed final window"):
            run(extended, self.root/"dev_overlap", claims=self.store)
        self.assertFalse((self.root/"dev_overlap").exists())
        run(extended, self.root/"dev_elsewhere", claims=self.root/"no-such-store.sqlite3")  # no store, no claims

    def test_synthetic_file_uses_separate_store_one_look_inside_it(self):
        real, synthetic = self.root/"real.sqlite3", self.root/"synthetic.sqlite3"
        init(synthetic)
        with mock.patch.object(claim, "STORE", real), mock.patch.object(claim, "SYNTHETIC_STORE", synthetic):
            run(self.file, self.root/"d2")
            run(self.file, self.root/"f2", frozen=self.root/"d2/config.json")
            self.assertEqual((count(synthetic), real.exists()), (1, False))
            with self.assertRaisesRegex(ValueError, "already claimed"):
                run(self.file, self.root/"f3", frozen=self.root/"d2/config.json")
            plain = self.root/"plain.csv"  # same candles without the SYNTHETIC marker
            plain.write_text(self.file.read_text().replace("SYNTHETIC", "vendor"))
            run(plain, self.root/"d3")
            with self.assertRaisesRegex(ValueError, "already claimed"):  # content, not the column, selects the store
                run(plain, self.root/"f4", frozen=self.root/"d3/config.json")
            self.assertFalse(real.exists())

    def test_marker_does_not_authorize_final_or_choose_store(self):
        changed = self.root/"changed.csv"
        changed.write_text(self.file.read_text().replace("3000.25", "3000.26", 1))
        with mock.patch.object(claim, "STORE", self.store), mock.patch.object(claim, "SYNTHETIC_STORE", self.root/"other"):
            run(changed, self.root/"modified")
            with mock.patch("trading_research.xauusd.__main__.simulate") as simulate:
                self.refused(changed, "blocked", "Final disabled", "modified")
                simulate.assert_not_called()
        self.assertEqual(count(self.store), 0)

    def test_first_succeeds_second_refused(self):
        final(self.store, self.file, self.root)
        self.assertEqual(self.status(), ["completed"])
        self.assertTrue((self.root/"final/report.html").exists())
        with (self.root/"final/metrics.csv").open() as stream:
            tests = [r["run"] for r in csv.DictReader(stream) if r["run"].startswith("Test /")]
        self.assertEqual(tests, ["Test / Illustrative / Baseline / 2.5R"])
        self.refused(self.file, "again", "claim #1 is completed")
        self.assertEqual(count(self.store), 1)

    def test_rename_and_copy_refused(self):
        final(self.store, self.file, self.root)
        copied = self.root/"copy.csv"
        shutil.copy(self.file, copied)
        run(copied, self.root/"dev_copy", claims=self.store)
        self.refused(copied, "copied", dev="dev_copy")
        renamed = self.root/"other.csv"
        # Different bytes, same candles: reordered columns and a changed extra column.
        with self.file.open(newline="") as stream:
            rows = list(csv.reader(stream))
        with renamed.open("w", newline="") as stream:
            csv.writer(stream).writerows([[r[4], r[0], r[1], r[2], r[3], "x"] for r in rows[:1]]
                                         + [[r[4], r[0], r[1], r[2], r[3], "x"] for r in rows[1:]])
        run(renamed, self.root/"dev_renamed", claims=self.store)
        self.refused(renamed, "renamed", dev="dev_renamed")

    def test_appended_data_refused(self):
        final(self.store, self.file, self.root)
        extended = self.root/"extended.csv"
        shutil.copy(self.file, extended)
        last = load(self.file)[0][-1]
        with extended.open("a", newline="") as stream:
            for i in range(1, 300):
                t = last.time + i*M5
                stream.write(f"{t.isoformat()},{last.close},{last.close},{last.close},{last.close},SYNTHETIC\n")
        run(extended, self.root/"dev2", claims=self.root/"no-such-store.sqlite3")  # dev would overlap, so no store
        self.refused(extended, "appended", "Final disabled", dev="dev2")
        bars = load(extended)[0]
        with self.assertRaisesRegex(ValueError, "already claimed"):
            claim._claim(self.store, bars[len(bars)*4//5:], "d", "extended.csv", "c", "SYNTHETIC")

    def test_config_change_refused(self):
        final(self.store, self.file, self.root)
        settings = self.root/"settings.json"
        settings.write_text('{"width": 3, "target": 2}')
        run(self.file, self.root/"dev3", settings=settings, claims=self.store)
        self.refused(self.file, "changed", dev="dev3")

    def test_interrupted_stays_consumed(self):
        with mock.patch("trading_research.xauusd.__main__.write_report", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                final(self.store, self.file, self.root, "broken")
        self.assertEqual(self.status(), ["interrupted"])
        self.refused(self.file, "retry", "claim #1 is interrupted")

    def test_killed_run_reports_claimed(self):
        bars = load(self.file)[0][-50:]
        claim._claim(self.store, bars, "d", "f.csv", "c", "x")
        self.assertEqual(self.status(), ["claimed"])
        self.refused(self.file, "retry", "claim #1 is claimed")

    def test_later_disjoint_window_allowed(self):
        bars = load(self.file)[0]
        claim._claim(self.store, bars[-50:], "d", "f.csv", "c", "x")
        claim._claim(self.store, _shift(bars[-50:], 365), "d", "f.csv", "c", "x")
        self.assertEqual(count(self.store), 2)

    def test_concurrent_requests_one_wins(self):
        bars = load(self.file)[0][-100:]
        with Pool(6) as pool:
            results = pool.map(attempt, [(self.store, bars)]*12)
        self.assertEqual(sorted(results), ["ok"] + ["refused"]*11)
        self.assertEqual(count(self.store), 1)

    def test_corrupt_store_fails_closed(self):
        self.store.write_bytes(b"not a database" * 100)
        self.refused(self.file, "corrupt", "unusable")
        self.assertEqual(self.store.read_bytes(), b"not a database" * 100)

    def test_claims_cannot_be_deleted_or_reopened(self):
        final(self.store, self.file, self.root)
        with closing(sqlite3.connect(self.store)) as db:
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("DELETE FROM claims")
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("UPDATE claims SET status='claimed'")
        self.assertEqual(self.status(), ["completed"])

    def test_demo_is_exempt_and_labelled(self):
        for name in ("demo1", "demo2"):
            run(None, self.root/name, claims=self.store)
            self.assertTrue((self.root/name/"report.html").exists())
            with (self.root/name/"metrics.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 24)
            self.assertTrue(all(r["source"] == "SYNTHETIC DEMO" for r in rows))
        self.assertEqual(count(self.store), 0)


def _shift(bars, days):
    return [replace(b, time=b.time + timedelta(days=days)) for b in bars]


if __name__ == "__main__":
    unittest.main()
