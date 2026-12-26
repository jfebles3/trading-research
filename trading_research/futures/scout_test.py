from __future__ import annotations

import math
from statistics import mean, stdev

from . import history, lab, prop, scout, study


def validate(card):
    """Check that a Scout card can be replayed against the local MNQ minute archive."""
    # Reuse Scout's exact schema checks without persisting the card.
    card, _ = scout.normalize(card)
    if not card["data_available"]:
        raise ValueError("card data is marked unavailable")
    entry, stop, exit_rule = card["entry"], card["stop"], card["exit"]
    for i, row in enumerate(entry["conditions"]):
        field, unit = row["field"], row["unit"]
        if field.startswith("close_vs_") and (unit != "ticks" or row["operator"] not in ("gt", "lt")):
            raise ValueError("Breakout rules require a tick offset and strict comparison")
        if field in {"volume", "vwap"}:
            raise ValueError(f"entry.conditions[{i}] field {field} is absent from the MNQ archive")
        if field in {"open", "high", "low", "close", "range", "prior_high", "prior_low", "session_open"} and unit not in {"ticks", "points", "price"}:
            raise ValueError(f"entry.conditions[{i}] unit {unit} cannot be applied to a price field")
        if field in {"range", "prior_high", "prior_low", "session_open"} and row["operator"].startswith("crosses_"):
            raise ValueError(f"entry.conditions[{i}] crossing operator is not supported for {field}")
        if row["timeframe"] in {"session", "prior_session"}:
            raise ValueError(f"entry.conditions[{i}] timeframe cannot produce a causal intraday entry")
    if exit_rule["type"] == "fixed_target" and exit_rule["value"] <= 0:
        raise ValueError("fixed target must be positive")
    return {**card, "entry": entry, "stop": stop, "exit": exit_rule}


def _ticks(value, unit):
    if unit == "ticks":
        return value
    # MNQ is 4 ticks per index point and the archive stores integer ticks.
    if unit == "points":
        return value * 4
    if unit == "price":
        return value * 4
    raise ValueError(f"unsupported price unit: {unit}")


def _series(day, timeframe):
    bars = day.bars
    if timeframe in {"session", "prior_session"}:
        return []
    width = int(timeframe[:-1])
    # Return completed, aligned buckets with their ending source-bar index.
    out = []
    for end in range(width - 1, len(bars), width):
        group = bars[end - width + 1:end + 1]
        out.append((end, {"open": group[0].open_ticks, "high": max(b.high_ticks for b in group),
                          "low": min(b.low_ticks for b in group), "close": group[-1].close_ticks,
                          "range": max(b.high_ticks for b in group) - min(b.low_ticks for b in group)}))
    return out


def _condition(rule, current, previous, day, index, prior):
    field = rule["field"]
    if field.startswith("close_vs_"):
        edge = field.rsplit("_", 1)[1]
        if "opening15" in field:
            if index < 15:
                return False
            opening = day.bars[:15]
            reference = max(b.high_ticks for b in opening) if edge == "high" else min(b.low_ticks for b in opening)
        else:
            reference = prior.get(edge)
        if reference is None:
            return False
        got = current["close"] - reference
    elif rule["timeframe"] == "prior_session":
        got = prior.get("high" if field == "prior_high" else "low" if field == "prior_low" else field)
    elif field == "prior_high":
        got = prior.get("high")
    elif field == "prior_low":
        got = prior.get("low")
    elif field == "session_open":
        got = day.bars[0].open_ticks
    else:
        got = current.get(field)
    if got is None:
        return False
    wanted = _ticks(rule["value"], rule["unit"])
    op = rule["operator"]
    if op == "gt": return got > wanted
    if op == "gte": return got >= wanted
    if op == "lt": return got < wanted
    if op == "lte": return got <= wanted
    if op == "eq": return got == wanted
    if previous is None: return False
    before = previous.get(field)
    if before is None: return False
    return before <= wanted < got if op == "crosses_above" else before >= wanted > got


