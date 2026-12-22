"""Simulation books: one shared account split into per-strategy books, simulated only.

Units: money is an integer number of cents, shares are whole numbers, weights and limits are integer basis points
(10000 = 100%). Rounding is explicit: fees round half up, sizes and limits round down. Floats appear only in the correlation
matrix, which is reporting. Nothing here touches the paper ledger, a broker or a market client.

Rules (also written into every saved result):
- Each strategy gets a book funded with allocation_bps of the starting cash. Unallocated cash stays in the account. A book
  only spends its own cash and must keep reserve_bps of its equity as reserved cash.
- One price per symbol per session. Fills and marks both use it. No slippage; costs are fee_bps plus per_order_cents per fill.
- A strategy that gives targets for a session rebalances its book to them (bps of the book's equity). One that gives none holds.
- Sells run before buys. Every order in a symbol is capped by that symbol's liquidity for the session: volume x participation.
- Buys also pass a shared gross exposure limit and a per-symbol limit, both in bps of account equity at the session's marks.
- Conflicts: orders on one symbol are served by strategy priority (lower number first). Strategies with the same priority
  share what is left pro-rata to their wants, whole shares by largest remainder, ties by name. Ties across symbols go by symbol.
- An unfilled remainder is cancelled and recorded with its reason. Nothing carries to the next session.
- A mark older than stale_after sessions is flagged. A symbol with no price this session cannot trade. Stale positions keep
  counting in gross and symbol exposure at their last mark, so they never free headroom.
- Every order is journalled with an id. Applying an id twice is refused. A saved journal rebuilds the exact state.
Results go to logs/books/ (logs/synthetic/books/ for generated inputs).
"""
import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd

from trading_research import config

LOGS = config.ROOT / "logs"
BPS = 10_000
RULES = [
    "Money is integer cents, shares are whole, weights and limits are integer basis points.",
    "Buys protect each book's cash reserve. Mark drift can create a shortfall without forced sales.",
    "Fills and marks use one price per symbol per session. Costs: fee bps (half up) plus a fee per fill.",
    "Sells run first. Every order is capped by volume x participation for its symbol.",
    "Buys also pass the shared gross limit and the per-symbol limit, in bps of account equity at the session's marks.",
    "Conflicts on one symbol: lower priority number first; equal priority shares what is left pro-rata (largest remainder, "
    "then name).",
    "The unfilled remainder of an order is cancelled with its reason. Nothing carries over.",
    "A stale mark is flagged. Stale positions keep counting in exposure and cannot be sold without a price.",
    "Every order is journalled. A repeated id is refused and a saved journal rebuilds the same state.",
]


class DuplicateFill(ValueError):
    """The same fill id was applied twice."""


@dataclass(frozen=True)
class Strategy:
    name: str
    priority: int
    allocation_bps: int
    reserve_bps: int = 0


