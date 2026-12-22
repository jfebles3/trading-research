"""Offline Phase 8 probability research on generated sessions. No market loader or promotion path."""
import argparse
from datetime import date, datetime, timedelta
import hashlib
import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

from trading_research.config import ROOT

VERSION = "synthetic-cross-market-v1"
WINDOW = 40
FEATURES = ("Local", "Related")
LOGS = ROOT / "logs"


def synthetic(seed=8, n=160):
    """Invented daily clock, including weekends. Related releases occasionally miss the decision."""
    rng = np.random.default_rng(seed)
    inputs = {name: [] for name in FEATURES}
    sessions = []
    for i in range(n):
        day = date(2020, 1, 1) + timedelta(days=i)
        local, related, noise = rng.normal(size=3)
        for name, value in zip(FEATURES, (local, related)):
            hour = 14 if name == "Local" else 16 if i % 4 == 1 else 13
            inputs[name].append(dict(observed=f"{day}T12:00Z", available=f"{day}T{hour}:00Z", value=float(value)))
        sign = 1 if i < n // 2 else -1
        sessions.append(dict(decision=f"{day}T15:00Z", entry=f"{day}T16:00Z", exit=f"{day}T20:00Z",
                             released=f"{day + timedelta(days=2)}T10:00Z",
                             change=math.tanh(float(noise + .3 * local + sign * .8 * related)) * .02))
    return dict(source=VERSION, synthetic=True, seed=seed, sessions=sessions, inputs=inputs)


def _time(value):
    parsed = datetime.strptime(value, "%Y-%m-%dT%H:%MZ")
    if parsed.strftime("%Y-%m-%dT%H:%MZ") != value:
        raise ValueError("Require canonical UTC minute")
    return value


def _validate(data):
    if (data["source"] != VERSION or data["synthetic"] is not True or type(data["seed"]) is not int
            or set(data["inputs"]) != set(FEATURES) or not 1 <= len(data["sessions"]) <= 1000):
        raise ValueError("Expected bounded generated inputs with provenance")
    previous = ""
    for row in data["sessions"]:
        decision, entry, exit_at, released = (_time(row[k]) for k in ("decision", "entry", "exit", "released"))
        if not previous < decision < entry < exit_at <= released or decision[:10] != exit_at[:10]:
            raise ValueError("Invalid decision, fill or label chronology")
        if type(row["change"]) not in (float, int) or not -.5 <= row["change"] <= .5:
            raise ValueError("Invalid generated return")
        previous = exit_at[:10] + "T23:59Z"
    for series in data["inputs"].values():
        if not 1 <= len(series) <= 1000:
            raise ValueError("Missing or oversized input")
        previous = ""
        for item in series:
            if not previous < _time(item["observed"]) <= _time(item["available"]):
                raise ValueError("Input dates must increase and precede release")
            previous = item["observed"]
            if type(item["value"]) not in (float, int) or not -100 <= item["value"] <= 100:
                raise ValueError("Invalid feature")


def _predict(history, x):
    """Fixed ridge linear probability model. Unpenalized intercept. No search."""
    matrix = np.array([r["x"] for r in history])
    y = np.array([r["actual"] for r in history])
    centered = matrix - matrix.mean(axis=0)
    beta = np.linalg.solve(centered.T @ centered + 10 * np.eye(len(x)), centered.T @ (y - y.mean()))
    p = y.mean() + (x - matrix.mean(axis=0)) @ beta
    return float(np.clip(p, 0, 1)), float(y.mean())


def calibration(rows):
    result = []
    for i in range(10):
        group = [r for r in rows if min(9, int(r["probability"] * 10)) == i]
        if group:
            result.append(dict(bin=i, count=len(group), predicted=sum(r["probability"] for r in group) / len(group),
                               actual=sum(r["actual"] for r in group) / len(group)))
    return result


def evaluate(data, fee_bps=5):
    _validate(data)
    if type(fee_bps) is not int or not 0 <= fee_bps <= 100:
        raise ValueError("Invalid per-side fee")
    history, rows = [], []
    values = dict(Model=10000., Baseline=10000.)
    for session in data["sessions"]:
        decision = session["decision"]
        # Series are in observation order. A late release of an older observation cannot replace a newer one.
        sources = {name: next((point for point in reversed(series) if point["available"] <= decision), None)
                   for name, series in data["inputs"].items()}
        if None in sources.values():
            raise ValueError("No prior release for decision")
        x = [sources[k]["value"] for k in FEATURES]
        train = [r for r in history if r["released"] <= decision][-WINDOW:]
        actual = int(session["change"] > 0)
        if len(train) == WINDOW:
            probability, baseline = _predict(train, x)
            for name, forecast in (("Model", probability), ("Baseline", baseline)):
                if forecast > .5:
                    fee = fee_bps / 10000
                    values[name] *= (1 + session["change"]) * (1 - fee) / (1 + fee)
            rows.append(dict(**session, **values, date=decision[:10], sources=sources, probability=probability,
                             baseline=baseline, actual=actual, trained_through=train[-1]["decision"],
                             latest_label=max(r["released"] for r in train)))
        history.append(dict(x=x, actual=actual, decision=decision, released=session["released"]))
    if not rows:
        raise ValueError("Insufficient released labels")
    fingerprint = hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()
    scores = {k: sum((r[k] - r["actual"]) ** 2 for r in rows) / len(rows) for k in ("probability", "baseline")}
    return dict(synthetic=True, version=VERSION, seed=data["seed"], sha256=fingerprint, window=WINDOW,
                model="Ridge probability, penalty 10", control="Training positive fraction", fee_bps=fee_bps,
                brier=scores, rows=rows, calibration=calibration(rows))


def _path(root):
    return Path(root or LOGS) / "synthetic" / "models" / "demo.json"


def _checksum(result):
    return hashlib.sha256(json.dumps(result, sort_keys=True, allow_nan=False).encode()).hexdigest()


def save_synthetic(root=None):
    target = _path(root)
    result = evaluate(synthetic())
    result["checksum"] = _checksum(result)
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, mode="w", delete=False, encoding="utf8") as stream:
        json.dump(result, stream, allow_nan=False)
    try:
        os.replace(stream.name, target)
    finally:
        Path(stream.name).unlink(missing_ok=True)
    return target


def load_synthetic(root=None):
    path = _path(root)
    if not path.exists():
        return {}
    result = json.loads(path.read_text(encoding="utf8"))
    if (not isinstance(result, dict) or result.get("synthetic") is not True or result.get("version") != VERSION
            or not result.get("rows") or not result.get("calibration")
            or result.pop("checksum", None) != _checksum(result)):
        raise ValueError("Invalid synthetic model report")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", action="store_true")
    if not parser.parse_args().synthetic:
        parser.error("Only --synthetic is supported")
    print(save_synthetic())