def _signals(day, prior, card):
    entry = card["entry"]
    tf = entry["conditions"][0]["timeframe"]
    by_timeframe = {}
    for rule in entry["conditions"]:
        rule_tf = rule["timeframe"]
        if rule_tf not in by_timeframe:
            by_timeframe[rule_tf] = _series(day, rule_tf)
    rows = by_timeframe[tf]
    indexed = {name: {end: (n, values) for n, (end, values) in enumerate(series)}
               for name, series in by_timeframe.items()}
    out = []
    for end, _ in rows:
        all_true = True
        for rule in entry["conditions"]:
            # A condition's own timeframe is independently sampled; align only at its close.
            matched = indexed[rule["timeframe"]].get(end)
            if matched is None:
                all_true = False
                break
            position, value = matched
            candidates = by_timeframe[rule["timeframe"]]
            prev = candidates[position - 1][1] if position else None
            if not _condition(rule, value, prev, day, end, prior):
                all_true = False
                break
        if all_true and end + 1 < len(day.bars):
            out.append(end + 1)
    return out


def _one_day(day, prior, card, *, extra_slip=0, signals=None):
    if signals is None:
        signals = _signals(day, prior, card)
    if not signals:
        return 0
    side = 1 if card["entry"]["side"] == "long" else -1
    stop_ticks = _ticks(card["stop"]["value"], card["stop"]["unit"])
    exit_rule = card["exit"]
    target = exit_rule["value"] if exit_rule["type"] == "fixed_target" else None
    if target is not None:
        target = int(target)
    cost = 2 * (study.COSTS["MNQ"]["fee_cents"] +
                (study.COSTS["MNQ"]["slippage_ticks"] + (study.COSTS["MNQ"]["spread_ticks"] + 1) // 2 + extra_slip) * 50)
    # One trade per session, filled next bar open. Stop wins ties within a bar.
    start = signals[0]
    bars = day.bars
    entry = bars[start].open_ticks
    leave = bars[-1].close_ticks
    for j in range(start, len(bars)):
        b = bars[j]
        adverse = entry - stop_ticks if side > 0 else entry + stop_ticks
        take = entry + target if side > 0 and target is not None else entry - target if target is not None else None
        # If the market opens through a stop, model the worse open fill. Targets retain their limit price.
        stopped = (b.open_ticks <= adverse or b.low_ticks <= adverse) if side > 0 else (b.open_ticks >= adverse or b.high_ticks >= adverse)
        won = (b.open_ticks >= take or b.high_ticks >= take if side > 0 else b.open_ticks <= take or b.low_ticks <= take) if take is not None else False
        if stopped:
            leave = b.open_ticks if (b.open_ticks <= adverse if side > 0 else b.open_ticks >= adverse) else adverse
            break
        if won:
            leave = take
            break
        if exit_rule["type"] == "time_limit" and j - start + 1 >= exit_rule["value"]:
            leave = b.close_ticks
            break
    gross = side * (leave - entry) * 50
    return gross - cost


def _prior(day):
    if not day.bars:
        return {}
    return {"high": max(b.high_ticks for b in day.bars), "low": min(b.low_ticks for b in day.bars)}


def evaluate(card, *, attempts, directory):
    """Run a causal, development-only screen over the local MNQ archive."""
    card = validate(card)
    if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts < 1:
        raise ValueError("attempts must be a positive whole number")
    days, rejected = history.load("MNQ", directory)
    if len(days) < study.TRAIN + study.PURGE + study.TEST:
        raise ValueError(f"need at least {study.TRAIN + study.PURGE + study.TEST} accepted sessions for a walk-forward screen")
    if any(day.date >= history.PROTECTED for day in days):
        raise ValueError("Protected sessions cannot enter Scout")
    all_trades, stressed_trades, trade_flags = [], [], []
    split_reports = []
    for test_start in range(study.TRAIN + study.PURGE, len(days), study.TEST):
        test_end = min(len(days), test_start + study.TEST)
        chosen, stress, fold_trades = [], [], 0
        for i in range(test_start, test_end):
            prior = _prior(days[i - 1])
            signals = _signals(days[i], prior, card)
            trade_flags.append(bool(signals))
            fold_trades += bool(signals)
            net = _one_day(days[i], prior, card, signals=signals)
            stressed = net - 100 if signals else 0  # One extra 50-cent tick per fill.
            chosen.append(net)
            stress.append(stressed)
            all_trades.append(net)
            stressed_trades.append(stressed)
        split_reports.append({"start": str(days[test_start].date), "end": str(days[test_end - 1].date),
                              "sessions": test_end - test_start, "net_cents": sum(chosen),
                              "stressed_net_cents": sum(stress), "trades": fold_trades})
    trade_count = sum(trade_flags)
    net = sum(all_trades)
    stressed_net = sum(stressed_trades)
    # Existing prop career simulator includes evaluation resets, funded payout rules and fees.
    prop_days = []
    for v, traded in zip(stressed_trades, trade_flags):
        stop_loss = -_ticks(card["stop"]["value"], card["stop"]["unit"]) * 50
        fee_and_slip = 2 * (study.COSTS["MNQ"]["fee_cents"] +
                            (study.COSTS["MNQ"]["slippage_ticks"] +
                             (study.COSTS["MNQ"]["spread_ticks"] + 1) // 2 + 1) * 50)
        low = min(v, stop_loss - fee_and_slip, 0) if traded else 0
        prop_days.append(prop.Day(v, low, max(v, 0), int(traded)))
    prop_result = prop.career(prop_days, prop.PRESETS[prop.FIRM], size=1)
    simulated = prop.simulate(prop_days, prop.PRESETS[prop.FIRM], size=1)
    shuffled, blocks = lab._resample(stressed_trades, seed=41)
    drawdowns = {name: lab._path_summary(paths) for name, paths in (("shuffle", shuffled), ("blocks", blocks))}
    mean_net = mean(all_trades) if all_trades else 0
    sd = stdev(all_trades) if len(all_trades) > 1 else 0
    # Preliminary normal approximation. The separate lab retains its full qualification gates.
    z = (mean_net / (sd / math.sqrt(len(all_trades)))) if sd and all_trades else 0
    raw_p = 0.5 * math.erfc(z / math.sqrt(2))
    adjusted_p = min(1.0, raw_p * attempts)
    reasons = []
    if trade_count < lab.MIN_TRADES: reasons.append(f"only {trade_count} out-of-sample trades; {lab.MIN_TRADES} required for this screen")
    if net <= 0: reasons.append("walk-forward net after base costs is not positive")
    if stressed_net <= 0: reasons.append("walk-forward net after one extra tick per fill is not positive")
    if adjusted_p > 0.05: reasons.append("multiple-testing-adjusted development evidence is below the preliminary 95% screen")
    if prop_result["net_cents"] <= 0: reasons.append("simulated prop career is not net positive after fees")
    if simulated["mean_net_cents"] <= 0 or simulated["profit_chance"] < .5:
        reasons.append("stressed prop simulations miss the annual profitability gate")
    if any(summary["p95_drawdown_cents"] >= lab.LIMIT for summary in drawdowns.values()):
        reasons.append("resampled drawdown reaches the lab limit")
    reason = "Passed initial screening. Independent validation still required." if not reasons else ". ".join(reasons)
    return {"trades": trade_count, "net_cents": net, "payout_cents": simulated["mean_net_cents"],
            "promising": not reasons, "reason": reason,
            "evidence": {"routing": False, "synthetic": False, "screen_only": True,
                         "attempts": attempts, "adjusted_p": adjusted_p, "stressed_net_cents": stressed_net,
                         "costs": {"fee_cents_per_fill": study.COSTS["MNQ"]["fee_cents"],
                                   "spread_ticks": study.COSTS["MNQ"]["spread_ticks"],
                                   "slippage_ticks": study.COSTS["MNQ"]["slippage_ticks"],
                                   "stress_extra_ticks_per_fill": 1},
                         "splits": split_reports, "prop": prop_result, "simulated_year": simulated,
                         "firm": prop.FIRM, "drawdowns": drawdowns,
                         "accepted_sessions": len(days), "rejected_sessions": len(rejected),
                         "train": study.TRAIN, "purge": study.PURGE, "test": study.TEST}}
