"""Paper desk: several bots share one practice account on made-up prices. It has no broker, feed or live order code.

Bots only ask to trade. One risk manager decides, so two bots can never fight over the account.
Each step reads closed minutes only and enters at the next open, the same way the tests do.
"""
from __future__ import annotations

from collections import namedtuple
from contextlib import closing
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import json
from math import ceil
from pathlib import Path
import random
import sqlite3
from statistics import median
from threading import Lock

from . import lab, prop, setups
from .contracts import contract
from .replay import Bar

DATABASE = Path(__file__).resolve().parents[2] / "logs/futures/desk.sqlite3"
SYMBOL = "MNQH27"
MINUTES = 390
WARMUP = 20
DAILY_LOSS = 2 * lab.RISK  # stop for the day after about two full losses
REWARD = 1.0
SCHEMA = """
CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY CHECK (id=1), value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS trades (id INTEGER PRIMARY KEY, account INTEGER NOT NULL, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS blocked (id INTEGER PRIMARY KEY, account INTEGER NOT NULL, value TEXT NOT NULL);
"""
_lock = Lock()
Practice = namedtuple("Practice", "bars night_high night_low")


@lru_cache(maxsize=4)
def session(number, opened, reached):
    """Made-up minute bars. The same number and opening price always give the same day.

    reached is the overnight range as ticks above and below the open.
    """
    rng = random.Random(f"practice {number}")
    wild, drift, price, bars = rng.uniform(.7, 1.5), 0, opened, []
    at = datetime(2030, 1, 1, 14, 30, tzinfo=timezone.utc) + timedelta(days=number)
    for i in range(MINUTES):
        if rng.random() < .04:
            drift = rng.choice((-9, -4, 0, 0, 0, 4, 9))
        busy = wild * (1.7 if i < 45 or i > 345 else 1)
        first = price + rng.randint(-2, 2)
        price = max(4000, first + round(rng.gauss(drift, 20) * busy))
        reach = lambda: round(abs(rng.gauss(0, 9)) * busy)
        bars.append(Bar(at + timedelta(minutes=i), SYMBOL, first, max(first, price) + reach(), min(first, price) - reach(), price))
    return Practice(tuple(bars), opened + reached[0], opened - reached[1])


def _open_next(state):
    """Set up the next session from yesterday's close."""
    number = state["session"] + 1
    rng = random.Random(f"night {number}")
    last = state["past"][-1][3] if state["past"] else 88_000
    state.update(session=number, opened=max(8000, last + round(rng.gauss(0, 180))), minute=-1,
                 night=[rng.randint(20, 260), rng.randint(20, 260)], day_start=state["balance"], traded=[], day_stopped=False)


def _day(state):
    return session(state["session"], state["opened"], tuple(state["night"]))


def _context(state):
    past, day = state["past"], _day(state)
    high, low, _, close = past[-1]
    return setups.Context(median(h - l for h, l, _, _ in past), MINUTES, state["opened"] - close, sum(c - o for _, _, o, c in past),
                          high, low, close, day.night_high, day.night_low)


def _close_day(state):
    bars = _day(state).bars
    state["past"] = (state["past"] + [[max(b.high_ticks for b in bars), min(b.low_ticks for b in bars),
                                       bars[0].open_ticks, bars[-1].close_ticks]])[-WARMUP:]


def _fresh(account=1, bots=None):
    state = dict(account=account, session=(account - 1) * 10_000, past=[], balance=0, floor=-RULES().max_loss, status="trading",
                 stopped=False, position=None, order=None, best=0, days=0, equity=[0],
                 bots=bots or {k: k in ("sweep_gap", "pullback", "opening") for k in setups.SETUPS if k != "odds"})
    for _ in range(WARMUP):
        _open_next(state)
        _close_day(state)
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
    state["equity"] = (state["equity"] + [state["balance"]])[-400:]


