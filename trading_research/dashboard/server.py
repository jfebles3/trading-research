"""Loopback-only desktop UI. All simulations use the existing offline research engine."""
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
import json
import sqlite3
import sys
from urllib.parse import urlsplit

import pandas as pd

from trading_research import config, data, daily_update, massive_check
from trading_research.ai import picks, research
from trading_research.backtest import forward, intraday, skeptic, study
from trading_research.dashboard.analytics import analyze

STATIC = config.ROOT / "frontend" / "dist"
RUNS = config.ROOT / "logs" / "runs"
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/calendar.css": ("calendar.css", "text/css"),
         "/app.css": ("app.css", "text/css"), "/licenses.txt": ("licenses.txt", "text/plain"),
         "/app.js.LEGAL.txt": ("app.js.LEGAL.txt", "text/plain")}


def records(df):
    return json.loads(df.to_json(orient="records", date_format="iso", double_precision=12))


def report(meta, summary, equity):
    return dict(meta=meta, summary=records(summary), equity=records(equity))


def folders():
    return {p.name: p for p in data.sourced_runs(RUNS)}


def load_run(key):
    path = folders()[key]
    meta = json.loads((path / "settings.json").read_text(encoding="utf8"))
    return dict(id=key, **report(meta, pd.read_csv(path / "summary.csv"), pd.read_csv(path / "equity.csv")))


def prices(payload, symbols):
    if "csv" in payload:
        return pd.read_csv(StringIO(payload["csv"]))
    raw = data.source(data.DATA, "history", symbols)
    return raw[raw.date >= raw.groupby("symbol").date.min().max()]


