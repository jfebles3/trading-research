"""Simulates evaluations, funded accounts, fees and payouts. No data purchase, account or order access."""
from __future__ import annotations

import argparse
from collections import namedtuple
from dataclasses import dataclass, replace
import json
import math
import random
from statistics import median, median_low

from . import history, ideas as rule_ideas, study

Day = namedtuple("Day", "net low high contracts")
NOTE = "Development history already used for research. This is not new evidence."
MNQ_POINT_CENTS = 200  # $2 per index point per micro
MNQ_TICK_CENTS = 50


@dataclass(frozen=True)
class Rules:
    name: str
    checked: str
    target: int = 300_000
    max_loss: int = 200_000
    trail: str = "eod"
    daily_loss: int | None = 100_000
    eval_consistency: float | None = 0.55
    min_days: int = 2
    eval_contracts: int = 50
    monthly: int = 4_900
    reset: int = 4_900
    activation: int = 14_900
    month_days: int = 21
    # The firm publishes this table only as an image, so these numbers come from a third party.
    scaling: tuple = ((0, 20), (150_000, 30), (200_000, 50))
    win_days: int = 5
    win_day: int = 15_000
    payout_consistency: float | None = None
    payout_days: int = 3
    payout_share: float = 0.5
    payout_cap: int = 200_000
    payout_min: int = 12_500
    split: float = 0.9
    payout_fee: int = 3_000
    lock: int = 0  # the loss limit stops trailing here, measured from the starting balance
    funded_trail: str | None = None  # when the funded account trails differently from the evaluation
    buffer: int = 0  # profit that has to stay in the account; only what is above it can be paid out
    max_payouts: int | None = None  # then the firm moves the trader to a live account, which is not simulated
    fee_cents: int | None = None  # commission for one side of one MNQ. None uses the older studies' assumption

    def __post_init__(self):
        if self.trail not in ("eod", "intraday", "static") or self.funded_trail not in (None, "eod", "intraday", "static"):
            raise ValueError("trail must be eod, intraday or static")
        if self.max_payouts is not None and self.max_payouts < 1:
            raise ValueError("max_payouts must be positive or None")
        for field in ("target", "max_loss", "month_days", "eval_contracts"):
            if getattr(self, field) <= 0:
                raise ValueError(f"{field} must be positive")
        if self.daily_loss is not None and self.daily_loss <= 0:
            raise ValueError("daily_loss must be positive or None")
        for field in ("payout_share", "split", "eval_consistency", "payout_consistency"):
            value = getattr(self, field)
            if value is not None and not 0 < value <= 1:
                raise ValueError(f"{field} must be above 0 and at most 1")
        for field in ("monthly", "reset", "activation", "payout_fee", "payout_cap", "payout_min",
                      "win_day", "win_days", "payout_days", "min_days", "lock", "buffer"):
            if getattr(self, field) < 0:
                raise ValueError(f"{field} cannot be negative")
        if self.fee_cents is not None and self.fee_cents < 0:
            raise ValueError("fee_cents cannot be negative")
        rows = self.scaling
        if not rows or rows[0][0] != 0 or any(a[0] >= b[0] for a, b in zip(rows, rows[1:])):
            raise ValueError("scaling must start at 0 and have strictly rising balances")
        if any(limit <= 0 for _, limit in rows):
            raise ValueError("scaling limits must be positive")


_STANDARD = Rules("Topstep 50K, standard payouts", "2026-12-25")
PRESETS = {"standard": _STANDARD,
           "consistency": replace(_STANDARD, name="Topstep 50K, consistency payouts", win_days=0,
                                  payout_consistency=0.40, payout_cap=300_000),
           # Both are sold for one fee, so month_days never comes round. Lucid's prices are
           # from its own site with the site coupon and no daily loss limit. The rapid price is a third-party listing.
           "lucid": Rules("Lucid Trading, LucidFlex 50K", "2026-12-27", daily_loss=None, eval_consistency=0.40, min_days=3,
                          eval_contracts=40, monthly=12_490, reset=12_400, activation=0, month_days=10 ** 6,
                          scaling=((0, 20), (100_000, 30), (200_000, 40)), payout_min=50_000, payout_fee=0, lock=10_000,
                          max_payouts=5, fee_cents=50),
           "rapid": Rules("MyFundedFutures, Rapid 50K", "2026-12-25", daily_loss=None, eval_consistency=0.50, eval_contracts=40,
                          monthly=20_900, reset=20_900, activation=0, month_days=10 ** 6, scaling=((0, 40),), win_days=0,
                          payout_share=1.0, payout_cap=10 ** 9, payout_min=50_000, payout_fee=0, lock=10_000,
                          funded_trail="intraday", buffer=210_000)}
