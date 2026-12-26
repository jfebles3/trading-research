"""Synthetic end-to-end regression checks for the isolated futures desktop."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from importlib.util import find_spec
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from trading_research import notify
from trading_research.futures import server
from trading_research.futures.contracts import contract
from trading_research.futures.replay import Bar
from trading_research.futures.server import ASSETS, Handler
from trading_research.futures.workspace import COSTS, Session, combined_risk, replay_schedule, snapshot


class FuturesWorkspaceTests(unittest.TestCase):
    def test_only_dated_micro_contracts(self):
        for code in ("NQH27", "GCH27", "MNQ", "MNQF27", "MGCX", "XAUUSD", "SPY", "MGC1!", None):
            with self.assertRaises(ValueError):
                contract(code)
        self.assertEqual(contract("MGCJ27").price_to_ticks("123.10"), 1231)
        self.assertEqual(contract("MNQH27").price_to_ticks("123.25"), 493)

    def test_synthetic_accounting_and_combined_limits(self):
        result = snapshot()
        self.assertEqual(result, snapshot())
        self.assertFalse(result["routing"])
        self.assertTrue(result["synthetic"])
        self.assertEqual([m["net_cents"] for m in result["markets"]], [350, -1350])
        self.assertEqual(result["combined"][-1]["net_cents"], -1000)
        for m in result["markets"]:
            self.assertEqual(m["control_cents"], 0)
            self.assertEqual(m["net_cents"] - m["stressed_cents"], 2 * m["tick_cents"])
            self.assertEqual(sum(f["quantity"] for f in m["fills"]), 0)
            self.assertEqual(m["fills"][-1]["balance_cents"], m["ending_cents"])
        for capital, limit in ((200_000, 20_000), (1_000_000, 500)):
            with self.assertRaisesRegex(ValueError, "Shared"):
                combined_risk(result["markets"], capital_cents=capital, loss_limit_cents=limit)

    def test_flat_roll_and_early_close(self):
        start = datetime(2027, 1, 4, 14, 30, tzinfo=UTC)
        def session(symbol, at, price):
            window = Session(symbol, at, at + timedelta(minutes=2), at - timedelta(days=1),
                             at + timedelta(days=3), at + timedelta(days=2))
            bars = [Bar(at + timedelta(minutes=i), symbol, price, price, price, price) for i in range(3)]
            return window, bars, [1, 1, 1]
        first = session("MGCJ27", start, 20000)
        second = session("MGCM27", start + timedelta(days=1), 35000)
        result = replay_schedule([first, second], starting_cents=500_000, costs=COSTS)
        self.assertTrue(result["sessions"][1]["rolled"])
        self.assertEqual(result["net_cents"], -1100)  # only costs, no gain from the month gap
        for report, (window, _, _) in zip(result["sessions"], (first, second)):
            self.assertEqual(report["fills"][-1]["at"], window.cutoff.isoformat())
        for change in (dict(exchange_stop=first[0].cutoff), dict(broker_stop=None),
                       dict(known_at=first[0].cutoff), dict(broker_stop=first[0].cutoff)):
            with self.assertRaises(ValueError):
                replace(first[0], **change).validate()
        with self.assertRaises(ValueError):
            replay_schedule([second, first], starting_cents=500_000, costs=COSTS)

    def test_isolated_interpreter_no_credentials_or_legacy_imports(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as tmp:
            journal = Path(tmp) / "logs" / "trials.jsonl"
            journal.parent.mkdir()
            journal.write_bytes(b"synthetic sentinel")
            code = f"""import sys
sys.path.insert(0, {str(root)!r})
def check(event, args):
    if event in ('socket.connect', 'subprocess.Popen'):
        raise AssertionError(event)
sys.addaudithook(check)
from trading_research.futures.server import Handler
from trading_research.futures.workspace import snapshot
assert len(snapshot()['markets']) == 2
assert all(name.startswith('trading_research.futures') or name in ('trading_research', 'trading_research.notify')
           for name in sys.modules if name.startswith('trading_research'))
