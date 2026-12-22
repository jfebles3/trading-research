"""Simulation-only allocation comparison. Integer cents, whole lots, no execution adapter.

Targets are frozen using the previous close. At the next open, sell first, then buy in
the declared asset order subject to cash and opening liquidity. Unfilled lots expire.
The cap is on target weights. Price changes and limited fills can cause realized drift.
"""
import argparse
from dataclasses import asdict, dataclass
from datetime import date
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd

from trading_research.config import ROOT


@dataclass(frozen=True)
class Policy:
    cash: int = 10_000_000
    lookback: int = 20
    interval: int = 5
    cap_bps: int = 4000
    fee_bps: int = 5
    lot: int = 5

    def validate(self, count):
        if (any(type(x) is not int for x in asdict(self).values()) or self.cash <= 0
                or self.lookback < 2 or min(self.interval, self.lot) <= 0 or not 0 <= self.fee_bps < 10000
                or not 0 < self.cap_bps <= 10000 or self.cap_bps * count < 10000):
            raise ValueError("Invalid policy or infeasible fully invested target cap")


def weights(closes, cap):
    """Capped inverse sample volatility, with a 1 bp daily volatility floor."""
    prices = np.asarray(closes, dtype=float)
    returns = prices[1:] / prices[:-1] - 1
    scores = 1 / np.maximum(returns.std(axis=0, ddof=1), .0001)
    result = np.zeros_like(scores)
    active = np.ones(len(scores), dtype=bool)
    while active.any():
        proposal = scores[active] * (1 - result.sum()) / scores[active].sum()
        fixed = proposal > cap
        if not fixed.any():
            result[active] = proposal
            break
        indices = np.flatnonzero(active)[fixed]
        result[indices] = cap
        active[indices] = False
    return result.tolist()


def _value(qty, prices):
    return sum(q * p for q, p in zip(qty, prices))


def _fill(policy, cash, qty, target, bar):
    gross = fees = 0
    lot = policy.lot
    for side in (-1, 1):
        for i, price in enumerate(bar["open"]):
            desired = side * (target[i] - qty[i])
            if desired <= 0:
                continue
            shares = min(desired, bar["available"][i])
            if side == 1:
                shares = min(shares, cash * 10000 // (price * (10000 + policy.fee_bps)))
            shares -= shares % lot
            amount = shares * price
            fee = (amount * policy.fee_bps + 9999) // 10000
            if side == -1 and amount <= fee:
                continue
            cash -= side * amount + fee
            qty[i] += side * shares
            gross += amount
            fees += fee
    return cash, gross, fees


def simulate(assets, bars, policy=Policy()):
    n = len(assets)
    policy.validate(n)
    if len(set(assets)) != n or len(bars) <= policy.lookback + 1:
        raise ValueError("Need distinct assets and a full prior window plus a fill session")
    last = ""
    for b in bars:
        day = b["date"]
        if date.fromisoformat(day).isoformat() != day or day <= last:
            raise ValueError("Expected increasing ISO sessions")
        last = day
        for k in ("open", "close", "available"):
            if len(b[k]) != n or any(type(x) is not int or x < (0 if k == "available" else 1) for x in b[k]):
                raise ValueError("Expected complete positive cents and nonnegative available shares")
    first = policy.lookback + 1
    comparison = {}
    for method in ("risk", "equal"):
        cash, qty, rows = policy.cash, [0] * n, []
        for i in range(first, len(bars)):
            b = bars[i]
            before = cash + _value(qty, b["open"])
            gross = fees = 0
            decision = None
            if (i - first) % policy.interval == 0:
                history = [r["close"] for r in bars[i-first:i]]
                w = weights(history, policy.cap_bps / 10000) if method == "risk" else [1 / n] * n
                nav = cash + _value(qty, history[-1])
                target = [int(round(nav * x, 7) // (p * policy.lot)) * policy.lot for x, p in zip(w, history[-1])]
                decision = dict(as_of=bars[i-1]["date"], weights=w, shares=target)
                cash, gross, fees = _fill(policy, cash, qty, target, b)
            if cash < 0 or cash + _value(qty, b["open"]) + fees != before:
                raise ArithmeticError("Opening cash failed reconciliation")
            values = [p * q for p, q in zip(b["close"], qty)]
            end = cash + sum(values)
            realized = [v / end for v in values]
            rows.append(dict(date=b["date"], equity=end, cash=cash, shares=qty.copy(), fees=fees,
                             gross=gross, turnover=gross / before, weights=realized,
                             concentration=sum(v*v for v in realized), decision=decision))
        comparison[method] = rows
    return dict(assets=assets, policy=asdict(policy), source_hash=_digest(bars), **comparison)


def _digest(data):
    return hashlib.sha256(json.dumps(data, allow_nan=False, sort_keys=True).encode()).hexdigest()


def synthetic():
    seed = 901
    rng = np.random.default_rng(seed)
    assets = ["SYN A", "SYN B", "SYN C", "SYN D"]
    previous = np.array([4400, 7600, 10300, 5100])
    bars = []
    for i, day in enumerate(pd.bdate_range("2020-01-02", periods=141)):
        opening = np.rint(previous * (1 + rng.normal(0, .003, 4))).astype(int)
        shock = -.09 if i == 83 else rng.normal(0, .004)
        previous = np.rint(opening * (1 + shock + rng.normal(0, [.003, .009, .015, .022]))).astype(int)
        bars.append(dict(date=str(day.date()), open=opening.tolist(), close=previous.tolist(),
                         available=rng.integers(60, 501, 4).tolist()))
    return dict(synthetic=True, version=1, seed=seed, shock=bars[83]["date"], **simulate(assets, bars))


def _path(root):
    return Path(root or ROOT / "logs") / "synthetic" / "allocation" / "demo.json"


def save_synthetic(root=None):
    path = _path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = synthetic()
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8") as f:
        json.dump(dict(result=data, digest=_digest(data)), f, allow_nan=False)
    Path(f.name).replace(path)
    return path


def load_synthetic(root=None):
    try:
        saved = json.loads(_path(root).read_text(encoding="utf8"))
        result = saved["result"]
        if result["synthetic"] is True and result["version"] == 1 and _digest(result) == saved["digest"]:
            return result
    except FileNotFoundError:
        return {}
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return dict(error="Saved allocation demo is unreadable or has changed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", action="store_true")
    if not parser.parse_args().synthetic:
        parser.error("Only --synthetic is supported.")
    print(save_synthetic())
