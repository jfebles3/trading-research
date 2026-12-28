"""Practice drill: several bots share one pretend account on past market days. It has no broker, feed or live order code.

The days come from the development history earlier tests already used, so a result here is never evidence about a bot.

Bots only ask to trade. One risk manager decides, so two bots can never fight over the account.
Each step reads closed minutes only and enters at the next open, the same way the tests do.
"""
from __future__ import annotations

from collections import namedtuple
from contextlib import closing
from datetime import datetime, timedelta
from functools import lru_cache
import json
from math import ceil
from pathlib import Path
import random
import sqlite3
from threading import Lock

from . import lab, prop, setups
from .contracts import contract
from .replay import Bar

DATABASE = Path(__file__).resolve().parents[2] / "logs/futures/desk.sqlite3"
SYMBOL = "MNQH27"
MINUTES = 390  # a full session. Half days are shorter
AHEAD = 30  # days copied from the price history at a time, because reading it takes seconds
DAILY_LOSS = 2 * lab.RISK  # stop for the day after about two full losses
REWARD = 1.0
SCHEMA = """
CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY CHECK (id=1), value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS days (account INTEGER NOT NULL, session INTEGER NOT NULL, value TEXT NOT NULL, PRIMARY KEY(account,session));
CREATE TABLE IF NOT EXISTS trades (id INTEGER PRIMARY KEY, account INTEGER NOT NULL, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS blocked (id INTEGER PRIMARY KEY, account INTEGER NOT NULL, value TEXT NOT NULL);
"""
_lock = Lock()
Practice = namedtuple("Practice", "date bars context")


def _copy_days(db, state):
    """Save the next few past days for this account. Each account starts at its own place in the history and wraps at the end."""
    try:
        days, contexts = setups.market()
    except (OSError, ValueError) as exc:
        raise ValueError("Practice needs the saved Nasdaq price history on this PC") from exc
    first = random.Random(f"practice {state['account']}").randrange(len(days))
    for number in range(state["session"], state["session"] + AHEAD):
        i = (first + number - 1) % len(days)
        bars = days[i].bars
        db.execute("INSERT OR IGNORE INTO days VALUES (?,?,?)", (state["account"], number, json.dumps(dict(
            date=days[i].date.isoformat(), opened=bars[0].at.isoformat(), symbol=bars[0].symbol, bars=_rows(bars), context=contexts[i]))))


@lru_cache(maxsize=4)
def _decode(text):
    value = json.loads(text)
    opened = datetime.fromisoformat(value["opened"])
    bars = tuple(Bar(opened + timedelta(minutes=i), value["symbol"], *row) for i, row in enumerate(value["bars"]))
    return Practice(value["date"], bars, setups.Context(*value["context"]))


def _day(db, state):
    find = lambda: db.execute("SELECT value FROM days WHERE account=? AND session=?", (state["account"], state["session"])).fetchone()
    row = find()
    if not row:
        _copy_days(db, state)
        row = find()
    return _decode(row[0])


def _open_next(state):
    state.update(session=state["session"] + 1, minute=-1, day_start=state["balance"], traded=[], day_stopped=False)


def _fresh(account=1, bots=None):
    state = dict(account=account, session=0, balance=0, floor=-RULES().max_loss, status="trading",
                 stopped=False, position=None, order=None, best=0, days=0,
                 bots=bots or {k: k in ("sweep_gap", "pullback", "opening") for k in setups.SETUPS if k != "odds"})
    _open_next(state)
    return state


def RULES():
    return prop.PRESETS[prop.FIRM]


# Prices and money for one position

def _side_cost():
    c = lab.COSTS
    return c["slippage_ticks"] + (c["spread_ticks"] + 1) // 2


def _unit_risk(stop):
    return stop * contract(SYMBOL).tick_cents + 2 * (_side_cost() * contract(SYMBOL).tick_cents + lab.COSTS["fee_cents"])


def _enter(order, bar):
    friction = _unit_risk(order["stop"]) - order["stop"] * contract(SYMBOL).tick_cents
    reach = ceil((_unit_risk(order["stop"]) * REWARD + friction) / contract(SYMBOL).tick_cents)
    side = order["side"]
    return order | dict(entry=bar.open_ticks + side * _side_cost(), stop_at=bar.open_ticks - side * order["stop"],
                        target_at=bar.open_ticks + side * reach)


def _worth(position, price):
    """Profit in cents, after both fees, if the position closed at this price."""
    moved = (price - position["side"] * _side_cost() - position["entry"]) * position["side"]
    return position["size"] * (moved * contract(SYMBOL).tick_cents - 2 * lab.COSTS["fee_cents"])