FIRM = "lucid"  # the owner's first choice: the lab's payout test and the paper desk use it
FIRMS = (
    dict(key="lucid", name="Lucid Trading", plan="LucidFlex 50K", paths=("lucid",),
         facts=(("Bots", "Allowed, evaluation and funded"), ("Price", "$124.90 once with the site coupon, reset $124"), ("Payout", "5 days of $150 or more"),
                ("Loss limit", "$2,000, moves at day end")),
         unsure=("The coupon price can change, so check it at checkout", "Not stated: whether open losses count against the loss limit during the day",
                 "No page mentions direct API access, only platforms such as NinjaTrader and Tradovate"),
         link="https://support.lucidtrading.com/en/articles/11404728-other-trading-activities"),
    dict(key="topstep", name="Topstep", plan="50K Combine", paths=("standard", "consistency"),
         facts=(("Bots", "Allowed through its own API"), ("Price", "$49 a month, then $149"), ("Payout", "5 days of $150 or more"),
                ("Loss limit", "$2,000, moves at day end")),
         unsure=("The API costs $29 a month more, not included here", "No remote servers: it must run on your own PC", "No bots on its live accounts"),
         link="https://help.topstep.com/en/articles/11187768-topstepx-api-access"),
    dict(key="mffu", name="MyFundedFutures", plan="Rapid 50K", paths=("rapid",),
         facts=(("Bots", "Allowed with your own settings"), ("Price", "About $209 once"), ("Payout", "Daily, after a $2,100 cushion"),
                ("Loss limit", "$2,000, moves during the day once funded")),
         unsure=("Price comes from review sites", "Its payout cap and API rules were not found", "No trading around major news once funded"),
         link="https://help.myfundedfutures.com/en/articles/13134709-rapid-plan-50k-a-comprehensive-look"),
)


def received(amount, rules):
    return round(amount * rules.split) - rules.payout_fee


def _size(size):
    if isinstance(size, bool) or not isinstance(size, int) or size < 1:
        raise ValueError("size must be a positive whole number")
    return size


class _Account:
    """One account's balance and floor. step() returns True when the session breaches it."""

    def __init__(self, rules, size, scaled):
        self.rules, self.size, self.scaled = rules, size, scaled
        self.trail = scaled and rules.funded_trail or rules.trail
        self.balance, self.floor = 0, -rules.max_loss
        self.restart()

    def restart(self):
        self.traded = self.wins = self.profit = self.best = 0

    def limit(self):
        if not self.scaled:
            return self.rules.eval_contracts
        out = self.rules.scaling[0][1]
        for balance, limit in self.rules.scaling:
            if self.balance >= balance:
                out = limit
        return out

    def step(self, day):
        r = self.rules
        if not day.contracts:
            return False
        held = min(self.size * day.contracts, self.limit())  # too big for the firm's limit means trade the limit
        net, low, high = (round(v * held / day.contracts) for v in (day.net, day.low, day.high))
        balance, floor = self.balance, self.floor
        if self.trail == "intraday":
            # Bars do not say which came first, so assume the best did. This can only overstate failures.
            floor = max(floor, min(r.lock, balance + high - r.max_loss))
        stop = r.daily_loss
        if stop is not None and floor < balance - stop and low <= -stop:
            net = min(net, -stop)
            dead = balance + net <= floor
        else:
            dead = balance + low <= floor
        if dead:
            self.balance, self.floor = floor, floor
            return True
        balance += net
        if self.trail != "static":
            floor = max(floor, min(r.lock, balance - r.max_loss))
        self.balance, self.floor = balance, floor
        self.traded += 1
        self.best = max(self.best, net)
        self.profit += net
        self.wins += net >= r.win_day
        return False


