"""AI forward trial. `claude -p` on your Claude subscription picks long positions before each session.

One pick per session, saved with a timestamp before that session opens, and never redone, so a bad pick
cannot be swapped for a better one. Picks are graded on later prices only. Nothing here sends orders.
"""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
import re
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

import exchange_calendars as xc
import pandas as pd

from trading_research import config, data
from trading_research.alpaca_history import NY
from trading_research.backtest import forward
from trading_research.strategies.indicators import daily_snapshot

DB = config.ROOT / "logs" / "ai-picks.sqlite3"
SYSTEM = """You are a quantitative analyst running a forward test. Use only the data in the message.
Choose long positions to hold from the next session's open to the following session's open, or none.
Reply with one JSON object and nothing else: {"picks": ["TICKER", ...], "reason": "one or two sentences"}"""


def settings(cfg):
    ai = cfg.get("ai", {})
    group, limit = ai.get("group"), ai.get("max_picks")
    if group not in cfg["groups"] or "SPY" not in cfg["groups"][group]:
        raise ValueError("config.toml: [ai] group must name a [groups] entry that includes SPY.")
    if type(limit) is not int or limit < 1:
        raise ValueError("config.toml: [ai] max_picks must be a whole number of at least 1.")
    if type(ai.get("min_trades")) is not int or ai["min_trades"] < 1:
        raise ValueError("config.toml: [ai] min_trades must be a whole number of at least 1.")
    return cfg["groups"][group], limit


def calendar(now):
    return xc.get_calendar("XNYS", start=str(now.year - 1) + "-01-01", end=str(now.year + 1) + "-12-31")


def session(now):
    """The next session to open after `now`, and the last completed session before it."""
    cal = calendar(now)
    opens = cal.next_open(pd.Timestamp(now))
    day = cal.minute_to_session(opens)
    return str(day.date()), opens, str(cal.previous_session(day).date())


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=30)
    db.execute("""CREATE TABLE IF NOT EXISTS picks (session TEXT PRIMARY KEY, created TEXT, opens TEXT,
                  picks TEXT, reason TEXT, data_end TEXT, response TEXT)""")
    if "news" not in [c[1] for c in db.execute("PRAGMA table_info(picks)")]:  # added after the first picks
        db.execute("ALTER TABLE picks ADD COLUMN news TEXT")
    return db


def picks():
    if not DB.exists():
        return []
    with closing(connect()) as db:
        return [dict(session=s, created=c, opens=o, picks=json.loads(p), reason=r, data_end=e)
                for s, c, o, p, r, e in db.execute(
                    "SELECT session,created,opens,picks,reason,data_end FROM picks ORDER BY session")]


def prompt(raw, symbols, day, limit, news=()):
    rows = []
    for symbol in symbols:
        frame = raw[raw.symbol == symbol].sort_values("date")
        close = frame.close.reset_index(drop=True)
        snap = daily_snapshot(frame.assign(date=frame.date.dt.strftime("%Y-%m-%d")).to_dict("records"), today=day)
        rows.append(dict(symbol=symbol, **{f"return_{n}d_pct": round(100 * (close.iloc[-1] / close.iloc[-1 - n] - 1), 2)
                                           for n in (1, 5, 20, 60)}, **snap))
    choices = [s for s in symbols if s != "SPY"]
    headlines = "\n".join(f"{n['time'][:16]} [{','.join(n['symbols'])}] {n['headline']}" for n in news)
    return (f"Next session: {day}. Choose at most {limit} of {', '.join(choices)}. SPY is the benchmark only. "
            f"An empty list means cash.\nDaily data through the last completed session:\n"
            + json.dumps(rows, separators=(",", ":"))
            + "\nRecent headlines from Alpaca News, newest first:\n" + (headlines or "none available"))