"""
            subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code], cwd=tmp, check=True, timeout=15)
            self.assertEqual(journal.read_bytes(), b"synthetic sentinel")

    def test_scheduled_modules_are_inert_and_both_launchers_use_futures(self):
        root = Path(__file__).resolve().parents[1]
        code = f"""import runpy, sys
sys.path.insert(0, {str(root)!r})
def audit(event, args):
    if event in ('socket.connect', 'subprocess.Popen'):
        raise AssertionError(event)
sys.addaudithook(audit)
for name in ('trading_research.daily_update', 'trading_research.ai.picks'):
    try:
        runpy.run_module(name, run_name='__main__')
    except SystemExit as exc:
        assert exc.code == 0
    else:
        raise AssertionError(name)
from trading_research.futures import server
ports = []
server.serve = ports.append
sys.argv = ['server', '8597']
try:
    runpy.run_module('trading_research.dashboard.server', run_name='__main__')
except SystemExit:
    pass
assert ports == [8597]
"""
        subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code], check=True, timeout=15)
        self.assertIn('"trading_research.futures.server"', (root / "app.py").read_text(encoding="utf8"))
        color = re.search(r'^BACK, QUIET = "(#\w+)"', (root / "app.py").read_text(encoding="utf8"), re.M)[1]
        self.assertIn(f"background: {color}", (root / "assets" / "splash.html").read_text(encoding="utf8"))
        self.assertIn(f"--bg: {color}", (root / "frontend" / "futures" / "night.css").read_text(encoding="utf8"))

    def test_http_allowlist(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
            thread = Thread(target=http.serve_forever, daemon=True)
            thread.start()
            conn = HTTPConnection("127.0.0.1", http.server_port, timeout=5)
            headers = {"Origin": f"http://127.0.0.1:{http.server_port}", "Content-Type": "application/json"}
            try:
                for path in ASSETS:
                    conn.request("GET", path)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertTrue(response.read())
                for path in ("/classic", "/app.js", "/app.css", "/automation.js", "/prop.js", "/search.js", "/connections.js"):
                    conn.request("GET", path)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 404, path)
                    response.read()
                for route in ("init", "orders", "refresh", "pick", "gold", "update", "run", "../.env",
                              "futures", "search/status", "search/start", "search/stop", "research/status",
                              "research/history", "research/run", "research/pause", "research/resume",
                              "connections/status", "connections/rehearsal", "connections/download",
                              "connections/observe", "connections/study", "connections/paper-check", "connections/order"):
                    conn.request("POST", "/api/" + route, "{}", headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 404)
                    response.read()
                for route, body, status in (("evidence/search", "{}", 200), ("firms", "{}", 200), ("firms", '{"a":1}', 400),
                                            ("lab/approve", "{}", 400), ("lab/approve", '{"plan":"wrong"}', 409), ("lab/report", '{"key":1}', 400),
                                            ("lab/insights", '{"run":1}', 400), ("lab/replay", '{"key":"x","index":true}', 400),
                                            ("archive/list", "{}", 200), ("archive/report", '{"key":"x"}', 400),
                                            ("scout/status", "{}", 200), ("scout/add", '{"card":{}}', 409),
                                            ("scout/morning", "{}", 200), ("scout/import", "{}", 400),
                                            ("scout/configure", '{"enabled":true,"budget":false}', 400),
                                            ("scout/configure", '{"enabled":true,"budget":11}', 409),
                                            ("scout/freeze", '{"id":false}', 400), ("lab/resume", '{"plan":"wrong"}', 409),
                                            ("overnight/summary", "{}", 200), ("overnight/recovery", '{"plan":"x","enabled":1}', 400),
                                            ("lab/replay", '{"key":"x","index":-1}', 409),
                                            ("desk/step", '{"count":true}', 400), ("desk/step", '{"count":"1"}', 400), ("desk/bot", '{"bot":"x"}', 400),
                                            ("review/mark", '{"id":"x"}', 400), ("review/next", '{"setup":"odds"}', 409)):
                    conn.request("POST", "/api/" + route, body, headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, status, route)
                    response.read()
                for body, origin, status in [('{"symbol":"SPY"}', headers["Origin"], 400),
                                             ("{}", "https://example.org", 403), ("{}", headers["Origin"], 200)]:
                    conn.request("POST", "/api/firms", body, {**headers, "Origin": origin})
                    response = conn.getresponse()
                    self.assertEqual(response.status, status)
                    data = response.read()
                    if status == 200:
                        self.assertIs(json.loads(data)["routing"], False)
            finally:
                conn.close()
                http.shutdown()
                thread.join()

    def test_tests_started_in_the_app_end_with_a_notification(self):
        ideas = [dict(passed=True), dict(passed=False)]
        self.assertIn("1 of 2 ideas passed", notify.message(dict(state="finished", ideas=ideas, total=2, error=None))[1])
        self.assertIn("None of 1 ideas passed", notify.message(dict(state="finished", ideas=ideas[1:], total=1, error=None))[1])
        self.assertIn("1 of 2 ideas are done", notify.message(dict(state="stopped", ideas=[], done=1, total=2, error="OSError"))[1])
        self.assertIsNone(notify.message(dict(state="stopped", ideas=[], done=1, total=2, error=None)))
        with patch.object(server.overnight, "authorize") as approve, patch.object(server.overnight, "resume") as resume:
            server.INPUTS["/api/lab/approve"][1]("plan")
            server.INPUTS["/api/lab/resume"][1]("plan")
        approve.assert_called_once_with("plan", spawn=notify.spawn)
        resume.assert_called_once_with("plan", spawn=notify.spawn, deliberate=True)

    @unittest.skipUnless(find_spec("webview"), "needs pywebview")
    def test_window_remembers_its_place_and_screen(self):
        import app
        box, normal = (SimpleNamespace(X=x, Y=20, Width=1200, Height=800) for x in (-9, 10))
        window = SimpleNamespace(native=SimpleNamespace(WindowState="Maximized", Bounds=box, RestoreBounds=normal), get_current_url=lambda: url)
        with TemporaryDirectory() as tmp, patch.object(app, "PLACE", Path(tmp) / "window.json"):
            self.assertEqual(app.last_place(), {})
            url = "http://127.0.0.1:1/#trades"
            app.remember(window)
            url = None  # closed while still loading, so the screen from last time stays
            app.remember(window)
            self.assertEqual(app.last_place(), dict(x=10, y=20, width=1200, height=800, maximized=True, screen="trades"))
            app.PLACE.write_text("broken", encoding="utf-8")
            self.assertEqual(app.last_place(), {})

    @unittest.skipUnless(sys.platform == "win32" and find_spec("webview"), "needs Windows and pywebview")
    def test_shortcut_carries_the_app_identity(self):
        root = Path(__file__).parents[1]
        code = """
import subprocess, sys
from pathlib import Path
import app
link = Path(sys.argv[1]) / 'Trading Research.lnk'
shell = lambda script: subprocess.run(['powershell', '-NoProfile', '-Command', script], check=True, capture_output=True, text=True).stdout.strip()
shell(f"$l = (New-Object -ComObject WScript.Shell).CreateShortcut('{link}'); $l.TargetPath = 'C:/Windows/notepad.exe'; $l.Save()")
app.set_app_id('SHGetPropertyStoreFromParsingName', app.ctypes.c_wchar_p(str(link)), None, 2)
found = shell(f"(New-Object -ComObject Shell.Application).Namespace('{link.parent}').ParseName('{link.name}').ExtendedProperty('System.AppUserModel.ID')")
assert found == app.APP_ID, found
"""
        with TemporaryDirectory() as folder:
            subprocess.run([sys.executable, "-B", "-c", code, folder], cwd=root, check=True, timeout=60)
