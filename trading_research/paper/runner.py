"""Send the admitted strategies' daily signals to the Alpaca paper account. Only on request, once per session.

The strategies listed under [paper] in config.toml split one budget equally: that is the portfolio. Each
strategy's holdings and cash come from its own filled orders in the shared ledger, so several strategies
stay separate inside one paper account. Every order still passes the guardrails in guardrails.py.
"""
from contextlib import closing
from datetime import datetime, timezone
import sqlite3

import pandas as pd

from trading_research import config, data
from trading_research.alpaca_history import NY
from trading_research.backtest import study
from trading_research.backtest.research import hit, size
from trading_research.daily_update import target
from trading_research.paper import execution
from trading_research.strategies import daily

LEDGER = config.ROOT / "logs" / "decisions.jsonl"  # shared with the agent, so an unresolved order blocks both
RUNS = config.ROOT / "logs" / "paper-runs.sqlite3"
SOURCE = "strategy:"
PORTFOLIO = "(portfolio)"


def settings(cfg):
    paper = cfg.get("paper", {})
    names, budget = paper.get("strategies", []), paper.get("budget")
    if not isinstance(names, list) or len(set(names)) != len(names) or not set(names) <= set(cfg["strategies"]):
        raise ValueError("config.toml: [paper] strategies must list unique names from [strategies].")
    if type(budget) not in (int, float) or not budget > 0:
        raise ValueError("config.toml: [paper] budget must be a positive amount.")
    return names, budget


def books(rows, names, budget):
    """Cash, shares and last buy date per strategy, from its own filled paper orders."""
    out = {n: dict(cash=budget / len(names), qty={}, since={}) for n in names}
    for e in rows:
        source = e.get("source", "")
        book = out.get(source.removeprefix(SOURCE)) if source.startswith(SOURCE) else None
        if book is None or not e.get("filled_qty"):
            continue
        sign = 1 if e["side"] == "buy" else -1
        symbol = e["symbol"]
        book["qty"][symbol] = book["qty"].get(symbol, 0) + sign * e["filled_qty"]
        book["cash"] -= sign * e["filled_qty"] * e["filled_price"]
        if sign > 0:
            book["since"][symbol] = str(pd.Timestamp(e["time"]).tz_convert(NY).date())
        if not round(book["qty"][symbol], 6):
            del book["qty"][symbol]
    return out


def connect():
    RUNS.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(RUNS, timeout=30)
    db.execute("""CREATE TABLE IF NOT EXISTS runs (session TEXT, strategy TEXT, equity REAL, paused INTEGER,
                  created TEXT, PRIMARY KEY (session, strategy))""")
    return db


def history(db):
    """Peak equity and pause state per strategy over earlier sessions. A pause never lifts on its own."""
    return {name: (peak, bool(paused)) for name, peak, paused in
            db.execute("SELECT strategy, MAX(equity), MAX(paused) FROM runs GROUP BY strategy")}


def plan(cfg, close, rows, past):
    """Orders for the next session from the last completed close, with the daily replay's sizing and pauses."""
    names, budget = settings(cfg)
    p = study.study_plan(cfg, cfg["study"]["default_risk"])
    fee, last = p.bps / 10000, close.iloc[-1]
    held = books(rows, names, budget)

    def paused(name, equity, start, pause):
        peak, before = past.get(name, (start, False))
        return before or hit(equity, max(peak, start, equity), pause)

    out = []
    for name in names:
        book, spec = held[name], cfg["strategies"][name]
        buy, sell = daily.signals(close, spec)
        equity = book["cash"] + sum(q * last[s] for s, q in book["qty"].items())
        stop = paused(name, equity, budget / len(names), p.pause)
        orders = []
        # Exits stay pending until filled, like the replay's deferred exits.
        for symbol, qty in sorted(book["qty"].items()):
            if sell[symbol].loc[book["since"].get(symbol, close.index[0]):].any():
                orders.append(dict(symbol=symbol, side="sell", qty=int(round(qty)),
                                   reason=f"{name} exit signal on {symbol}"))
        cash = book["cash"]
        for symbol in buy.columns[buy.iloc[-1].to_numpy()]:
            if symbol in book["qty"] or stop:
                continue
            unit = last[symbol] * (1 + p.gap_reserve) * (1 + fee)
            qty = int(size(p, equity, last[symbol]))
            if qty >= 1 and qty * unit <= min(cash, p.cap * equity):
                cash -= qty * unit
                orders.append(dict(symbol=symbol, side="buy", qty=qty, reason=f"{name} entry signal on {symbol}"))
        out.append(dict(name=name, equity=equity, paused=stop, holdings=book["qty"], orders=orders))
    total = sum(s["equity"] for s in out)
    combined = paused(PORTFOLIO, total, budget, p.combined) if out else False
    if combined:  # a portfolio-wide pause blocks every new buy; exits still go out
        for s in out:
            s["orders"] = [o for o in s["orders"] if o["side"] == "sell"]
    return dict(signal_date=str(close.index[-1].date()), budget=budget, equity=total, paused=combined,
                strategies=out)