def _evaluate(days, start, rules, size, trace=None):
    acct = _Account(rules, size, False)
    for i in range(start, len(days)):
        dead = acct.step(days[i])
        if trace is not None:
            trace.append(acct.balance)
        if dead:
            return "failed", i - start + 1, acct.balance
        if acct.traded >= rules.min_days:
            needed = rules.target
            if rules.eval_consistency and acct.best > 0:
                needed = max(needed, round(acct.best / rules.eval_consistency))
            if acct.balance >= needed:
                return "passed", i - start + 1, acct.balance
    return "open", len(days) - start, acct.balance


def evaluate(days, rules, size=1):
    outcome, used, balance = _evaluate(days, 0, rules, _size(size))
    return {"outcome": outcome, "days": used, "balance": balance}


def _eligible(acct, rules):
    if acct.profit <= 0:
        return False
    if rules.win_days > 0 and acct.wins < rules.win_days:
        return False
    if rules.payout_consistency is not None:
        if acct.traded < rules.payout_days or acct.best > rules.payout_consistency * acct.profit:
            return False
    return True


def _fund(days, start, rules, size):
    acct = _Account(rules, size, True)
    payouts = []
    for i in range(start, len(days)):
        if acct.step(days[i]):
            return "closed", i - start + 1, payouts
        if _eligible(acct, rules):
            amount = min(int((acct.balance - rules.buffer) * rules.payout_share), rules.payout_cap)
            if amount >= rules.payout_min:
                payouts.append((i, amount))
                acct.balance -= amount
                acct.floor = rules.lock
                acct.restart()
                if len(payouts) == rules.max_payouts:
                    return "live", i - start + 1, payouts
    return "open", len(days) - start, payouts


def fund(days, rules, size=1):
    outcome, used, payouts = _fund(days, 0, rules, _size(size))
    return {"outcome": outcome, "days": used, "payouts": payouts}


def career(days, rules, size=1):
    size, n = _size(size), len(days)
    out = dict(attempts=0, passes=0, failed=0, closed=0, payouts=0, received_cents=0, fees_cents=0, first_payout=None)
    i, charge = 0, rules.monthly
    while i < n:
        out["attempts"] += 1
        outcome, used, _ = _evaluate(days, i, rules, size)
        # Another month is billed at each month_days boundary that still falls on a session of this evaluation.
        out["fees_cents"] += charge + (used - 1) // rules.month_days * rules.monthly
        i += used
        if outcome == "failed":
            out["failed"] += 1
            charge = rules.reset
        elif outcome == "passed":
            out["passes"] += 1
            if i >= n:
                break
            out["fees_cents"] += rules.activation
            outcome, used, payouts = _fund(days, i, rules, size)
            for at, amount in payouts:
                out["payouts"] += 1
                out["received_cents"] += received(amount, rules)
                if out["first_payout"] is None:
                    out["first_payout"] = at + 1
            i += used
            charge = rules.monthly
            out["closed"] += outcome == "closed"
    out["net_cents"] = out["received_cents"] - out["fees_cents"]
    return out


