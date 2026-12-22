"""Offline desktop. Only bundled files and deterministic synthetic reports are exposed."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sqlite3
from pathlib import Path
import sys
from urllib.parse import urlsplit

from .workspace import snapshot
from . import automation, connections, sweep

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
ASSETS = {
    "/": ("futures/index.html", "text/html; charset=utf-8"),
    "/app.css": ("futures/app.css", "text/css"),
    "/app.js": ("futures/app.js", "text/javascript"),
    "/automation.js": ("futures/automation.js", "text/javascript"),
    "/search.js": ("futures/search.js", "text/javascript"),
    "/connections.js": ("futures/connections.js", "text/javascript"),
    **{"/" + name: ("dist/" + name, "font/woff2")
       for name in ("plex-sans.woff2", "plex-medium.woff2", "plex-mono.woff2")},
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
        actions = {"/api/futures": snapshot,
                   "/api/connections/status": connections.readiness,
                   "/api/connections/rehearsal": connections.rehearsal,
                   "/api/search/status": sweep.status,
                   "/api/search/start": sweep.start,
                   "/api/search/stop": sweep.stop,
                   "/api/research/status": lambda: automation.status(automation.DATABASE),
                   "/api/research/run": lambda: automation.run(automation.DATABASE),
                   "/api/research/pause": lambda: automation.pause(automation.DATABASE, True),
                   "/api/research/resume": lambda: automation.pause(automation.DATABASE, False)}
        if self.path not in actions and self.path != "/api/research/history":
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 128:
                raise ValueError
            payload = json.loads(self.rfile.read(size))
            if self.path == "/api/research/history":
                if not isinstance(payload, dict) or set(payload) != {"id"} or not isinstance(payload["id"], str):
                    raise ValueError
            elif payload != {}:
                raise ValueError
        except ValueError:
            return self.send_error(400)
        try:
            value = (automation.status(automation.DATABASE, payload["id"]) if payload
                     else actions[self.path]())
            body = json.dumps(value, allow_nan=False).encode()
        except (ValueError, OSError, sqlite3.Error) as exc:
            message = str(exc) if isinstance(exc, ValueError) else "Research vault unavailable"
            return self.respond(json.dumps({"error": message}).encode(), "application/json", 409)
        self.respond(body, "application/json")


def serve(port):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        server.serve_forever()


if __name__ == "__main__":
    serve(int(sys.argv[1]))