@dataclass(frozen=True)
class Settings:
    starting_cash_cents: int
    strategies: tuple
    gross_bps: int
    symbol_bps: int
    participation_bps: int
    fee_bps: int = 0
    per_order_cents: int = 0
    stale_after: int = 3

    def __post_init__(self):
        ints = [self.starting_cash_cents, self.gross_bps, self.symbol_bps, self.participation_bps, self.fee_bps,
                self.per_order_cents, self.stale_after]
        for s in self.strategies:
            ints += [s.priority, s.allocation_bps, s.reserve_bps]
        if not all(type(v) is int for v in ints):
            raise ValueError("Settings must be whole numbers: cents, basis points and sessions.")
        names = [s.name for s in self.strategies]
        if not names or len(set(names)) != len(names) or not all(isinstance(n, str) and n for n in names):
            raise ValueError("Give each strategy a unique name.")
        if self.starting_cash_cents <= 0 or min(self.gross_bps, self.symbol_bps, self.participation_bps) <= 0:
            raise ValueError("Cash, limits and participation must be positive.")
        if self.participation_bps > BPS:
            raise ValueError("Participation cannot exceed available volume.")
        if min(self.fee_bps, self.per_order_cents, self.stale_after) < 0:
            raise ValueError("Fees and stale_after cannot be negative.")
        if any(not 0 <= s.allocation_bps <= BPS or not 0 <= s.reserve_bps <= BPS for s in self.strategies) or \
                sum(s.allocation_bps for s in self.strategies) > BPS:
            raise ValueError("Allocations and reserves are 0 to 10000 bps and allocations cannot exceed 10000 in total.")

    def fee(self, notional):
        return 0 if notional <= 0 else (notional * self.fee_bps + BPS // 2) // BPS + self.per_order_cents

    def capital(self, strategy):
        return self.starting_cash_cents * strategy.allocation_bps // BPS


def allocate(wants, capacity):
    """Whole shares for [(name, want)] out of capacity: everyone in full if it fits, else pro-rata by largest remainder.

    Never gives anyone more than their want. Ties in the remainder go to the earlier name."""
    total = sum(w for _, w in wants)
    if total <= capacity:
        return [w for _, w in wants]
    shares = [w * capacity // total for _, w in wants]
    left = capacity - sum(shares)
    order = sorted(range(len(wants)), key=lambda k: (-(wants[k][1] * capacity % total), wants[k][0]))
    for k in order[:left]:
        shares[k] += 1
    return shares


class Sim:
    """Sequential session simulator. The only code that changes money or positions is apply()."""

    def __init__(self, settings, dates, prices, volumes):
        dates = [str(d)[:10] for d in dates]
        if not dates or dates != sorted(set(dates)):
            raise ValueError("Dates must be unique and strictly increasing.")
        if not prices or set(volumes) != set(prices):
            raise ValueError("Give prices and volumes for the same symbols.")
        for sym in prices:
            if len(prices[sym]) != len(dates) or len(volumes[sym]) != len(dates):
                raise ValueError(f"{sym} needs one price and one volume per session.")
            if any(p is not None and (type(p) is not int or p <= 0) for p in prices[sym]):
                raise ValueError(f"{sym} prices must be positive whole cents or None.")
            if any(v is not None and (type(v) is not int or v < 0) for v in volumes[sym]):
                raise ValueError(f"{sym} volumes must be whole numbers or None.")
        self.s, self.dates, self.prices, self.volumes = settings, dates, prices, volumes
        self.symbols = sorted(prices)
        self.strategies = {s.name: s for s in settings.strategies}
        self.capital = {n: settings.capital(s) for n, s in self.strategies.items()}
        self.unallocated = settings.starting_cash_cents - sum(self.capital.values())
        self.cash = dict(self.capital)
        self.pos = {n: {} for n in self.strategies}
        self.fees = {n: 0 for n in self.strategies}
        self.mark = {}  # symbol -> (price, session it came from)
        self.seen, self.fills, self.sessions = set(), [], []
        self.i = None  # the open session while one is open

    # --- valuation -------------------------------------------------------------------------------------------
    def value(self, n):
        return sum(q * self.mark[sym][0] for sym, q in self.pos[n].items())

    def equity(self, n):
        return self.cash[n] + self.value(n)

    def account_equity(self):
        return self.unallocated + sum(self.equity(n) for n in self.strategies)

    def exposure(self):
        out = {}
        for book in self.pos.values():
            for sym, q in book.items():
                out[sym] = out.get(sym, 0) + q * self.mark[sym][0]
        return out

    def reserve(self, n):
        return self.strategies[n].reserve_bps * self.equity(n) // BPS

    def max_buy(self, n, price):
        """Most shares the book can buy with cash above its reserve, fee included."""
        free = self.cash[n] - self.reserve(n)
        if free <= 0:
            return 0
        cost = lambda q: q * price + self.s.fee(q * price)
        q = max(0, (free - self.s.per_order_cents) * BPS // (price * (BPS + self.s.fee_bps)))
        while cost(q + 1) <= free:
            q += 1
        while q and cost(q) > free:
            q -= 1
        return q

    # --- session lifecycle -----------------------------------------------------------------------------------
    def open(self, i):
        if self.i is not None or i != len(self.sessions) or i >= len(self.dates):
            raise ValueError(f"Session {i} cannot open: sessions run in order, one at a time.")
        self.i = i
        for sym in self.symbols:
            if self.prices[sym][i] is not None:
                self.mark[sym] = (self.prices[sym][i], i)
        self.live = {sym: self.prices[sym][i] for sym in self.symbols if self.prices[sym][i] is not None}
        self.remaining = {s: (self.volumes[s][i] or 0) * self.s.participation_bps // BPS for s in self.live}
        self.stale = sorted(sym for sym, (_, at) in self.mark.items() if i - at > self.s.stale_after)
        equity = self.account_equity()
        self.limits = dict(gross=equity * self.s.gross_bps // BPS, symbol=equity * self.s.symbol_bps // BPS)

    def close(self):
        i = self.i
        books, symbols = {}, self.exposure()
        for n in self.strategies:
            cash, eq = self.cash[n], self.equity(n)
            required = self.reserve(n)
            reserved = min(cash, required)
            books[n] = dict(cash_cents=cash, reserved_cents=reserved, free_cents=cash - reserved, positions_cents=eq - cash,
                            reserve_shortfall_cents=required - reserved,
                            equity_cents=eq, pnl_cents=eq - self.capital[n], fees_cents=self.fees[n], gross_cents=eq - cash)
        equity, gross = self.account_equity(), sum(symbols.values())
        top = max(symbols, key=lambda k: (symbols[k], k)) if symbols else None
        self.sessions.append(dict(
            index=i, date=self.dates[i], equity_cents=equity, unallocated_cents=self.unallocated,
            fees_cents=sum(self.fees.values()), books=books,
            exposure=dict(gross_cents=gross, gross_limit_cents=self.limits["gross"], symbol_limit_cents=self.limits["symbol"],
                          symbols=dict(sorted(symbols.items())), top_symbol=top, top_symbol_cents=symbols[top] if top else 0,
                          over_gross=gross > self.limits["gross"],
                          over_symbol=any(v > self.limits["symbol"] for v in symbols.values())),
            stale=self.stale, missing=[s for s in self.symbols if s not in self.live and s in self.mark and s not in self.stale],
            recon_diff_cents=self.unallocated + sum(self.cash.values()) + gross - equity))
        self.i = None

    # --- the one place that changes state --------------------------------------------------------------------
    def apply(self, rec):
        """Validate one order outcome and apply it. A repeated id raises DuplicateFill and changes nothing."""
        if rec["fill_id"] in self.seen:
            raise DuplicateFill(f"Fill {rec['fill_id']} was already applied.")
        i, n, sym, side = rec["session"], rec["strategy"], rec["symbol"], rec["side"]
        req, got, price = rec["requested_qty"], rec["filled_qty"], rec["price_cents"]
        if self.i is None or i != self.i or rec["date"] != self.dates[i]:
            raise ValueError(f"Fill {rec['fill_id']} is not for the open session.")
        if n not in self.strategies or sym not in self.prices or side not in ("buy", "sell"):
            raise ValueError(f"Fill {rec['fill_id']} names an unknown strategy, symbol or side.")
        if not (type(req) is type(got) is int and 0 <= got <= req):
            raise ValueError(f"Fill {rec['fill_id']} has an impossible quantity.")
        if rec["fill_id"] != f"{self.dates[i]}|{n}|{sym}|{side}":
            raise ValueError("Fill ID does not match order.")
        status = "filled" if got == req > 0 else "partial" if got else "rejected"
        if rec["status"] != status or (status != "filled") != bool(rec["reason"]):
            raise ValueError(f"Fill {rec['fill_id']} has an inconsistent status or reason.")
        if got == 0:
            if rec["notional_cents"] or rec["fee_cents"]:
                raise ValueError(f"Fill {rec['fill_id']} is unfilled but carries money.")
        else:
            notional = got * price
            if price != self.live.get(sym) or rec["notional_cents"] != notional or rec["fee_cents"] != self.s.fee(notional):
                raise ValueError(f"Fill {rec['fill_id']} does not match the session price or fee schedule.")
            fee = rec["fee_cents"]
            if side == "sell" and got > self.pos[n].get(sym, 0):
                raise ValueError(f"Fill {rec['fill_id']} sells more than the book holds.")
            if side == "buy" and notional + fee > self.cash[n]:
                raise ValueError(f"Fill {rec['fill_id']} spends more than the book's cash.")
            if got > self.remaining.get(sym, 0):
                raise ValueError("Fill exceeds remaining liquidity.")
            if side == "sell" and fee > self.cash[n] + notional:
                raise ValueError("Sale cannot cover fees.")
            if side == "buy":
                held = self.exposure()
                if (got > self.max_buy(n, price) or notional + sum(held.values()) > self.limits["gross"]
                        or notional + held.get(sym, 0) > self.limits["symbol"]):
                    raise ValueError("Fill breaches reserve or exposure limit.")
            self.remaining[sym] -= got
            sign = 1 if side == "buy" else -1
            self.cash[n] -= sign * notional + fee
            self.pos[n][sym] = self.pos[n].get(sym, 0) + sign * got
            if not self.pos[n][sym]:
                del self.pos[n][sym]
            self.fees[n] += fee
        self.seen.add(rec["fill_id"])
        self.fills.append(dict(rec))

    def record(self, n, sym, side, requested, got, price, reason, competing):
        notional = got * price if got else 0
        return dict(fill_id=f"{self.dates[self.i]}|{n}|{sym}|{side}", session=self.i, date=self.dates[self.i], strategy=n,
                    symbol=sym, side=side, requested_qty=requested, filled_qty=got, price_cents=price if requested else None,
                    notional_cents=notional, fee_cents=self.s.fee(notional),
                    status="filled" if got == requested > 0 else "partial" if got else "rejected",
                    reason="" if got == requested > 0 else reason, competing=competing)

    # --- drivers ---------------------------------------------------------------------------------------------
    def step(self, i, targets):
        """Run session i. targets: {strategy: {symbol: bps of that book's equity}}; a missing strategy holds."""
        self.open(i)
        start = {n: self.equity(n) for n in self.strategies}
        orders = []
        for n, want in sorted(targets.items()):
            if n not in self.strategies:
                raise ValueError(f"Targets name an unknown strategy {n}.")
            if not all(sym in self.prices and type(w) is int and 0 <= w <= BPS for sym, w in want.items()) \
                    or sum(want.values()) > BPS:
                raise ValueError(f"{n} targets must be known symbols, whole bps from 0 and at most 10000 in total.")
            for sym in sorted(set(want) | set(self.pos[n])):
                mark = self.mark.get(sym, (None,))[0]
                if mark is None:  # never priced: the order cannot be sized
                    if want.get(sym, 0):
                        orders.append((n, sym, "buy", 0, None))
                    continue
                delta = want.get(sym, 0) * start[n] // (BPS * mark) - self.pos[n].get(sym, 0)
                if delta:
                    orders.append((n, sym, "buy" if delta > 0 else "sell", abs(delta), mark))
        crowd = {}
        for n, sym, side, *_ in orders:
            crowd[(sym, side)] = crowd.get((sym, side), 0) + 1
        for side in ("sell", "buy"):
            todo = [o for o in orders if o[2] == side]
            for prio, sym in sorted({(self.strategies[o[0]].priority, o[1]) for o in todo}):
                group = sorted((o for o in todo if o[1] == sym and self.strategies[o[0]].priority == prio), key=lambda o: o[0])
                price = self.live.get(sym)
                if price is None:
                    for n, _, _, q, mark in group:
                        why = "stale_mark" if sym in self.stale else "no_price"
                        self.apply(self.record(n, sym, side, q, 0, mark, why, crowd[(sym, side)] > 1))
                    continue
                room = dict(liquidity=self.remaining[sym])
                if side == "buy":
                    exposure = self.exposure()
                    room["symbol_limit"] = max(0, self.limits["symbol"] - exposure.get(sym, 0)) // price
                    room["gross_limit"] = max(0, self.limits["gross"] - sum(exposure.values())) // price
                cap = min(room.values())
                bind = next(k for k, v in room.items() if v == cap)
                wants = [(n, min(q, self.max_buy(n, price)) if side == "buy" else q) for n, _, _, q, _ in group]
                for (n, _, _, q, _), (_, w), got in zip(group, wants, allocate(wants, cap)):
                    why = bind if got < w else "cash_reserve" if w < q else ""
                    if side == "sell" and self.s.fee(got * price) > self.cash[n] + got * price:
                        got, why = 0, "unaffordable_fee"
                    self.apply(self.record(n, sym, side, q, got, price, why, crowd[(sym, side)] > 1))
        self.close()

    def replay(self, i, records):
        """Rebuild session i from journalled records instead of deciding anything."""
        self.open(i)
        for rec in records:
            self.apply(rec)
        self.close()

    @classmethod
    def restore(cls, settings, dates, prices, volumes, journal, sessions):
        """A simulator in exactly the state a journal describes after `sessions` completed sessions."""
        sim = cls(settings, dates, prices, volumes)
        if any(not 0 <= r["session"] < sessions for r in journal):
            raise ValueError("The journal has records outside the sessions being restored.")
        for i in range(sessions):
            sim.replay(i, [r for r in journal if r["session"] == i])
        return sim

    def run(self, targets):
        """Run every remaining session. targets: one {strategy: {symbol: bps}} dict per session."""
        if len(targets) != len(self.dates):
            raise ValueError("Give one targets entry per session, empty for none.")
        for i in range(len(self.sessions), len(self.dates)):
            self.step(i, targets[i])
        return self


def reconcile(sim):
    """Recompute every balance from the journal alone and compare with the live state. Whole cents, no tolerance."""
    cash = dict(sim.capital)
    held = {n: {} for n in sim.strategies}
    fees = {n: 0 for n in sim.strategies}
    for f in sim.fills:
        sign = 1 if f["side"] == "buy" else -1
        cash[f["strategy"]] -= sign * f["notional_cents"] + f["fee_cents"]
        held[f["strategy"]][f["symbol"]] = held[f["strategy"]].get(f["symbol"], 0) + sign * f["filled_qty"]
        fees[f["strategy"]] += f["fee_cents"]
    held = {n: {k: v for k, v in h.items() if v} for n, h in held.items()}
    checks = []

    def check(name, expected, actual):
        checks.append(dict(name=name, expected=expected, actual=actual, ok=expected == actual))

    check("starting cash = unallocated + book capital", sim.s.starting_cash_cents, sim.unallocated + sum(sim.capital.values()))
    value = {n: sum(q * sim.mark[sym][0] for sym, q in held[n].items()) for n in held}
    for n in sim.strategies:
        check(f"{n}: cash from journal", cash[n], sim.cash[n])
        check(f"{n}: positions from journal", json.dumps(held[n], sort_keys=True), json.dumps(sim.pos[n], sort_keys=True))
        check(f"{n}: fees from journal", fees[n], sim.fees[n])
        if sim.sessions:
            last = sim.sessions[-1]["books"][n]
            check(f"{n}: equity = cash + positions x marks", cash[n] + value[n], last["equity_cents"])
            check(f"{n}: pnl = equity - capital", cash[n] + value[n] - sim.capital[n], last["pnl_cents"])
            check(f"{n}: cash = reserved + free", last["cash_cents"], last["reserved_cents"] + last["free_cents"])
    if sim.sessions:
        last = sim.sessions[-1]
        total = sim.unallocated + sum(cash.values()) + sum(value.values())
        check("account equity = unallocated + book equity", total, last["equity_cents"])
        check("attribution sums to account pnl", total - sim.s.starting_cash_cents,
              sum(b["pnl_cents"] for b in last["books"].values()))
        check("book fees sum to account fees", sum(fees.values()), last["fees_cents"])
        check("every session balances", 0, sum(abs(s["recon_diff_cents"]) for s in sim.sessions))
    check("fees on fills match the schedule", sum(sim.s.fee(f["notional_cents"]) for f in sim.fills), sum(fees.values()))
    check("no negative cash or shares", 0, sum(v < 0 for v in cash.values()) + sum(q < 0 for h in held.values() for q in h.values()))
    return dict(status="ok" if all(c["ok"] for c in checks) else "mismatch", checks=checks)


def correlation(sim):
    """Pearson correlation of daily book returns (equity over prior equity). None where a book never moved."""
    names = list(sim.strategies)
    rows = []
    for n in names:
        eq = [sim.capital[n]] + [s["books"][n]["equity_cents"] for s in sim.sessions]
        rows.append([eq[k + 1] / eq[k] - 1 if eq[k] else 0.0 for k in range(len(eq) - 1)])
    r = np.array(rows, dtype=float)
    matrix = []
    for a in range(len(names)):
        line = []
        for b in range(len(names)):
            sa, sb = r[a].std(), r[b].std()
            c = float(np.mean((r[a] - r[a].mean()) * (r[b] - r[b].mean())) / (sa * sb)) if sa > 1e-15 and sb > 1e-15 else None
            line.append(None if c is None else round(max(-1.0, min(1.0, c)), 6))
        matrix.append(line)
    return dict(names=names, matrix=matrix, observations=int(r.shape[1]))


def digest(*parts):
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def build(sim, *, synthetic, label, source_kind, source_id=None, seed=None):
    """The saved result for a finished simulation. See the Phase 6 contract in the vault for every field."""
    if not sim.sessions or sim.i is not None:
        raise ValueError("Run at least one whole session first.")
    s, last = sim.s, sim.sessions[-1]
    rec = reconcile(sim)
    reasons = {}
    for f in sim.fills:
        if f["reason"]:
            reasons[f["reason"]] = reasons.get(f["reason"], 0) + 1
    count = lambda status: sum(f["status"] == status for f in sim.fills)
    now = datetime.now(timezone.utc)
    config_id = digest(json.dumps(sim.fills, sort_keys=True), repr(s), json.dumps(sim.prices, sort_keys=True))
    return dict(
        id=f"{now:%Y%m%dT%H%M%SZ}-{'synthetic' if synthetic else 'run'}-{config_id[:8]}", created_utc=now.isoformat(),
        synthetic=synthetic, label=label, schema=2, unit="cents",
        source=dict(kind=source_kind, id=source_id, start=sim.dates[0], end=sim.dates[-1], sessions=len(sim.dates),
                    symbols=sim.symbols, seed=seed),
        config=dict(starting_cash_cents=s.starting_cash_cents, unallocated_cents=sim.unallocated,
                    strategies=[dict(name=t.name, priority=t.priority, allocation_bps=t.allocation_bps,
                                     reserve_bps=t.reserve_bps, capital_cents=sim.capital[t.name]) for t in s.strategies],
                    limits=dict(gross_bps=s.gross_bps, symbol_bps=s.symbol_bps),
                    liquidity=dict(participation_bps=s.participation_bps),
                    fees=dict(bps=s.fee_bps, per_order_cents=s.per_order_cents), stale_after_sessions=s.stale_after),
        rules=RULES, sessions=sim.sessions,
        attribution=dict(strategies=[dict(name=n, pnl_cents=b["pnl_cents"], gross_pnl_cents=b["pnl_cents"] + b["fees_cents"],
                                          fees_cents=b["fees_cents"], capital_cents=sim.capital[n])
                                     for n, b in last["books"].items()],
                         total_pnl_cents=last["equity_cents"] - s.starting_cash_cents),
        correlation=correlation(sim), fills=sim.fills,
        summary=dict(orders=len(sim.fills), filled=count("filled"), partial=count("partial"), rejected=count("rejected"),
                     conflicts=sum(f["competing"] for f in sim.fills), reasons=dict(sorted(reasons.items()))),
        reconciliation=rec)


def run(settings, dates, prices, volumes, targets, **meta):
    return build(Sim(settings, dates, prices, volumes).run(targets), **meta)


# --- storage: same pattern as the other saved results ----------------------------------------------------------
def folder(synthetic, root=None):
    return Path(root or LOGS) / ("synthetic/books" if synthetic else "books")


def _check_source(result, key, synthetic):
    source = result["source"]
    tag = "synthetic" if synthetic else "run"
    if (type(synthetic) is not bool or result["synthetic"] is not synthetic or result["id"] != key
            or not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-" + tag + r"-[0-9a-f]{8}", key)
            or (source["kind"] != "synthetic" if synthetic else
                source["kind"] != "replay" or not source["id"] or source.get("seed") is not None)):
        raise ValueError("Inconsistent simulation book source, directory or ID.")


def _read(path, synthetic):
    result = json.loads(path.read_text(encoding="utf8"))
    _check_source(result, path.stem, synthetic)
    if synthetic and result["schema"] == 1:
        result["label"] += " (legacy demo, target timing unverified)"
    return result


def save(result, root=None):
    """Write once, atomically. Strict JSON, so a NaN fails here instead of in the browser."""
    _check_source(result, result["id"], result["synthetic"])
    target = folder(result["synthetic"], root)
    path = target / (result["id"] + ".json")
    text = json.dumps(result, indent=2, allow_nan=False)
    target.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile("w", encoding="utf8", dir=target, suffix=".tmp", delete=False) as f:
            tmp = f.name
            f.write(text)
        os.link(tmp, path)  # fails if the name exists, so a concurrent save cannot overwrite
    except FileExistsError:
        raise ValueError(f"Books run {result['id']} is already saved.") from None
    finally:
        if tmp:
            Path(tmp).unlink(missing_ok=True)
    return path


def files(root=None):
    return [p for s in (False, True) for p in sorted(folder(s, root).glob("*.json"))]


def load(key, root=None):
    """A saved result. The id is matched against the listed files, never joined into a path."""
    match = [p for p in files(root) if p.stem == key]
    if len(match) != 1:
        raise ValueError("Unknown or ambiguous books run.")
    return _read(match[0], match[0].parent == folder(True, root))


def runs(root=None):
    """Real runs, then synthetic ones, newest first. A file that cannot be read is skipped and counted."""
    out, corrupt = [], 0
    counts = Counter(p.stem for p in files(root))
    for synthetic in (False, True):
        rows = []
        for p in folder(synthetic, root).glob("*.json"):
            try:
                if counts[p.stem] != 1:
                    raise ValueError("Ambiguous books run.")
                r = _read(p, synthetic)
                rows.append(dict({k: r[k] for k in ("id", "created_utc", "synthetic", "label")}, sessions=len(r["sessions"]),
                                 strategies=len(r["config"]["strategies"]), reconciliation=r["reconciliation"]["status"]))
            except (OSError, ValueError, KeyError, TypeError):
                corrupt += 1
        out += sorted(rows, key=lambda r: str(r["created_utc"]), reverse=True)
    return dict(runs=out, corrupt=corrupt)


# --- generated inputs ------------------------------------------------------------------------------------------
def synthetic_inputs(seed=11, sessions=120):
    """Generated prices and volumes for five made-up symbols, plus rule-based targets for three made-up strategies.

    Not market data. SYNC has no price for sessions 60 to 71, longer than stale_after, so the stale path is exercised."""
    rng = np.random.default_rng([seed, 6])
    dates = [str(d.date()) for d in pd.bdate_range("2020-01-02", periods=sessions)]
    symbols = ["SYNA", "SYNB", "SYNC", "SYND", "SYNE"]
    start = np.array([4000, 6500, 8000, 11000, 15000])
    path = start * np.exp(np.cumsum(rng.normal(0.0004, 0.015, (sessions, 5)), axis=0))
    cents = np.maximum(100, np.rint(path)).astype(int)
    prices = {s: [int(v) for v in cents[:, k]] for k, s in enumerate(symbols)}
    for i in range(60, min(72, sessions)):
        prices["SYNC"][i] = None
    volumes = {s: [int(v) for v in rng.integers(800, 4000, sessions)] for s in symbols}
    targets = _synthetic_targets(prices, sessions)
    settings = Settings(
        starting_cash_cents=10_000_000, gross_bps=6000, symbol_bps=2500, participation_bps=1000, fee_bps=5, per_order_cents=100,
        stale_after=3, strategies=(Strategy("Momentum", 1, 4000, 500), Strategy("Mean reversion", 2, 3000, 500),
                                   Strategy("Defensive", 3, 2000, 1000)))
    return settings, dates, prices, volumes, targets


def _synthetic_targets(prices, sessions):
    """Select targets before execution. Last marks may inform ranking but cannot fill a missing price."""
    symbols = sorted(prices)
    known = {s: pd.Series(prices[s], dtype="float").ffill().to_numpy() for s in symbols}

    def rank(i, back, best):
        move = {s: known[s][i] / known[s][i - back] - 1 for s in symbols if not math.isnan(known[s][i - back])}
        return sorted(move, key=lambda s: (-move[s] if best else move[s], s))[:2]

    targets = []
    for i in range(sessions):
        t = {}
        if i >= 11 and i % 5 == 0:
            t["Momentum"] = {s: 4500 for s in rank(i - 1, 10, True)}
            t["Mean reversion"] = {s: 4000 for s in rank(i - 1, 5, False)}
        if i % 20 == 0:
            t["Defensive"] = {"SYNA": 3000, "SYNC": 3000, "SYNE": 3000}
        targets.append(t)
    return targets


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--synthetic", action="store_true", help="save a demo on generated prices and targets")
    parser.add_argument("--seed", type=int, default=11)
    a = parser.parse_args()
    if not a.synthetic:
        parser.error("pass --synthetic: real books need targets from a saved replay, which this command does not run")
    settings, dates, prices, volumes, targets = synthetic_inputs(a.seed)
    result = run(settings, dates, prices, volumes, targets, synthetic=True, label=f"Synthetic books, seed {a.seed}",
                 source_kind="synthetic", seed=a.seed)
    print(save(result))
    print(f"reconciliation {result['reconciliation']['status']}, {result['summary']}")