def _nearest(ordered, share):
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def simulate(days, rules, size=1, horizon=252, paths=500, seed=41):
    size = _size(size)
    for label, value in (("horizon", horizon), ("paths", paths)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{label} must be a positive whole number")
    days = list(days)
    n = len(days)
    if n < 60:
        raise ValueError("Need at least 60 sessions to simulate")
    rng = random.Random(seed)
    block = max(1, math.ceil(math.sqrt(n)))
    doubled = days + days
    runs = []
    for _ in range(paths):
        sample = []
        while len(sample) < horizon:
            start = rng.randrange(n)
            sample.extend(doubled[start:start + block])
        runs.append(career(sample[:horizon], rules, size))
    nets = sorted(r["net_cents"] for r in runs)
    attempts = sum(r["attempts"] for r in runs)
    firsts = [r["first_payout"] for r in runs if r["first_payout"] is not None]
    return dict(
        paths=paths, horizon=horizon, sessions=n, attempts=attempts,
        pass_rate=sum(r["passes"] for r in runs) / attempts,
        payout_chance=sum(r["payouts"] > 0 for r in runs) / paths,
        profit_chance=sum(r["net_cents"] > 0 for r in runs) / paths,
        mean_net_cents=round(sum(nets) / paths), median_net_cents=round(median(nets)),
        p5_net_cents=_nearest(nets, 0.05), p95_net_cents=_nearest(nets, 0.95),
        mean_fees_cents=round(sum(r["fees_cents"] for r in runs) / paths),
        mean_received_cents=round(sum(r["received_cents"] for r in runs) / paths),
        failed_per_path=sum(r["failed"] for r in runs) / paths,
        closed_per_path=sum(r["closed"] for r in runs) / paths,
        median_first_payout=median_low(firsts) if firsts else None)


def fan(days, rules, size=1, paths=160, horizon=60, seed=43):
    """End-of-day balances of single evaluations in dollars, for drawing."""
    rng, block, doubled, out = random.Random(seed), max(1, math.ceil(math.sqrt(len(days)))), days + days, []
    for _ in range(paths):
        sample, trace = [], [0]
        while len(sample) < horizon:
            start = rng.randrange(len(days))
            sample.extend(doubled[start:start + block])
        outcome = _evaluate(sample[:horizon], 0, rules, size, trace)[0]
        out.append(dict(end=outcome, path=[round(v / 100) for v in trace]))
    return out


def no_edge(days):
    """Same sessions with the average profit of traded sessions taken out of each one."""
    traded = [d.net for d in days if d.contracts]
    if not traded:
        return list(days)
    avg = round(sum(traded) / len(traded))
    out = []
    for d in days:
        if not d.contracts:
            out.append(d)
            continue
        net = d.net - avg
        out.append(Day(net, min(d.low - avg, 0, net), max(d.high - avg, 0, net), d.contracts))
    return out


def compare(days, rules, size=1, **kw):
    result = simulate(days, rules, size, **kw)
    control = simulate(no_edge(days), rules, size, **kw)
    mean, base = result["mean_net_cents"], control["mean_net_cents"]
    if mean <= 0:
        verdict = "Loses money after fees."
    elif base > 0 and mean <= 2 * base:
        verdict = "Makes money here, but so does the same record with its average profit removed. That is payout luck, not an edge."
    elif result["profit_chance"] < 0.5:
        verdict = "Profitable on average, but most simulated years still lose money."
    else:
        verdict = "Profitable after fees in most simulated years. The inputs still have to be proven."
    return dict(rules={"name": rules.name, "checked": rules.checked}, result=result, control=control, verdict=verdict)


def _number(value, label, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError(f"{label} must be a number from {low} to {high}")
    return value


def assumed(win, reward, stop, micros, sessions=1000, seed=41, fee_cents=None):
    """A made-up MNQ record with one trade a session. Not market evidence."""
    _number(win, "win", 1, 99)
    _number(reward, "reward", 0.1, 20)
    _number(stop, "stop", 1, 500)
    if isinstance(micros, bool) or not isinstance(micros, int) or not 1 <= micros <= 50:
        raise ValueError("micros must be a whole number from 1 to 50")
    if isinstance(sessions, bool) or not isinstance(sessions, int) or sessions < 1:
        raise ValueError("sessions must be a positive whole number")
    c = study.COSTS["MNQ"]
    fee = c["fee_cents"] if fee_cents is None else fee_cents
    cost = micros * 2 * (fee + (c["slippage_ticks"] + (c["spread_ticks"] + 1) // 2) * MNQ_TICK_CENTS)
    risk = round(stop * MNQ_POINT_CENTS * micros)
    rng = random.Random(seed)
    # An exact number of wins, so chance cannot move the win rate that was asked for.
    results = [i < round(sessions * win / 100) for i in range(sessions)]
    rng.shuffle(results)
    out = []
    for won in results:
        u = rng.random()
        if won:
            net = round(reward * risk - cost)
            low = round(-risk * reward * (1 - u) / (reward + u) - cost)
            out.append(Day(net, min(low, 0, net), max(net, 0), micros))
        else:
            net = -risk - cost
            high = round(risk * reward * (1 - u) / (1 + u * reward) - cost)
            out.append(Day(net, net, max(high, 0), micros))
    return out


def from_result(result, bars):
    """One study.trade() result and that day's bars as a Day, marking the open trade bar by bar."""
    fills = result["fills"]
    if not fills:
        return Day(0, 0, 0, 0)
    if len(fills) != 2:
        raise ValueError("Expected an entry and an exit fill")
    entry, leave = fills
    at = {b.at.isoformat(): i for i, b in enumerate(bars)}
    first, last = at[entry["at"]], at[leave["at"]]
    qty = abs(entry["quantity"])
    side = 1 if entry["quantity"] > 0 else -1
    scale = study.contract(entry["symbol"]).tick_cents * qty
    net = result["net_cents"]
    worst, best = net, net
    for i in range(first, last + 1):
        bar = bars[i]
        against = (bar.low_ticks if side > 0 else bar.high_ticks) - entry["price_ticks"]
        toward = (bar.high_ticks if side > 0 else bar.low_ticks) - entry["price_ticks"]
        if i == last:
            if result["reason"] == "stop":
                against = None
            elif result["reason"] == "target":
                toward = None
            else:
                continue
        if against is not None:
            worst = min(worst, side * against * scale - entry["fee_cents"])
        if toward is not None:
            best = max(best, side * toward * scale - entry["fee_cents"])
    return Day(net, min(worst, 0, net), max(best, 0, net), qty)


def from_rule(key, directory=history.DIRECTORY, root="MNQ"):
    """Development history only. Writes nothing."""
    from . import sweep
    if not isinstance(key, str) or len(key) < 8:
        raise ValueError("Give at least 8 characters of the rule key")
    known = {rule_ideas.key(i): i for i in sweep.catalogue()} | study.trials(root, directory)
    found = [k for k in known if k.startswith(key)]
    if len(found) != 1:
        raise ValueError("No saved rule matches that key" if not found else "More than one rule matches that key")
    idea = known[found[0]]
    days, _ = history.load(root, directory)
    contexts = study.contexts(days)
    days = days[study.WARMUP:]
    return [from_result(study.trade(d, idea, c), d.bars) for d, c in zip(days, contexts)]


def run(payload):
    """The app's what-if on a made-up record. Never routes anything."""
    keys = {"win", "reward", "stop", "micros", "path", "daily"}
    if not isinstance(payload, dict) or set(payload) != keys:
        raise ValueError("Send win, reward, stop, micros, path and daily")
    if not isinstance(payload["path"], str) or payload["path"] not in PRESETS:
        raise ValueError("Unknown firm plan")
    if not isinstance(payload["daily"], bool):
        raise ValueError("daily must be true or false")
    rules = PRESETS[payload["path"]]
    if not payload["daily"]:
        rules = replace(rules, daily_loss=None)
    days = assumed(payload["win"], payload["reward"], payload["stop"], payload["micros"], fee_cents=rules.fee_cents)
    return compare(days, rules) | {"routing": False, "assumed": True, "fan": fan(days, rules),
                                   "limits": [rules.target / 100, -rules.max_loss / 100]}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m trading_research.futures.prop")
    parser.add_argument("key")
    parser.add_argument("--path", choices=sorted(PRESETS), default=FIRM)
    parser.add_argument("--size", type=int, default=1)
    parser.add_argument("--no-daily-stop", action="store_true")
    args = parser.parse_args(argv)
    rules = PRESETS[args.path]
    if args.no_daily_stop:
        rules = replace(rules, daily_loss=None)
    try:
        print(json.dumps(compare(from_rule(args.key), rules, args.size) | {"note": NOTE}, indent=2))
    except ValueError as exc:
        raise SystemExit(str(exc))


if __name__ == "__main__":
    main()