def prices(cfg):
    symbols = sorted(set(cfg["limits"]["watchlist"]) | {"SPY"})
    raw = data.source(data.DATA, "history", symbols)
    return raw.pivot(index="date", columns="symbol", values="close").sort_index()


def ledger_rows(broker):
    """Refresh fills first. Unconfirmed strategy orders would make the books wrong, so they stop a run."""
    errors = execution.sync(broker, LEDGER)
    with execution.ledger(LEDGER) as db:
        rows = execution.rows(db)
    waiting = [r for r in rows if r.get("source", "").startswith(SOURCE) and r.get("broker_status") not in execution.FINAL]
    return rows, errors + [f"{r['symbol']} {r['side']} order is still {r.get('broker_status', r['status'])}"
                           for r in waiting]


def preview(broker, cfg):
    names, _ = settings(cfg)
    rows, waiting = ledger_rows(broker)
    with closing(connect()) as db:
        past = history(db)
    result = plan(cfg, prices(cfg), rows, past) if names else dict(strategies=[])
    return dict(result, waiting=waiting, admitted=names, cache_end=data.manifest().get("end"))


def send(broker, cfg, now=None):
    now = now or datetime.now(timezone.utc)
    names, budget = settings(cfg)
    if not names:
        raise ValueError("No strategies admitted. List them under [paper] strategies in config.toml.")
    if not broker.market_open():
        raise ValueError("The market is closed. Send after 09:30 New York time.")
    end = target(now)
    if data.manifest().get("end") != end:
        raise ValueError(f"Prices must run through {end}. Refresh Alpaca data first.")
    rows, waiting = ledger_rows(broker)
    if waiting:
        raise ValueError("Earlier paper orders are not final yet: " + "; ".join(waiting))
    session = str(now.astimezone(NY).date())
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM runs WHERE session=?", (session,)).fetchone():
            raise ValueError(f"Paper orders for {session} were already sent.")
        before = [n for (n,) in db.execute("SELECT strategy FROM runs WHERE strategy!=? AND session="
                                           "(SELECT MAX(session) FROM runs)", (PORTFOLIO,))]
        everyone = list(dict.fromkeys(before + names))
        if set(before or names) != set(names) and any(b["qty"] for b in books(rows, everyone, budget).values()):
            raise ValueError("Change [paper] strategies only while every strategy holds nothing.")
        result = plan(cfg, prices(cfg), rows, history(db))
        # Recorded before any order goes out, so a second click cannot send the same session twice.
        for name, equity, stop in [(s["name"], s["equity"], s["paused"]) for s in result["strategies"]] + [
                (PORTFOLIO, result["equity"], result["paused"])]:
            db.execute("INSERT INTO runs VALUES (?,?,?,?,?)", (session, name, equity, stop, now.isoformat()))
    halted = False
    for s in result["strategies"]:
        count = 0
        for o in s["orders"]:
            if halted:
                o["result"] = dict(status="blocked", why=execution.UNCERTAIN)
                continue
            r = execution.place(broker, {k: o[k] for k in ("symbol", "side", "qty")}, o["reason"],
                                SOURCE + s["name"], LEDGER, count=count)
            o["result"] = r
            count += r["status"] in ("submitted", "unknown")
            halted = r["status"] == "unknown"
    return dict(result, session=session)
