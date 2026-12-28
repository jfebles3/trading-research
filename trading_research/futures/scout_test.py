from __future__ import annotations

from collections import deque
import math
from statistics import mean, stdev

from . import history, lab, prop, scout, setups, study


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


def _smoother(kind, length):
    """A running average. EMA and Wilder's ATR start from a simple average, as charting platforms do."""
    seen, value = deque(maxlen=length), None

    def add(number):
        nonlocal value
        seen.append(number)
        if len(seen) < length:
            return None
        if kind == "sma" or value is None:
            value = sum(seen) / length
        else:
            value += (number - value) * (1 / length if kind == "atr" else 2 / (length + 1))
        return value
    return add


def _lines(days, card):
    """Each session's averages by (timeframe, bar index). They carry over regular sessions and restart at a contract roll."""
    crosses = [(rule["timeframe"], rule["field"], scout.average(rule["field"])) for rule in card["entry"]["conditions"] if scout.average(rule["field"])]
    wanted = {}
    for timeframe, _, pair in crosses:
        wanted.setdefault(timeframe, set()).update(set(pair) - {"close"})
    if card["stop"]["type"] == "atr":
        wanted.setdefault(card["entry"]["conditions"][0]["timeframe"], set()).add(card["stop"]["unit"])
    symbol, out = None, []
    for day in days:
        if day.bars[0].symbol != symbol:
            symbol, closes, gaps = day.bars[0].symbol, {}, {}
            smoothers = {(timeframe, name): _smoother(name[:3], int(name[3:])) for timeframe, names in wanted.items() for name in names}
        lines = {}
        for timeframe, names in wanted.items():
            for end, candle in _series(day, timeframe):
                close = candle["close"]
                before = closes.get(timeframe, close)
                closes[timeframe] = close
                true_range = max(candle["high"], before) - min(candle["low"], before)
                now = {"close": close, **{name: smoothers[timeframe, name](true_range if name.startswith("atr") else close) for name in names}}
                for own, field, (fast, slow) in crosses:
                    if own == timeframe and now[fast] is not None and now[slow] is not None:
                        gap = now[fast] - now[slow]
                        now[field] = gaps.get((own, field)), gap
                        gaps[own, field] = gap
                lines[timeframe, end] = now
        out.append(lines)
    return out


def _level(period, edge, day, index, prior):
    """The price of a level at this bar, or None before it is known."""
    if not period.startswith("opening"):
        return prior.get(edge if period == "previous" else "night_" + edge)
    width = int(period.removeprefix("opening"))
    if index < width:
        return None
    return max(b.high_ticks for b in day.bars[:width]) if edge == "high" else min(b.low_ticks for b in day.bars[:width])


def _condition(rule, current, previous, day, index, prior):
    field = rule["field"]
    if scout.average(field):
        before, now = prior["lines"][rule["timeframe"], index].get(field, (None, None))
        return before is not None and (before <= 0 < now if rule["operator"] == "crosses_above" else before >= 0 > now)
    if at := scout.level(field):
        action, period, edge = at
        reference = _level(period, edge, day, index, prior)
        if reference is None:
            return False
        got = current["close"] - reference
        if action != "close_vs":
            up = 1 if rule["operator"] == "gt" else -1
            touch = up * (current["low" if up > 0 else "high"] - reference)
            if up * got <= 0 or touch > 0:
                return False
            if action == "reject":
                return touch < 0
            # A retest needs a finished break: the session was on the near side once, and the last candle closed beyond.
            earlier = day.bars[:index + 1 - int(rule["timeframe"][:-1])]
            return (previous is not None and up * (previous["close"] - reference) > 0
                    and any(up * (p - reference) <= 0 for p in (day.bars[0].open_ticks, *(b.close_ticks for b in earlier))))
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


def _sides(card):
    """The one-sided rules in a card. A two-sided card is written for longs and mirrored for shorts."""
    if card["entry"]["side"] != "both":
        return [card]
    swap = {"high": "low", "low": "high", "gt": "lt", "lt": "gt", "crosses_above": "crosses_below", "crosses_below": "crosses_above"}
    mirrored = [dict(rule, field=rule["field"] if scout.average(rule["field"]) else rule["field"].rsplit("_", 1)[0] + "_" + swap[scout.level(rule["field"])[2]],
                     operator=swap[rule["operator"]], value=-rule["value"]) for rule in card["entry"]["conditions"]]
    return [dict(card, entry=dict(side="long", conditions=card["entry"]["conditions"])),
            dict(card, entry=dict(side="short", conditions=mirrored))]


def _risk(day, start, prior, card):
    """Stop distance in ticks from the fill, or None when the fill is already past the stop."""
    stop = card["stop"]
    if stop["type"] == "atr":
        size = prior["lines"][card["entry"]["conditions"][0]["timeframe"], start - 1][stop["unit"]]
        return size and max(1, round(size * stop["value"]))
    ticks = _ticks(stop["value"], stop["unit"])
    if stop["type"] == "fixed":
        return ticks
    up = 1 if card["entry"]["side"] == "long" else -1
    far = "low_ticks" if up > 0 else "high_ticks"
    rule = card["entry"]["conditions"][0]
    action, period, edge = scout.level(rule["field"]) or ("", "", "")
    if stop["type"] == "range":
        extreme = _level(period, "low" if up > 0 else "high", day, start - 1, prior)
        if extreme is None:
            return None
    else:
        first = start - int(rule["timeframe"][:-1])
        if action == "reject":  # a sweep can last several candles, and the stop belongs past all of it
            reference = _level(period, edge, day, start - 1, prior)
            while first and up * (getattr(day.bars[first - 1], far) - reference) < 0:
                first -= 1
        extreme = up * min(up * getattr(b, far) for b in day.bars[first:start])
    distance = up * (day.bars[start].open_ticks - extreme) + ticks
    return distance if distance > 0 else None