def dispatch(action, payload):
    if action in ("stream", "minutes", "candles", "chart-symbols", "add-symbol", "remove-symbol", "closing-prices"):
        from trading_research.dashboard.market import market
        return market(action, payload)
    if action == "cache":
        return dict(cache=data.manifest(), update=daily_update.status())
    if action == "refresh":
        return daily_update.update(force=True)
    if action == "check-closes":
        with daily_update.exclusive():
            return massive_check.check(data.manifest(), force=True)
    if action == "analytics":
        folder = folders()[payload["id"]]
        meta = json.loads((folder / "settings.json").read_text(encoding="utf8"))
        result = analyze(pd.read_csv(folder / "equity.csv"), meta["plan"]["starting_cash"],
                         payload["rule"], payload["window"])
        result["rolling"] = records(result["rolling"])
        result["correlation"] = json.loads(result["correlation"].to_json())
        return result
    if action == "run":
        return load_run(payload["id"])
    if action == "journal":
        return records(pd.read_csv(folders()[payload["id"]] / "orders.csv"))
    if action == "orders":
        return (folders()[payload["id"]] / "orders.csv").read_text(encoding="utf8")
    if action == "archive":
        return json.loads(data.archive_path().read_text(encoding="utf8"))
    if action == "trial":
        key = payload["id"]
        spec = forward.trials()[key]
        result = forward.latest(key)
        if result:
            meta = dict(plan=spec["plan"], symbols=spec["symbols"], universe=spec["universe"],
                        risk_profile=spec["risk"], start=spec["dates"][-spec["sessions"]], end=result["end"])
            result["report"] = report(meta, pd.read_csv(StringIO(result["summary"])),
                                      pd.read_csv(StringIO(result.pop("equity"))))
        return dict(spec=spec, result=result, local=local(spec["symbols"]))
    if action == "update":
        key = payload["id"]
        symbols = forward.trials()[key]["symbols"]
        # Alpaca later replaces these rows, which would change prices the trial already graded.
        if "csv" not in payload and data.manifest().get("massive_sessions"):
            raise ValueError("Forward trials wait until Alpaca replaces the Massive fallback sessions.")
        forward.evaluate(key, lambda: prices(payload, symbols))
        return key

    cfg = config.load()
    if action in ("paper", "paper-send"):
        from trading_research.dashboard.market import client
        from trading_research.paper import runner
        result = (runner.preview if action == "paper" else runner.send)(client(), cfg)
        return json.loads(json.dumps(result, default=str))
    if action == "ai-pick":
        return picks.pick(cfg, news=picks.headlines)
    if action == "research":
        return research.state(cfg)
    if action == "research-run":
        from trading_research.dashboard.market import client
        try:
            news = research.headlines(client(), cfg["groups"][research.group(cfg)])
        except Exception:  # ideas do not need news
            news = []
        return research.start(cfg, headlines=news)
    if action == "research-stop":
        return research.STOP.set()
    if action == "research-approve":
        return research.approve(payload["name"])
    if action == "research-dismiss":
        return research.dismiss(payload["name"])
    if action == "research-remove":
        return research.remove(payload["name"])
    if action == "ai-trial":
        saved = picks.picks()
        symbols = picks.settings(cfg)[0]
        graded = picks.grade(cfg, data.source(data.DATA, "history", symbols), saved) if saved else None
        if graded:
            graded["equity"] = records(graded["equity"])
        return dict(picks=saved[::-1], grade=graded)
    groups = cfg["groups"]
    profiles = {k: v for k, v in cfg["drawdown"].items() if k != "combined"}
    if action == "init":
        runs, metas = [], []
        for key, path in folders().items():
            meta = json.loads((path / "settings.json").read_text(encoding="utf8"))
            metas.append(meta)
            runs.append(dict(id=key, **{k: meta.get(k) for k in ("universe", "risk_profile", "start", "end",
                                                                  "final_check", "created_utc")}))
        finals = [r for r in runs if r["final_check"]]
        # Skeptic checks also use the held-out years.
        checked = study.tried([m for m in metas if m.get("final_check")]) | {
            study.setting(e["spec"]) for e in skeptic.history()}
        return dict(groups=groups, local={k: local(v) for k, v in groups.items()}, profiles=profiles,
                    cache=data.manifest(), update=daily_update.status(), archive=data.archive_path().exists(),
                    morning=data.available(cfg["limits"]["watchlist"], "bars"),
                    risk=cfg["study"]["default_risk"], default_group=cfg["study"]["default_group"],
                    hindsight=cfg["study"]["hindsight_groups"], cash=cfg["study"]["starting_cash"],
                    bps=cfg["study"]["bps"], cap=cfg["limits"]["max_position_pct"],
                    loss=cfg["limits"]["daily_loss_limit_pct"], orders=cfg["limits"]["max_orders_per_run"],
                    runs=runs, trials=forward.trials(), events=forward.history(),
                    strategies=cfg["strategies"], trial_defaults=cfg["trials"],
                    paper=cfg.get("paper", {}), ai=cfg.get("ai", {}), added=cfg.get("added", []), holdout=cfg["study"]["holdout_start"],
                    tried=len(study.tried(metas) | skeptic.tried()), final_checks=len(finals) + len(skeptic.history()),
                    rechecked=[n for n, s in cfg["strategies"].items() if study.setting(s) in checked])
    group, risk = payload["group"], payload["risk"]
    if risk not in profiles:
        raise ValueError("Select a daily risk profile.")
    symbols = groups[group]
    settings = payload["settings"]
    plan = replace(study.study_plan(cfg, risk), starting_cash=settings["cash"], bps=settings["bps"],
                   cap=settings["cap"], loss_limit=settings["loss"], max_orders=settings["orders"])
    if action == "skeptic":
        return skeptic.check(cfg, payload["name"])
    if action == "register":
        return forward.register(plan, symbols, group, risk, payload["sessions"], cfg["trials"]["benchmarks"])
    if action == "compare":
        # The [paper] strategies, or every strategy before any is admitted.
        members = cfg.get("paper", {}).get("strategies") or list(cfg["strategies"])
        result = study.compare(prices(payload, symbols), plan, symbols, members=members,
                               # An uploaded CSV is your own data, so only the cache keeps years held out.
                               holdout=None if "csv" in payload else cfg["study"]["holdout_start"],
                               final=payload.get("final") is True)
        result[0].update(universe=group, risk_profile=risk,
                         price_source=data.CSV if "csv" in payload else data.PROVIDER,
                         cache=None if "csv" in payload else data.manifest())
        return study.save_run(result, RUNS).name
    if action == "intraday":
        minutes = payload["minutes"]
        if minutes not in (5, 15):
            raise ValueError("Select 5 or 15 minutes.")
        raw = (pd.read_csv(StringIO(payload["csv"])) if "csv" in payload else
               data.source(data.DATA, "bars", cfg["limits"]["watchlist"]))
        row, curve, trades = intraday.morning(intraday.prepare(raw), minutes, plan)
        return dict(summary=records(pd.DataFrame([row]))[0], equity=records(curve.reset_index()),
                    orders=trades.to_csv(index=False), cash=plan.starting_cash, minutes=minutes)
    raise ValueError("Unknown operation")


def local(symbols):
    return data.available(symbols)


class Handler(BaseHTTPRequestHandler):
    def allowed(self):
        port = self.server.server_port
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def respond(self, body, mime="application/json", status=200):
        if not isinstance(body, bytes):
            body = json.dumps(body, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data:; frame-ancestors 'none'; object-src 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if not self.allowed() or path not in FILES:
            return self.send_error(404)
        name, mime = FILES[path]
        self.respond((STATIC / name).read_bytes(), mime)

    def do_POST(self):
        if (not self.allowed() or self.headers.get("Origin") != "http://" + self.headers["Host"]
                or self.headers.get_content_type() != "application/json" or not self.path.startswith("/api/")):
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 100_000_000:
                raise ValueError("Request must be between 1 byte and 100 MB.")
            payload = json.loads(self.rfile.read(length))
            self.respond(dispatch(self.path[5:], payload))
        except (KeyError, ValueError, TypeError, IndexError, AttributeError, OSError, RuntimeError,
                OverflowError, sqlite3.Error) as exc:
            self.respond({"error": str(exc)}, status=400)


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler) as server:
        daily_update.start()
        server.serve_forever()
