"""Compatibility launcher. The archived API below remains for regression tests."""
if __name__ == "__main__":
    import sys
    from trading_research.futures.server import serve
    serve(int(sys.argv[1]))
    raise SystemExit

from dataclasses import replace
from datetime import datetime, timezone
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
import json
import sqlite3
import sys
from urllib.parse import urlsplit

import pandas as pd

from trading_research import config, data, daily_update, massive_check
from trading_research.ai import picks, research
from trading_research.discovery import pipeline, quant
from trading_research.backtest import allocation, books, checkpoints, models, forward, intraday, montecarlo, skeptic, study, walkforward
from trading_research.dashboard.analytics import analyze

STATIC = config.ROOT / "frontend" / "dist"
RUNS = config.ROOT / "logs" / "runs"
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/calendar.css": ("calendar.css", "text/css"),
         "/app.css": ("app.css", "text/css"), "/licenses.txt": ("licenses.txt", "text/plain"),
         "/app.js.LEGAL.txt": ("app.js.LEGAL.txt", "text/plain")}


for font in ("plex-sans.woff2", "plex-mono.woff2", "plex-medium.woff2"):
    FILES["/" + font] = (font, "font/woff2")


def records(df):
    return json.loads(df.to_json(orient="records", date_format="iso", double_precision=12))


def report(meta, summary, equity):
    return dict(meta=meta, summary=records(summary), equity=records(equity))


def folders():
    return {p.name: p for p in data.sourced_runs(RUNS)}


def archive_inventory():
    """Retain evidence of historical exposure even after clearing the active reports."""
    paths = (RUNS.parent / "archive" / "phase-0" / "runs").glob("*/settings.json")
    return [json.loads(path.read_text(encoding="utf8")) for path in paths if not path.parent.is_symlink()]


def load_run(key):
    path = folders()[key]
    meta = json.loads((path / "settings.json").read_text(encoding="utf8"))
    return dict(id=key, **report(meta, pd.read_csv(path / "summary.csv"), pd.read_csv(path / "equity.csv")))


def prices(payload, symbols):
    if "csv" in payload:
        return pd.read_csv(StringIO(payload["csv"]))
    raw = data.source(data.DATA, "history", symbols)
    return raw[raw.date >= raw.groupby("symbol").date.min().max()]


def desk_status(now=None):
    """Calendar and local records only. Opening the desk never reconciles orders."""
    from trading_research.paper import runner, execution
    now = now or datetime.now(timezone.utc)
    cal = picks.calendar(now)
    minute = pd.Timestamp(now).floor("min")
    day = cal.minute_to_session(minute, direction="next")
    status = dict(session=str(day.date()), market_open=cal.session_open(day) <= minute < cal.session_close(day),
                  next_pick=picks.session(now)[0], target=daily_update.target(now))
    ledger = runner.LEDGER.with_suffix(".sqlite3")
    try:
        rows = []
        if ledger.exists():
            with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True)) as db:
                rows = execution.rows(db)
        status["unresolved"] = sum(r.get("broker_status") not in execution.FINAL for r in rows)
        status["synced"] = max((r["synced_at"] for r in rows if r.get("synced_at")), default=None)
    except (sqlite3.Error, ValueError, OSError):
        status["unresolved"] = None
    try:
        status["paper"] = []
        if runner.RUNS.exists():
            with closing(sqlite3.connect(runner.RUNS.as_uri() + "?mode=ro", uri=True)) as db:
                status["paper"] = [dict(date=d, equity=v, paused=bool(p)) for d, v, p in db.execute(
                    "SELECT session,equity,paused FROM runs WHERE strategy=? ORDER BY session", (runner.PORTFOLIO,))]
    except (sqlite3.Error, OSError):
        status["paper"] = None
    return status