def _minute(db, state):
    """Advance the practice clock by one minute."""
    rules = RULES()
    state["minute"] += 1
    i, bars = state["minute"], _day(state).bars
    bar, last = bars[i], i == MINUTES - 1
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
            _close_day(state)
            _open_next(state)
        return
    if state["stopped"]:
        return
    seen, context = bars[:i + 1], _context(state)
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
    return json.loads(row[0]) if row else _fresh()


def _save(db, state):
    db.execute("INSERT INTO state VALUES (1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value", (json.dumps(state),))


def _rows(bars):
    return [[b.open_ticks, b.high_ticks, b.low_ticks, b.close_ticks] for b in bars]


def _levels(state):
    c = _context(state)
    return [["Yesterday's high", c.prior_high], ["Yesterday's low", c.prior_low], ["Overnight high", c.night_high], ["Overnight low", c.night_low]]


def _view(db, state):
    rules, bars = RULES(), _day(state).bars[:state["minute"] + 1]
    before = (state["account"] - 1) * 10_000 + WARMUP  # sessions before this account's first day
    numbered = lambda v: (item := json.loads(v)) | dict(day=item["session"] - before)
    rows = [numbered(v) for v, in db.execute("SELECT value FROM trades WHERE account=? ORDER BY id DESC", (state["account"],))]
    blocked = [numbered(v) for v, in db.execute("SELECT value FROM blocked WHERE account=? ORDER BY id DESC LIMIT 60", (state["account"],))]
    count = db.execute("SELECT COUNT(*) FROM blocked WHERE account=?", (state["account"],)).fetchone()[0]
    bots = []
    for key, on in state["bots"].items():
        mine = [t["net"] for t in rows if t["bot"] == key]
        family, name, rule = setups.SETUPS[key][:3]
        total = [0]
        for net in reversed(mine):
            total.append(total[-1] + net)
        bots.append(dict(key=key, name=name, family=family, rule=rule, on=on, trades=len(mine), wins=sum(n > 0 for n in mine), net=sum(mine),
                         curve=total[-60:], busy=bool(state["position"] and state["position"]["bot"] == key)))
    p = state["position"]
    # The last bar of a finished account has no later price, so there is nothing left to mark.
    if p:
        p = p | dict(open_net=_worth(p, bars[-1].close_ticks))
    return dict(practice=True, routing=False, account=state["account"], day=state["session"] - before,
                minute=state["minute"], minutes=MINUTES, bars=_rows(bars), levels=_levels(state),
                status=state["status"], stopped=state["stopped"], day_stopped=state["day_stopped"], balance=state["balance"],
                today=state["balance"] - state["day_start"], floor=state["floor"], target=rules.target, firm=rules.name, risk=lab.RISK,
                daily_loss=DAILY_LOSS, position=p, order=state["order"], bots=bots, trades=rows[:200], trade_count=len(rows),
                wins=sum(t["net"] > 0 for t in rows), blocked=blocked, blocked_count=count, equity=state["equity"])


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
        first = (now["account"] - 1) * 10_000 + WARMUP
        if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= now["session"] - first:
            raise ValueError("That day has not been played")
        session_id = first + number
        trades = [t for v, in db.execute("SELECT value FROM trades WHERE account=?", (now["account"],)) if (t := json.loads(v))["session"] == session_id]
    then = _fresh(now["account"])  # made-up days always repeat, so an old one is rebuilt instead of stored
    while then["session"] < session_id:
        _close_day(then)
        _open_next(then)
    bars, context = _day(then).bars, _context(then)
    seen = []
    for t in trades:
        hit = setups.find(t["bot"], bars[:t["opened"]], context, start=t["opened"] - 1)
        if hit:
            opened = _enter(dict(side=hit.side, stop=hit.stop_ticks), bars[t["opened"]])
            seen.append(dict(opened=t["opened"], marks=hit.marks, stop_at=opened["stop_at"], target_at=opened["target_at"]))
    return dict(practice=True, routing=False, day=number, bars=_rows(bars[:now["minute"] + 1] if session_id == now["session"] else bars),
                levels=_levels(then), setups=seen)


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
            _settle(db, s, _day(s).bars[s["minute"]].close_ticks, "Stopped by you")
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
