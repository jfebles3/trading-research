"""Generated random prices and simulated workers only."""
from contextlib import closing
from datetime import date
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tests.test_futures_study import make_days
from trading_research.futures import history, ideas, loop, server, study, sweep

START = date(2020, 1, 1)


class SweepTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.days = make_days(60)
        self.pool = ideas.catalogue()[:6]
        for target, name, new in (
                (history, "fingerprint", lambda *a: "a" * 64), (history, "load", lambda *a: (self.days, [])),
                (sweep, "catalogue", lambda: self.pool), (sweep, "CHECK_FROM", self.days[40].date),
                (study, "WARMUP", 3)):
            p = patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)

    def start(self):
        spawned = []
        sweep.start(self.dir, spawn=spawned.append)
        return spawned

    def market(self):
        return sweep.status(self.dir)["markets"][0]

    def test_catalogue_is_fixed_unique_and_includes_the_original_rules(self):
        patch.stopall()
        pool = sweep.catalogue()
        keys = {ideas.key(i) for i in pool}
        self.assertEqual((len(pool), len(keys)), (2880, 2880))
        self.assertLessEqual({ideas.key(i) for i in ideas.catalogue()}, keys)
        for idea in pool:
            self.assertTrue(sweep.describe(idea).endswith("."))

    def test_status_creates_nothing(self):
        out = sweep.status(self.dir / "none")
        self.assertEqual([m["state"] for m in out["markets"]], ["ready", "ready"])
        self.assertEqual(sweep.stop(self.dir / "none")["routing"], False)
        self.assertFalse((self.dir / "none").exists())

    def test_full_run_counts_every_rule_and_pauses_the_daily_search(self):
        self.assertEqual(self.start(), ["MNQ", "MGC"])
        self.assertEqual(self.start(), [])  # already starting
        self.assertEqual(self.market()["state"], "running")
        sweep.work("MNQ", self.dir)
        m = self.market()
        self.assertEqual((m["state"], m["done"], m["error"]), ("finished", 6, None))
        self.assertEqual(self.start(), [])
        self.assertEqual(loop.status(self.dir)[0]["state"], "big search")
        with closing(sqlite3.connect(self.dir / "studies.sqlite3")) as db:
            for sql in ("DELETE FROM sweep_ideas", "UPDATE sweep_ideas SET outcome='x'", "DELETE FROM sweeps",
                        "UPDATE sweeps SET checked='x'", "UPDATE sweeps SET shortlist='x'"):
                with self.assertRaises(sqlite3.DatabaseError):
                    db.execute(sql)

    def test_search_never_sees_check_days_and_resumes(self):
        seen, real = [], sweep._measure

        def spy(days, contexts, idea):
            seen.append(max(d.date for d in days))
            if len(seen) == 4:
                sweep.stop(self.dir)
            return real(days, contexts, idea)

        self.start()
        with patch.object(sweep, "_measure", spy):
            sweep.work("MNQ", self.dir)
        self.assertEqual((self.market()["state"], self.market()["done"]), ("stopped", 4))
        self.assertLess(max(seen), sweep.CHECK_FROM)
        self.assertIn("MNQ", self.start())
        with patch.object(sweep, "shortlist", return_value=[]), patch.object(sweep, "_measure", side_effect=real) as again:
            sweep.work("MNQ", self.dir)
        self.assertEqual(again.call_count, 2)
        self.assertEqual(self.market()["state"], "finished")

    def test_replaced_worker_exits_and_problems_are_shown(self):
        sweep.work("MNQ", self.dir)  # never started from the app
        self.assertEqual(self.market()["state"], "ready")
        self.start()
        with patch.object(history, "load", side_effect=ValueError("chunk was altered")):
            sweep.work("MNQ", self.dir)
        self.assertEqual((self.market()["state"], self.market()["error"]), ("stopped", "chunk was altered"))

    def test_check_years_cannot_be_reused_after_a_change(self):
        self.start()
        sweep.work("MNQ", self.dir)
        self.pool = ideas.catalogue()[:7]
        with self.assertRaisesRegex(ValueError, "already used"):
            self.start()

    def metrics(self, net=10_000, trades=100, sharpe=1.0):
        return dict(net_cents=net, trades=trades, stressed_net_cents=net, sharpe=sharpe, drawdown_cents=0, outcome="x")

    def test_shortlist_needs_good_neighbors_and_one_per_kind(self):
        rows = [(i, self.metrics(sharpe=n)) for n, i in enumerate(ideas.catalogue())]
        with patch.object(sweep, "_measure", return_value=(self.metrics(), [])), patch.object(sweep, "PROBES", 99):
            self.assertEqual([r["idea"]["family"] for r in sweep.shortlist([], [], rows, lambda: None)],
                             ["breakout", "reversal", "trend"])
        with patch.object(sweep, "_measure", return_value=(self.metrics(net=-1), [])):
            self.assertEqual(sweep.shortlist([], [], rows, lambda: None), [])
        rows = [(i, self.metrics(trades=5)) for i in ideas.catalogue()]
        self.assertEqual(sweep.shortlist([], [], rows, lambda: None), [])

    def test_check_rejects_luck_and_accepts_a_steady_result(self):
        row = [dict(idea=ideas.catalogue()[0])]
        for nets, passed in (([100, -90] * 300, False), ([100, 80, -60] * 200, True)):
            with patch.object(sweep, "_measure", return_value=(self.metrics(net=sum(nets)), nets)):
                self.assertEqual(sweep.check([], [], row)[0]["passed"], passed)

    def test_later_studies_count_big_search_rules(self):
        self.pool = sweep.rules.catalogue()[:6] + [ideas.check(dict(ideas.catalogue()[0], time_of_day="morning"))]
        self.start()
        sweep.work("MNQ", self.dir)
        with patch.object(study, "evaluate", lambda root, days, pool, *, attempted: dict(attempted=attempted)):
            self.assertEqual(study.run("MNQ", directory=self.dir)["attempted"], 73)

    def test_refused_market_does_not_block_the_other_and_old_runs_stop(self):
        self.start()
        sweep.work("MNQ", self.dir)
        self.pool = ideas.catalogue()[:7]
        spawned = []
        with self.assertRaisesRegex(ValueError, "already used"):
            sweep.start(self.dir, spawn=spawned.append)
        self.assertEqual(spawned, ["MGC"])
        with closing(sqlite3.connect(self.dir / "studies.sqlite3")) as db:
            old = db.execute("SELECT stop FROM sweeps WHERE root='MGC' ORDER BY rowid").fetchall()
        self.assertEqual(old, [(1,), (0,)])

    def test_check_years_are_not_recorded_twice_when_another_run_finished_first(self):
        self.start()
        real = sweep.check

        def rival(*a):
            with closing(sqlite3.connect(self.dir / "studies.sqlite3")) as db, db:
                db.execute("INSERT INTO sweeps (id,root,registration,checked) VALUES ('other','MNQ','x','[]')")
            return real(*a)

        with patch.object(sweep, "check", rival):
            sweep.work("MNQ", self.dir)
        with closing(sqlite3.connect(self.dir / "studies.sqlite3")) as db:
            error, checked = db.execute("SELECT error,checked FROM sweeps WHERE root='MNQ' AND id<>'other'").fetchone()
        self.assertIn("already used", error)
        self.assertIsNone(checked)

    def test_routes_use_a_temp_directory_and_reject_any_payload(self):
        spawned = []
        begin = sweep.start
        routes = {"status": sweep.status, "start": lambda d: begin(d, spawn=spawned.append), "stop": sweep.stop}
        fake = SimpleNamespace(**{k: (lambda *, f=f: f(self.dir)) for k, f in routes.items()})
        with patch.object(server, "sweep", fake), ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as http:
            Thread(target=http.serve_forever, daemon=True).start()

            def post(route, payload):
                conn = HTTPConnection("127.0.0.1", http.server_port, timeout=15)
                self.addCleanup(conn.close)
                conn.request("POST", "/api/search/" + route, json.dumps(payload),
                             {"Origin": f"http://127.0.0.1:{http.server_port}", "Content-Type": "application/json"})
                response = conn.getresponse()
                body = response.read()
                return response.status, json.loads(body) if response.status == 200 else None

            try:
                self.assertEqual(post("status", {})[1]["markets"][0]["state"], "ready")
                self.assertEqual(post("start", {})[1]["markets"][0]["state"], "running")
                self.assertEqual(spawned, ["MNQ", "MGC"])
                self.assertEqual(post("stop", {})[1]["markets"][0]["state"], "stopped")
                for route in ("status", "start", "stop"):
                    for payload in ({"x": 1}, [], {"routing": True}):
                        self.assertEqual(post(route, payload)[0], 400)
                self.assertEqual(spawned, ["MNQ", "MGC"])
            finally:
                http.shutdown()