def dispatch(action, payload):
    if action == "desk-status":
        return desk_status()
    if action == "broker-clock":
        from trading_research.dashboard.market import client
        return dict(market_open=client().market_open(), at=datetime.now(timezone.utc).isoformat())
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
        if "csv" in payload:
            data.update_csv_trial(key, lambda: prices(payload, forward.trials()[key]["symbols"]),
                                  payload.get("csv_origin"))
            return key
        symbols = forward.trials()[key]["symbols"]
        # Alpaca later replaces these rows, which would change prices the trial already graded.
        if data.manifest().get("massive_sessions"):
            raise ValueError("Forward trials wait until Alpaca replaces the Massive fallback sessions.")
        forward.evaluate(key, lambda: prices(payload, symbols))
        return key
    if action == "checkpoints":
        # Read-only progress against frozen rules. Real trials and synthetic fixtures are returned apart.
        try:
            through = data.manifest().get("end")
        except (OSError, ValueError):
            through = None
        return dict(real=checkpoints.collect(through, [checkpoints.ai_item(config.load())]),
                    synthetic=checkpoints.load_synthetic())
    if action == "walkforward-runs":
        attempts = skeptic.history()
        sweeps = [dict(time=e["time"], name=e["name"], verdict=e["verdict"], spec=e["spec"], axes=e["axes"],
                       sweep=e["sweep"], chosen_sharpe=e["sweep"][0]["sharpe"]) for e in attempts if "sweep" in e]
        runs, corrupt = walkforward.scan()
        return dict(runs=runs, sweeps=sweeps, missing_sweeps=len(attempts) - len(sweeps), corrupt=corrupt)
    if action == "walkforward-run":
        return walkforward.load(payload["id"])
    if action == "montecarlo-runs":
        return montecarlo.runs()
    if action == "montecarlo-run":
        return montecarlo.load(payload["id"])
    if action == "models":
        return models.load_synthetic()
    if action == "allocation":
        return allocation.load_synthetic()
    if action == "books-runs":
        return books.runs()
    if action == "books-run":
        return books.load(payload["id"])
    if action.startswith("gold-"):
        # Read-only gold workspace: no equity journals, approvals, trials, orders or network.
        from trading_research.dashboard import gold
        return gold.dispatch(action, payload)

    cfg = config.load()
    if action in ("strategy-manager", "strategy-review"):
        from trading_research.dashboard import strategies
        profiles = strategies.profiles(cfg, folders())
        if action == "strategy-review":
            return strategies.annotate(profiles, payload)
        return dict(profiles=profiles, decisions=strategies.DECISIONS)
    if action in ("paper", "paper-send"):
        from trading_research.dashboard.market import client
        from trading_research.paper import runner
        result = (runner.preview if action == "paper" else runner.send)(client(), cfg)
        return json.loads(json.dumps(result, default=str))
    if action == "ai-pick":
        return picks.pick(cfg, news=picks.headlines)
    if action == "research":
        state = research.state(cfg)
        if payload.get("catalog"):
            state.update(library=quant.catalog(cfg, state["log"]), batch_limit=quant.MAX_BATCH,
                         settings_limit=quant.MAX_SETTINGS)
        return state
    if action == "quant-run":
        return quant.start(cfg, payload.get("ids"))
    if action == "research-run":
        from trading_research.dashboard.market import client
        try:
            news = research.headlines(client(), cfg["groups"][research.group(cfg)])
        except Exception:  # ideas do not need news
            news = []
        return research.start(cfg, headlines=news)
    if action == "research-stop":
        return pipeline.STOP.set()
    if action == "research-approve":
        return pipeline.approve(payload["name"])
    if action == "research-dismiss":
        return pipeline.dismiss(payload["name"])
    if action == "research-remove":
        return pipeline.remove(payload["name"])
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
            runs.append(dict(id=key, **{k: meta.get(k) for k in ("universe", "risk_profile", "start", "end", "price_source", "csv_origin",
                                                                  "final_check", "created_utc")}))
        archived = archive_inventory()
        sourced = [m for m in archived if m.get("price_source") == data.PROVIDER]
        metas.extend(sourced)
        finals = [m for m in metas if m.get("final_check")]
        exposed = [m for m in metas if m.get("final_check") or m["end"] >= cfg["study"]["holdout_start"]]
        # Skeptic checks also use the held-out years.
        checked = study.tried(exposed) | {
            study.setting(e["spec"]) for e in skeptic.history()}
        return dict(groups=groups, local={k: local(v) for k, v in groups.items()}, profiles=profiles,
                    limits=cfg["limits"], drawdown=cfg["drawdown"],
                    cache=data.manifest(), update=daily_update.status(), archive=data.archive_path().exists(),
                    morning=data.available(cfg["limits"]["watchlist"], "bars"),
                    risk=cfg["study"]["default_risk"], default_group=cfg["study"]["default_group"],
                    hindsight=cfg["study"]["hindsight_groups"], cash=cfg["study"]["starting_cash"],
                    bps=cfg["study"]["bps"], cap=cfg["limits"]["max_position_pct"],
                    loss=cfg["limits"]["daily_loss_limit_pct"], orders=cfg["limits"]["max_orders_per_run"],
                    runs=runs, trials=forward.trials(), events=forward.history(),
                    inventory=dict(archived=len(archived), alpaca=len(sourced),
                                   development=sum(1 for _ in (RUNS / "development").glob("*/settings.json"))),
                    strategies=cfg["strategies"], trial_defaults=cfg["trials"],
                    paper=cfg.get("paper", {}), ai=cfg.get("ai", {}), added=cfg.get("added", []), holdout=cfg["study"]["holdout_start"],
                    tried=len(study.tried(metas) | skeptic.tried() | walkforward.tried()), final_checks=len(finals) + len(skeptic.history()),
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
        if "csv" in payload and payload.get("final"):
            raise ValueError("Final checks require the Alpaca cache.")
        # The [paper] strategies, or every strategy before any is admitted.
        members = cfg.get("paper", {}).get("strategies") or list(cfg["strategies"])
        result = study.compare(prices(payload, symbols), plan, symbols, members=members,
                               # An uploaded CSV is your own data, so only the cache keeps years held out.
                               holdout=None if "csv" in payload else cfg["study"]["holdout_start"],
                               final=payload.get("final") is True)
        result[0].update(universe=group, risk_profile=risk)
        path = data.save_comparison(result, RUNS, "csv" not in payload, payload.get("csv_origin"))
        if result[0]["environment"] == "development":
            return dict(development=True, id=path.name, summary=records(result[1]))
        return path.name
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
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            # A tab closed during a dashboard refresh. There is no client to report to.
            return
        except (KeyError, ValueError, TypeError, IndexError, AttributeError, OSError, RuntimeError,
                OverflowError, sqlite3.Error) as exc:
            self.respond({"error": str(exc)}, status=400)