def _gap_touch(day, rule):
    """First return to a fair value gap as (bar index, limit fill, far edge, first candle's extreme), or None."""
    up, near, far = (1, "low", "high") if rule["operator"] == "gt" else (-1, "high", "low")
    width = int(rule["timeframe"][:-1])
    candles, gaps = [values for _, values in _series(day, rule["timeframe"])], []
    for i, bar in enumerate(day.bars):
        # A limit order counts as filled only when price trades through it, and never before the third candle closes.
        if hit := [g for g in gaps if up * (getattr(bar, near + "_ticks") - g[0]) < 0]:
            edge, other, extreme = max(hit, key=lambda g: up * g[0])
            return i, up * min(up * edge, up * bar.open_ticks), other, extreme
        done = (i + 1) // width
        if (i + 1) % width == 0 and done >= 3:
            first, third = candles[done - 3], candles[done - 1]
            if up * (third[near] - first[far]) > 0:
                gaps.append((third[near], first[far], first[near]))
    return None


def _gap_trade(day, card):
    found = [(hit, one) for one in _sides(card) if (hit := _gap_touch(day, one["entry"]["conditions"][0]))]
    if not found or (len(found) == 2 and found[0][0][0] == found[1][0][0]):
        return None
    (start, fill, other, extreme), one = min(found, key=lambda f: f[0][0])
    stop = one["stop"]
    risk = _ticks(stop["value"], stop["unit"])
    if stop["type"] != "fixed":
        risk += (1 if one["entry"]["side"] == "long" else -1) * (fill - (other if stop["type"] == "range" else extreme))
    return (start, risk, one, fill) if risk > 0 else None


def _trade(day, prior, card):
    """The session's one trade as (bar index, stop distance, one-sided rule), or None. A gap trade adds its limit fill."""
    if card["entry"]["conditions"][0]["field"] in scout.GAPS:
        return _gap_trade(day, card)
    found = [(signals[0], one) for one in _sides(card) if (signals := _signals(day, prior, one))]
    if not found or (len(found) == 2 and found[0][0] == found[1][0]):
        return None  # both sides at once give no direction
    start, one = min(found, key=lambda f: f[0])
    risk = _risk(day, start, prior, one)
    return risk and (start, risk, one)


def _one_day(day, trade, *, extra_slip=0):
    if not trade:
        return 0
    start, stop_ticks, card, *limit = trade
    side = 1 if card["entry"]["side"] == "long" else -1
    exit_rule = card["exit"]
    target = None
    if exit_rule["type"] == "fixed_target":
        target = int(exit_rule["value"])
    elif exit_rule["type"] == "risk_multiple":
        target = max(1, round(exit_rule["value"] * stop_ticks))
    cost = 2 * (study.COSTS["MNQ"]["fee_cents"] +
                (study.COSTS["MNQ"]["slippage_ticks"] + (study.COSTS["MNQ"]["spread_ticks"] + 1) // 2 + extra_slip) * 50)
    # One trade per session, filled next bar open or at a gap's limit price. Stop wins ties within a bar.
    bars = day.bars
    entry = limit[0] if limit else bars[start].open_ticks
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
        if won and not (limit and j == start):  # that bar's high may have come before the limit filled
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
    nights = {}
    if any("overnight" in rule["field"] for rule in card["entry"]["conditions"]):
        nights = {d.date: dict(night_high=c.night_high, night_low=c.night_low) for d, c in zip(*setups.market("MNQ", directory))}
    lines = _lines(days, card)
    all_trades, stressed_trades, risks = [], [], []
    split_reports = []
    for test_start in range(study.TRAIN + study.PURGE, len(days), study.TEST):
        test_end = min(len(days), test_start + study.TEST)
        chosen, stress, fold_trades = [], [], 0
        for i in range(test_start, test_end):
            # Yesterday's prices belong to another contract after a roll, so they are not levels today.
            joined = days[i].bars[0].symbol == days[i - 1].bars[0].symbol
            prior = {**(_prior(days[i - 1]) if joined else {}), **nights.get(days[i].date, {}), "lines": lines[i]}
            trade = _trade(days[i], prior, card)
            risks.append(trade[1] if trade else 0)
            fold_trades += bool(trade)
            net = _one_day(days[i], trade)
            stressed = net - 100 if trade else 0  # One extra 50-cent tick per fill.
            chosen.append(net)
            stress.append(stressed)
            all_trades.append(net)
            stressed_trades.append(stressed)
        split_reports.append({"start": str(days[test_start].date), "end": str(days[test_end - 1].date),
                              "sessions": test_end - test_start, "net_cents": sum(chosen),
                              "stressed_net_cents": sum(stress), "trades": fold_trades})
    trade_count = sum(map(bool, risks))
    net = sum(all_trades)
    stressed_net = sum(stressed_trades)
    # Existing prop career simulator includes evaluation resets, funded payout rules and fees.
    prop_days = []
    for v, risk in zip(stressed_trades, risks):
        stop_loss = -risk * 50
        fee_and_slip = 2 * (study.COSTS["MNQ"]["fee_cents"] +
                            (study.COSTS["MNQ"]["slippage_ticks"] +
                             (study.COSTS["MNQ"]["spread_ticks"] + 1) // 2 + 1) * 50)
        low = min(v, stop_loss - fee_and_slip, 0) if risk else 0
        prop_days.append(prop.Day(v, low, max(v, 0), int(bool(risk))))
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
