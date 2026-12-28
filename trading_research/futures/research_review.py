"""Read-only checks for the MNQ development evidence and prospective study briefs."""
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import sqlite3
from statistics import stdev

from . import archive_reports, history, lab, prop, scout, study


def _spread(rows):
    scores = [json.loads(raw)["sharpe"] for raw, in rows]
    finite = [s for s in scores if s is not None and math.isfinite(s)]
    return dict(total=len(scores), usable=len(finite), spread=stdev(finite) if len(finite) >= 2 else None)


def audit(directory=history.DIRECTORY):
    """Compare separate samples. The two windows are not interchangeable."""
    current = lab.status(directory)
    shown, latest = archive_reports.last(directory, current) or current, []
    if shown.get("state") == "finished":
        latest = lab._read(directory, "SELECT report FROM results WHERE plan=?", (shown["id"],))
    earlier = study._read(directory, "SELECT result FROM sweep_ideas WHERE root=?", ("MNQ",))
    return dict(routing=False, lab=_spread(latest), sweep=_spread(earlier),
                prior=current.get("prior"), fee_cents=lab.COSTS["fee_cents"],
                official_fee_cents=50, checked="2026-12-27",
                unresolved=["Confirm the $124.90 coupon price and $124 reset at checkout. They can change.",
                            "Confirm the platform's open-position mark and fee timing.",
                            "Verify withdrawal processing and the transition after five payouts."])


def liquidation_stress(result, bars, costs):
    """Alternate adverse excursion if a position must be closed immediately.

    Keep the original realized net and high. Do not deduct exit costs again from
    an already settled fill. This is a stress assumption, not a broker quote.
    """
    day = prop.from_result(result, bars)
    if not day.contracts:
        return day
    entry, leave = result["fills"]
    side = 1 if entry["quantity"] > 0 else -1
    tick = study.contract(entry["symbol"]).tick_cents
    exit_ticks = costs["slippage_ticks"] + (costs["spread_ticks"] + 1) // 2
    low = day.low
    active = False
    for bar in bars:
        stamp = bar.at.isoformat()
        active |= stamp == entry["at"]
        if not active:
            continue
        if stamp == leave["at"] and result["reason"] != "target":
            break
        mark = bar.low_ticks if side > 0 else bar.high_ticks
        ticks = side * (mark - entry["price_ticks"]) - exit_ticks
        low = min(low, (ticks * tick - costs["fee_cents"]) * day.contracts - entry["fee_cents"])
        if stamp == leave["at"]:
            break
    return day._replace(low=low)


def brief(directory=history.DIRECTORY):
    """Freeze hypotheses separately from any executable plan or spending approval."""
    cards = scout.status(directory)["shortlist"]
    if not cards:
        raise ValueError("Add a sourced MNQ proposal with available data first.")
    protocol = dict(version=1, market="MNQ", proposals=cards, trial_budget=len(cards),
                    prior=lab.status(directory).get("id"), archive=history.fingerprint("MNQ", directory),
                    protected_from=history.PROTECTED.isoformat(),
                    controls="Match entry minute, direction, prior range quintile and stop distance. "
                             "Use training-only quintiles and 20 matched draws per entry. Reject insufficient matches.",
                    train=study.TRAIN, purge=study.PURGE, test=study.TEST, minimum_trades=lab.MIN_TRADES,
                    costs=lab.COSTS, extra_ticks_per_fill=1, drawdown_limit_cents=lab.LIMIT,
                    checks=list(lab.CHECKS), dsr_min=.95, efficiency_min=.5, minimum_control_percentile=.95,
                    policy="Count all tested variants. Require all existing gates and positive stressed net on "
                           "walk-forward trades. No parameter expansion or automatic promotion. "
                           "Resolve account assumptions and review rule implementation before approval.")
    raw = study.encode(protocol)
    return dict(id=hashlib.sha256(raw.encode()).hexdigest(), protocol=protocol, routing=False)


def freeze(expected, directory=history.DIRECTORY):
    item = brief(directory)
    if item["id"] != expected:
        raise ValueError("The shortlist or protocol changed. Review it again.")
    with closing(sqlite3.connect(Path(directory) / scout.DB)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS briefs (id TEXT PRIMARY KEY, protocol TEXT NOT NULL)")
        for verb in ("UPDATE", "DELETE"):
            db.execute(f"CREATE TRIGGER IF NOT EXISTS briefs_{verb} BEFORE {verb} ON briefs "
                       "BEGIN SELECT RAISE(ABORT, 'immutable study brief'); END")
        db.execute("INSERT OR IGNORE INTO briefs VALUES (?,?)", (expected, study.encode(item["protocol"])))
    return item


def frozen(directory=history.DIRECTORY):
    path = Path(directory) / scout.DB
    items = []
    if path.exists():
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='briefs'").fetchone():
                for key, raw in db.execute("SELECT id,protocol FROM briefs ORDER BY rowid DESC"):
                    if hashlib.sha256(raw.encode()).hexdigest() != key:
                        raise ValueError("Study brief fingerprint mismatch.")
                    items.append(dict(id=key, protocol=json.loads(raw)))
    return dict(items=items, routing=False)
