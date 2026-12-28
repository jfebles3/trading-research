"""Local desktop with optional public-source discovery in the Scout worker."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sqlite3
from pathlib import Path
import sys
from urllib.parse import urlsplit

from .. import notify
from . import archive_reports, auto_review, desk, evidence, historical_replay, insights, lab, mnq_library, overnight, prop, research_review, scout, scout_night, system

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
ASSETS = {
    "/": ("futures/night.html", "text/html; charset=utf-8"),
    "/night.css": ("futures/night.css", "text/css"),
    "/night.js": ("futures/night.js", "text/javascript"),
    "/charts.js": ("futures/charts.js", "text/javascript"),
    "/historical.js": ("futures/historical.js", "text/javascript"),
    "/historical.css": ("futures/historical.css", "text/css"),
    "/scout.js": ("futures/scout.js", "text/javascript"),
    "/scout.css": ("futures/scout.css", "text/css"),
    "/geist.woff2": ("futures/geist.woff2", "font/woff2"),
    "/plex-mono.woff2": ("dist/plex-mono.woff2", "font/woff2"),
}

def _scout_change(action, value):
    action(value)
    return scout.status()


def _with_last(current):
    return current | dict(last=archive_reports.last(current=current))


def _lab_status():
    current = archive_reports.preserve(lab.status())
    if current.get("state") == "finished":
        try:
            mnq_library.sync()
        except (OSError, ValueError, sqlite3.Error) as exc:
            print("MNQ library sync skipped:", exc, file=sys.stderr)
    return _with_last(current)


# Routes that take input: the exact fields each one accepts, then what it calls.
INPUTS = {
    "/api/lab/approve": ({"plan": str}, lambda run: _with_last(overnight.authorize(run, spawn=notify.spawn))),
    "/api/lab/resume": ({"plan": str}, lambda run: _with_last(overnight.resume(run, spawn=notify.spawn, deliberate=True))),
    "/api/overnight/recovery": ({"plan": str, "enabled": bool}, overnight.set_recovery),
    "/api/archive/report": ({"run": str, "key": str}, archive_reports.report),
    "/api/scout/add": ({"card": dict}, lambda card: _scout_change(scout.add, card)),
    "/api/scout/configure": ({"enabled": bool, "budget": int}, scout_night.configure),
    "/api/scout/import": ({"title": str, "url": str, "text": str}, scout_night.import_source),
    "/api/scout/search": ({"query": str}, mnq_library.lookup),
    "/api/scout/freeze": ({"id": str}, research_review.freeze),
    "/api/scout/archive": ({"id": str}, lambda key: _scout_change(scout.archive, key)),
    "/api/scout/dismiss": ({"id": str}, lambda key: _scout_change(scout.dismiss, key)),
    "/api/lab/report": ({"key": str}, lab.report),
    "/api/lab/replay": ({"key": str, "index": int}, historical_replay.replay),
    "/api/review/next": ({"setup": str}, evidence.next_review),
    "/api/review/mark": ({"id": str, "mark": str}, evidence.mark_review),
    "/api/desk/step": ({"count": int}, desk.step),
    "/api/desk/day": ({"day": int}, desk.day),
    "/api/desk/bot": ({"bot": str, "on": bool}, desk.bot),
}


class Handler(BaseHTTPRequestHandler):
    def allowed(self):
        port = self.server.server_port
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def respond(self, body, mime, status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; "
                         "frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if not self.allowed() or path not in ASSETS:
            return self.send_error(404)
        file, mime = ASSETS[path]
        self.respond((FRONTEND / file).read_bytes(), mime)

    def do_POST(self):
        if (not self.allowed() or self.headers.get("Origin") != "http://" + self.headers["Host"]
                or self.headers.get_content_type() != "application/json"):
            return self.send_error(403)
        actions = {"/api/evidence/search": evidence.search,
                   "/api/evidence/weekly": evidence.weekly,
                   "/api/lab/status": _lab_status,
                   "/api/archive/list": archive_reports.inventory,
                   "/api/overnight/summary": overnight.summary,
                   "/api/scout/status": scout.status,
                   "/api/scout/morning": scout_night.morning,
                   "/api/scout/brief": research_review.brief,
                   "/api/scout/frozen": research_review.frozen,
                   "/api/review/auto": auto_review.summary,
                   "/api/lab/audit": research_review.audit,
                   "/api/lab/insights": insights.summary,
                   "/api/lab/stop": lambda: _with_last(lab.stop()),
                   "/api/firms": lambda: dict(firms=prop.FIRMS, first=prop.FIRM, routing=False),
                   "/api/system/status": system.status,
                   "/api/desk/state": desk.state,
                   "/api/desk/stop": desk.stop,
                   "/api/desk/resume": desk.resume,
                   "/api/desk/reset": desk.reset}
        if self.path not in actions and self.path not in INPUTS and self.path != "/api/prop/run":
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            limit = {"/api/scout/add": 16_384, "/api/scout/import": 96_000, "/api/scout/search": 2048,
                     "/api/archive/report": 384}.get(self.path, 128)
            if not 0 < size <= limit:
                raise ValueError
            payload = json.loads(self.rfile.read(size))
            if self.path == "/api/prop/run":
                if not isinstance(payload, dict):
                    raise ValueError
            elif self.path in INPUTS:
                fields = INPUTS[self.path][0]
                if not isinstance(payload, dict) or {k: type(v) for k, v in payload.items()} != fields:
                    raise ValueError
            elif payload != {}:
                raise ValueError
        except ValueError:
            return self.send_error(400)
        try:
            value = (prop.run(payload) if self.path == "/api/prop/run" else
                     INPUTS[self.path][1](*(payload[k] for k in INPUTS[self.path][0])) if self.path in INPUTS else
                     actions[self.path]())
            body = json.dumps(value, allow_nan=False).encode()
        except (ValueError, OSError, sqlite3.Error) as exc:
            message = str(exc) if isinstance(exc, ValueError) else "Research vault unavailable"
            return self.respond(json.dumps({"error": message}).encode(), "application/json", 409)
        self.respond(body, "application/json")


def serve(port):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        try:
            overnight.startup(spawn=notify.spawn)
        except (ValueError, OSError, sqlite3.Error) as exc:
            print("Recovery skipped:", exc, file=sys.stderr)
        stop = scout_night.start()
        try:
            server.serve_forever()
        finally:
            stop.set()


if __name__ == "__main__":
    serve(int(sys.argv[1]))
