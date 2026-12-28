"""Read-only chart evidence for a trade in a completed futures lab idea."""

from __future__ import annotations

from datetime import date
import json
from math import ceil

from . import archive_reports, history, lab, prop, research_review, setups
from .contracts import contract


def _log_row(row):
    if not isinstance(row, (list, tuple)) or len(row) != 6:
        raise ValueError("saved trade log row is malformed")
    day, side, signal_bar, quantity, net_cents, reason = row
    if (not isinstance(day, str) or isinstance(side, bool) or side not in (-1, 1)
            or isinstance(signal_bar, bool) or not isinstance(signal_bar, int) or signal_bar < 1
            or isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1
            or isinstance(net_cents, bool) or not isinstance(net_cents, int)
            or not isinstance(reason, str)):
        raise ValueError("saved trade log row is malformed")
    try:
        date.fromisoformat(day)
    except ValueError as exc:
        raise ValueError("saved trade log row is malformed") from exc
    return day, side, signal_bar, quantity, net_cents, reason


def _marks(found):
    return [dict(kind=kind, label=label, start=start, end=end,
                 low_ticks=min(low, high), high_ticks=max(low, high))
            for kind, label, start, end, low, high in found.marks]


def replay(key, index, directory=history.DIRECTORY) -> dict:
    """Return exact OHLC and verified execution details for one saved lab trade.

    The report and signal are read from the completed development lab. No provider,
    account, order, or model fitting path is used.
    """
    if not isinstance(key, str) or not key:
        raise ValueError("key must be a nonempty string")
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise ValueError("index must be a zero-based non-negative integer")

    # While the current plan has no results, replay the last finished run at the costs it was graded on.
    last, costs = archive_reports.last(directory), lab.COSTS
    if last:
        report = archive_reports.report(last["id"], key, directory)
        plan = lab._read(directory, "SELECT plan FROM plans WHERE id=?", (last["id"],))
        if not plan:
            raise ValueError("the saved run has no recorded costs")
        costs = json.loads(plan[0][0])["costs"]
    else:
        report = lab.report(key, directory)
    rows = report.get("log")
    if not isinstance(rows, list) or index >= len(rows):
        raise ValueError("trade index is outside the saved log")
    saved = _log_row(rows[index])
    day_text, side, signal_bar, quantity, net_cents, reason = saved

    # market() uses the existing verified archive and cached development context.
    days, contexts = setups.market("MNQ", directory)
    day_i = next((i for i, day in enumerate(days) if str(day.date) == day_text), None)
    if day_i is None:
        raise ValueError("saved trade date is absent from the development archive")
    day, context = days[day_i], contexts[day_i]
    entry = next((item for item in lab.entries() if item["key"] == key), None)
    if entry is None:
        raise ValueError("idea is not in the current completed lab")

    found = None
    if entry["setup"] == "odds":
        # The old model probability is not persisted. Rebuild the frozen detector at
        # the saved index/direction only; this does not train or refit a model.
        found = setups.find("odds", day.bars, context, start=signal_bar - 1,
                            accept=lambda candidate_side, at: at == signal_bar - 1 and candidate_side == side)
    else:
        found = lab._find(entry, day, context, {}, None)

    reconstructed = None
    if found is not None and found.at + 1 == signal_bar and found.side == side:
        result = lab._run(day.bars, found, entry["reward"], costs)
        fills = result["fills"]
        if fills and (abs(fills[0]["quantity"]) == quantity and result["net_cents"] == net_cents
                      and result["reason"] == reason):
            instrument = contract(day.bars[0].symbol)
            one_side_cost = costs["slippage_ticks"] + (costs["spread_ticks"] + 1) // 2
            friction = 2 * (one_side_cost * instrument.tick_cents + costs["fee_cents"])
            unit_risk = found.stop_ticks * instrument.tick_cents + friction
            reward_ticks = ceil((unit_risk * entry["reward"] + friction) / instrument.tick_cents)
            entry_bar = day.bars[found.at + 1]
            stop_level = entry_bar.open_ticks - side * found.stop_ticks
            target_level = entry_bar.open_ticks + side * reward_ticks
            reconstructed = dict(
                marked_low_cents=prop.from_result(result, day.bars).low,
                liquidation_low_cents=research_review.liquidation_stress(result, day.bars, costs).low,
                date=day_text, side=side, direction="long" if side > 0 else "short",
                signal_bar=signal_bar, signal_at=day.bars[found.at].at.isoformat(), quantity=quantity,
                net_cents=net_cents, reason=reason,
                entry=dict(at=fills[0]["at"], price_ticks=fills[0]["price_ticks"]),
                exit=dict(at=fills[-1]["at"], price_ticks=fills[-1]["price_ticks"]),
                stop_ticks=found.stop_ticks, target_ticks=reward_ticks,
                stop_price_ticks=stop_level, target_price_ticks=target_level,
            )

    verified = reconstructed is not None
    trade = reconstructed or dict(date=day_text, side=side, direction="long" if side > 0 else "short",
                                  signal_bar=signal_bar, signal_at=None,
                                  quantity=quantity, net_cents=net_cents, reason=reason,
                                  entry=None, exit=None, stop_ticks=None, target_ticks=None,
                                  stop_price_ticks=None, target_price_ticks=None)
    # Bar indexes are zero-based and `at` is the UTC bar-open timestamp. Signal bar
    # in the saved log is one-based; its close precedes entry at the next bar open.
    bars = [dict(index=i, at=bar.at.isoformat(), open_ticks=bar.open_ticks,
                 high_ticks=bar.high_ticks, low_ticks=bar.low_ticks, close_ticks=bar.close_ticks)
            for i, bar in enumerate(day.bars)]
    return dict(key=key, trade_index=index, trade_count=len(rows),
                idea={"name": report["name"], "rule": report["rule"], "family": report["family"],
                      "reward": report["reward"]},
                trade=trade, bars=bars,
                indicators=_marks(found) if verified else [],
                tick_size=1 / contract(day.bars[0].symbol).price_scale,
                evidence_source="reconstructed_and_verified" if verified else "saved_trade_log",
                prediction_available=entry["setup"] != "odds", routing=False)