def _exit_price(position, bar):
    """(price, reason) if this bar closes the position. The stop wins when one bar touches both."""
    side = position["side"]
    if (bar.low_ticks <= position["stop_at"]) if side > 0 else (bar.high_ticks >= position["stop_at"]):
        return (min if side > 0 else max)(bar.open_ticks, position["stop_at"]), "Stop"
    if (bar.high_ticks >= position["target_at"]) if side > 0 else (bar.low_ticks <= position["target_at"]):
        return position["target_at"], "Target"
    return None


# The risk manager

def _refusal(state, side, stop):
    """Why this trade is not allowed, or None. Returned in the order a person would check it."""
    if state["position"] or state["order"]:
        held = (state["position"] or state["order"])["side"]
        return "Another bot is already in a trade" if held == side else "Another bot holds the opposite trade"
    if state["day_stopped"]:
        return "Daily loss limit reached"
    size = min(lab.RISK // _unit_risk(stop), lab.MOST)
    if size < 1:
        return "Stop is too wide for the risk limit"
    if state["balance"] - size * _unit_risk(stop) <= state["floor"]:
        return "A loss could fail the account"
    return None


def _settle(db, state, price, reason):
    p = state["position"]
    net = _worth(p, price)
    state["balance"] += net
    db.execute("INSERT INTO trades (account,value) VALUES (?,?)", (state["account"], json.dumps(dict(
        session=state["session"], bot=p["bot"], side=p["side"], size=p["size"], opened=p["opened"], closed=state["minute"], entry=p["entry"],
        exit=price - p["side"] * _side_cost(), reason=reason, net=net, risk=p["size"] * _unit_risk(p["stop"])))))
    state["position"] = None


def _minute(db, state):
    """Advance the practice clock by one minute."""
    rules = RULES()
    state["minute"] += 1
    i, (_, bars, context) = state["minute"], _day(db, state)
    bar, last = bars[i], i == len(bars) - 1
    if state["order"] and not last:
        state["position"], state["order"] = _enter(state["order"], bar) | dict(opened=i), None
    if state["position"]:
        done = (bar.open_ticks, "End of day") if last else _exit_price(state["position"], bar)
        if done:
            _settle(db, state, *done)
    state["order"] = None if last else state["order"]
    if state["balance"] <= state["floor"]:
        state["status"] = "failed"
        return
    if state["balance"] - state["day_start"] <= -DAILY_LOSS:
        state["day_stopped"] = True
    if last:
        state["days"] += bool(state["traded"])
        state["best"] = max(state["best"], state["balance"] - state["day_start"])
        state["floor"] = max(state["floor"], min(rules.lock, state["balance"] - rules.max_loss))
        needed = max(rules.target, round(state["best"] / rules.eval_consistency) if rules.eval_consistency else 0)
        if state["balance"] >= needed and state["days"] >= rules.min_days:
            state["status"] = "passed"
        else:
            _open_next(state)
        return
    if state["stopped"]:
        return
    seen = bars[:i + 1]
    for key, on in state["bots"].items():
        if not on or key in state["traded"]:
            continue
        hit = setups.find(key, seen, context, start=i)
        if not hit:
            continue
        why = _refusal(state, hit.side, hit.stop_ticks)
        state["traded"].append(key)  # one try per bot per day, the same as in the tests
        if why:
            db.execute("INSERT INTO blocked (account,value) VALUES (?,?)", (state["account"], json.dumps(
                dict(session=state["session"], minute=i, bot=key, side=hit.side, reason=why))))
        else:
            state["order"] = dict(bot=key, side=hit.side, stop=hit.stop_ticks, size=min(lab.RISK // _unit_risk(hit.stop_ticks), lab.MOST),
                                  marks=hit.marks)


# What the app calls

def _connect(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.executescript(SCHEMA)
    return db


def _load(db):
    row = db.execute("SELECT value FROM state").fetchone()
    state = json.loads(row[0]) if row else _fresh()
    # Accounts saved before the drill used past days ran on made-up prices. They end, and a new one opens.
    return _fresh(state["account"] + 1, state["bots"]) if "past" in state else state


def _save(db, state):
    db.execute("INSERT INTO state VALUES (1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value", (json.dumps(state),))


def _rows(bars):
    return [[b.open_ticks, b.high_ticks, b.low_ticks, b.close_ticks] for b in bars]


def _levels(c):
    named = [["Yesterday's high", c.prior_high], ["Yesterday's low", c.prior_low], ["Overnight high", c.night_high], ["Overnight low", c.night_low]]
    return [level for level in named if level[1] is not None]  # a contract change or a long break leaves some out


def _view(db, state):
    rules, today = RULES(), _day(db, state)
    bars = today.bars[:state["minute"] + 1]
    numbered = lambda v: (item := json.loads(v)) | dict(day=item["session"])
    rows = [numbered(v) for v, in db.execute("SELECT value FROM trades WHERE account=? ORDER BY id DESC", (state["account"],))]
    blocked = [numbered(v) for v, in db.execute("SELECT value FROM blocked WHERE account=? ORDER BY id DESC LIMIT 60", (state["account"],))]
    count = db.execute("SELECT COUNT(*) FROM blocked WHERE account=?", (state["account"],)).fetchone()[0]
    bots = [dict(key=key, name=setups.SETUPS[key][1], rule=setups.SETUPS[key][2], on=on) for key, on in state["bots"].items()]
    p = state["position"]
    # The last bar of a finished account has no later price, so there is nothing left to mark.
    if p:
        p = p | dict(open_net=_worth(p, bars[-1].close_ticks))
    return dict(practice=True, routing=False, account=state["account"], day=state["session"], date=today.date,
                minute=state["minute"], bars=_rows(bars), levels=_levels(today.context),
                status=state["status"], stopped=state["stopped"], day_stopped=state["day_stopped"], balance=state["balance"],
                today=state["balance"] - state["day_start"], floor=state["floor"], target=rules.target, firm=rules.name, risk=lab.RISK,
                daily_loss=DAILY_LOSS, position=p, order=state["order"], bots=bots, trades=rows[:200], trade_count=len(rows),
                wins=sum(t["net"] > 0 for t in rows), blocked=blocked, blocked_count=count)


def _change(path, change):
    with _lock, closing(_connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        state = _load(db)
        state = change(db, state) or state
        _save(db, state)
        return _view(db, state)


def state(path=None):
    return _change(path or DATABASE, lambda db, s: None)


def day(number, path=None):
    """One day of this account that already played, with what each bot saw before its trades. Later minutes stay hidden."""
    with _lock, closing(_connect(path or DATABASE)) as db:
        now = _load(db)
        if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= now["session"]:
            raise ValueError("That day has not been played")
        trades = [t for v, in db.execute("SELECT value FROM trades WHERE account=?", (now["account"],)) if (t := json.loads(v))["session"] == number]
        date, bars, context = _day(db, dict(account=now["account"], session=number))
    seen = []
    for t in trades:
        hit = setups.find(t["bot"], bars[:t["opened"]], context, start=t["opened"] - 1)
        if hit:
            opened = _enter(dict(side=hit.side, stop=hit.stop_ticks), bars[t["opened"]])
            seen.append(dict(opened=t["opened"], marks=hit.marks, stop_at=opened["stop_at"], target_at=opened["target_at"]))
    return dict(practice=True, routing=False, day=number, date=date, bars=_rows(bars[:now["minute"] + 1] if number == now["session"] else bars),
                levels=_levels(context), setups=seen)


def step(count, path=None):
    """Play the next few practice minutes."""
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MINUTES:
        raise ValueError(f"Step 1 to {MINUTES} minutes")

    def go(db, s):
        for _ in range(count):
            if s["status"] != "trading":
                break
            _minute(db, s)
    return _change(path or DATABASE, go)


def stop(path=None):
    """Stop everything: cancel the waiting order and close the open trade at the last known price, always."""
    def halt(db, s):
        s["stopped"], s["order"] = True, None
        if s["position"]:
            _settle(db, s, _day(db, s).bars[s["minute"]].close_ticks, "Stopped by you")
            if s["balance"] <= s["floor"]:
                s["status"] = "failed"
    return _change(path or DATABASE, halt)


def resume(path=None):
    return _change(path or DATABASE, lambda db, s: s.update(stopped=False))


def bot(key, on, path=None):
    """Turning a bot off stops new trades. A trade it already holds keeps its stop and target."""
    if key not in setups.SETUPS or key == "odds" or not isinstance(on, bool):
        raise ValueError("Unknown bot")
    return _change(path or DATABASE, lambda db, s: s["bots"].update({key: on}))


def reset(path=None):
    """Open a new practice account. Earlier accounts keep their trades."""
    return _change(path or DATABASE, lambda db, s: _fresh(s["account"] + 1, s["bots"]))