def ask(text, system=SYSTEM, tools="", model=None):
    """Run `claude -p` on the signed-in subscription, with no tools unless named. Never the paid API."""
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    extra = (["--allowedTools", tools] if tools else []) + (["--model", model] if model else [])
    with TemporaryDirectory() as folder:
        done = subprocess.run([shutil.which("claude") or "claude", "-p", "--output-format", "json", "--tools", tools,
                               "--strict-mcp-config", "--no-session-persistence", "--system-prompt", system, *extra],
                              input=text, capture_output=True, text=True, encoding="utf8", timeout=900,
                              cwd=folder, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        out = json.loads(done.stdout)
        if done.returncode or out.get("is_error"):
            raise ValueError
        return out["result"]
    except (ValueError, KeyError, TypeError):
        raise RuntimeError("claude -p failed. Run `claude` once to sign in, and check your plan's usage limits.") from None


def parse(text, symbols, limit):
    match = re.search(r"\{.*\}", text, re.S)
    try:
        reply = json.loads(match.group()) if match else None
        chosen, reason = reply["picks"], reply["reason"]
    except (ValueError, KeyError, TypeError):
        raise ValueError("The AI reply was not the expected JSON.") from None
    allowed = set(symbols) - {"SPY"}
    if (not isinstance(chosen, list) or len(chosen) > limit or len(set(chosen)) != len(chosen)
            or not set(chosen) <= allowed or not isinstance(reason, str) or not reason.strip()):
        raise ValueError(f"The AI must pick at most {limit} unique symbols from {', '.join(sorted(allowed))}.")
    return sorted(chosen), reason.strip()[:2000]


def pick(cfg, now=None, ask=ask, news=lambda symbols: []):
    """Save the pick for the next session. Refuses a second pick for the same session.
    `news(symbols)` returns recent headlines, saved with the pick so its inputs stay on record."""
    now = now or datetime.now(timezone.utc)
    symbols, limit = settings(cfg)
    day, opens, previous = session(now)
    if data.manifest().get("end") != previous:
        raise ValueError(f"Prices must run through {previous}. Refresh Alpaca data first.")
    with closing(connect()) as db:
        if db.execute("SELECT 1 FROM picks WHERE session=?", (day,)).fetchone():
            raise ValueError(f"The pick for {day} is already saved. Picks are never redone.")
    raw = data.source(data.DATA, "history", symbols)
    try:
        headlines = news(symbols)
    except Exception as exc:  # a pick without headlines still counts; the missing news is on record
        print("News unavailable:", type(exc).__name__, flush=True)
        headlines = []
    response = ask(prompt(raw, symbols, day, limit, headlines))
    chosen, reason = parse(response, symbols, limit)
    created = datetime.now(timezone.utc)
    if created >= opens:
        raise ValueError(f"The reply arrived after the {day} open, so it can't count.")
    with closing(connect()) as db, db:
        db.execute("INSERT INTO picks (session,created,opens,picks,reason,data_end,response,news) VALUES (?,?,?,?,?,?,?,?)",
                   (day, created.isoformat(), opens.isoformat(), json.dumps(chosen), reason, previous, response,
                    json.dumps(headlines)))
    return dict(session=day, picks=chosen, reason=reason)


def grade(cfg, raw, saved):
    """Hold the picks from each session's open to the next open. A session without a pick is cash.
    Graded by the forward trials' rule: beat every [trials] benchmark after enough separate trades."""
    if not saved:
        return None
    symbols, _ = settings(cfg)
    fee = cfg["study"]["bps"] / 10000
    sessions = cfg["trials"]["sessions"]
    opens = raw[raw.symbol.isin(symbols)].pivot(index="date", columns="symbol", values="open").sort_index()
    moves = (opens.shift(-1) / opens - 1).iloc[:-1]
    moves = moves[moves.index >= pd.Timestamp(saved[0]["session"])].iloc[:sessions]
    chosen = {pd.Timestamp(p["session"]): p["picks"] for p in saved}
    others = [s for s in symbols if s != "SPY"]
    before, ai, picked, orders = pd.Series(0., index=others), [], [], []
    for day, move in moves.iterrows():
        names = chosen.get(day, [])
        weights = pd.Series(0., index=others)
        weights[names] = 1 / len(names) if names else 0
        ai.append(float(weights @ move[others]) - fee * float((weights - before).abs().sum()))
        picked.append(day in chosen)
        # A held symbol is one position until it is dropped, as the trials count separate trades.
        orders += [dict(rule="AI", status="filled", side=side, symbol=s, session=str(day.date()))
                   for side, held in (("sell", before[before > 0].index.difference(names)),
                                      ("buy", pd.Index(names).difference(before[before > 0].index)))
                   for s in held]
        before = weights
    frame = pd.DataFrame({"AI": ai, "SPY": moves.SPY, "Equal basket": moves[others].mean(axis=1), "Cash": 0.,
                          "picked": picked}, index=moves.index)

    def total(col, rows=frame):
        return 100 * float((1 + rows[col]).prod() - 1)

    benchmarks = cfg["trials"]["benchmarks"]
    targets = {b: total(b) for b in benchmarks}
    result = total("AI")
    done = len(frame)
    spec = dict(minimum={"AI": cfg["ai"]["min_trades"]}, control={"AI": None}, benchmarks=benchmarks, sessions=sessions)
    summary = pd.DataFrame([dict(rule=k, return_pct=total(k), paused=False) for k in ("AI", *benchmarks)])
    verdict = forward.grade(spec, summary, pd.DataFrame(orders, columns=["rule", "status", "side", "symbol", "session"]),
                            done)[0]
    matched = frame[frame.picked]
    curve = (1 + frame[["AI", "SPY", "Equal basket"]]).cumprod() * cfg["study"]["starting_cash"]
    return dict(result=verdict["Result"], trades=verdict["Separate trades"], min_trades=verdict["Required"],
                sessions=done, required=sessions, picks=int(frame.picked.sum()),
                missed=int((~frame.picked).sum()), ai_pct=result, benchmarks=targets,
                matched={c: total(c, matched) for c in ("AI", "SPY", "Equal basket")} if len(matched) else {},
                equity=curve.reset_index())


def headlines(symbols):
    from trading_research.dashboard.market import client
    from trading_research.ai.research import headlines as recent
    return recent(client(), symbols)


if __name__ == "__main__":
    # For Task Scheduler: run before 09:30 New York time on session days.
    print(pick(config.load(), news=headlines))
