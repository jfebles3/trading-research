"""Bounded, offline futures strategy ideas and close-time signals.

This module consumes only caller supplied calibration sessions. It has no data,
provider, model, account, or order access. Proposal JSON is treated as untrusted
data and has a deliberately small allow-list schema.
"""

from __future__ import annotations

import json
from math import isfinite
from statistics import fmean
from typing import Sequence

from .qualification import QualificationResult
from .replay import Bar

_FAMILIES = ("trend", "mean_reversion", "range_breakout")
_REGIMES = ("all", "quiet", "volatile")
_MODES = ("fixed", "volatility", "structure", "trailing", "breakeven")
_FIELDS = {"name", "stop_ticks", "reward_r", "mode", "family", "lookback",
           "threshold_ticks", "regime"}
_DEFAULT_BUDGET = 12


def _positive_int(value, field, *, maximum=100):
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        raise ValueError(f"{field} must be an integer from 1 to {maximum}")
    return value


def _idea(value):
    if not isinstance(value, dict) or set(value) != _FIELDS:
        raise ValueError("proposal must contain exactly the supported strategy fields")
    if not isinstance(value["name"], str) or not value["name"].strip() or len(value["name"]) > 100:
        raise ValueError("name must be a nonempty string of at most 100 characters")
    if value["family"] not in _FAMILIES or value["regime"] not in _REGIMES or value["mode"] not in _MODES:
        raise ValueError("unsupported family, regime, or stop mode")
    _positive_int(value["stop_ticks"], "stop_ticks")
    _positive_int(value["lookback"], "lookback", maximum=20)
    _positive_int(value["threshold_ticks"], "threshold_ticks", maximum=20)
    reward = value["reward_r"]
    if isinstance(reward, bool) or not isinstance(reward, (int, float)) or not isfinite(reward) or not 0.25 <= reward <= 5:
        raise ValueError("reward_r must be finite and between 0.25 and 5")
    return {"name": value["name"].strip(), "stop_ticks": value["stop_ticks"],
            "reward_r": float(reward), "mode": value["mode"], "family": value["family"],
            "lookback": value["lookback"], "threshold_ticks": value["threshold_ticks"],
            "regime": value["regime"]}


def _true_range(bar, previous_close=None):
    value = bar.high_ticks - bar.low_ticks
    if previous_close is not None:
        value = max(value, abs(bar.high_ticks - previous_close), abs(bar.low_ticks - previous_close))
    return value


def volatility_regime(bars: Sequence[Bar], index: int, lookback: int = 5) -> str:
    """Classify completed bars through index against the proposal's tick threshold."""
    if index < 0 or index >= len(bars):
        raise ValueError("index is outside bars")
    start = max(0, index - lookback + 1)
    ranges = [_true_range(bars[j], bars[j - 1].close_ticks if j else None)
              for j in range(start, index + 1)]
    return "volatile" if fmean(ranges) >= 4 else "quiet"


def _signals(idea, bars):
    n = len(bars)
    if n == 0:
        return []
    result = [0] * n
    family, lookback, threshold = idea["family"], idea["lookback"], idea["threshold_ticks"]
    eligible = lambda i: idea["regime"] == "all" or volatility_regime(bars, i, lookback) == idea["regime"]
    if family == "range_breakout":
        opening_count = min(lookback, n)
        opening = bars[:opening_count]
        high = max(b.high_ticks for b in opening)
        low = min(b.low_ticks for b in opening)
        side = 0
        for i in range(opening_count, n):
            if side == 0 and eligible(i):
                if bars[i].close_ticks >= high + threshold:
                    side = 1
                elif bars[i].close_ticks <= low - threshold:
                    side = -1
            result[i] = side
        return result

    for i in range(1, n):
        if not eligible(i):
            continue
        if family == "trend":
            prior = max(0, i - lookback)
            change = bars[i].close_ticks - bars[prior].close_ticks
            prev_change = bars[i - 1].close_ticks - bars[max(0, i - 1 - lookback)].close_ticks
            if change >= threshold and prev_change < threshold:
                result[i] = 1
            elif change <= -threshold and prev_change > -threshold:
                result[i] = -1
        else:  # mean reversion: cross back through the prior-window mean after an excursion
            start = max(0, i - lookback)
            prior_mean = fmean(b.close_ticks for b in bars[start:i])
            previous = bars[i - 1].close_ticks
            current = bars[i].close_ticks
            if previous <= prior_mean - threshold and current > prior_mean:
                result[i] = 1
            elif previous >= prior_mean + threshold and current < prior_mean:
                result[i] = -1
    return result


def signals(idea: dict, bars: Sequence[Bar]) -> list[int]:
    """Return one causal -1/0/+1 target per bar, known at that bar's close."""
    normalized = _idea(idea)
    rows = list(bars)
    if any(not isinstance(bar, Bar) for bar in rows):
        raise ValueError("bars must contain Bar values")
    for i, bar in enumerate(rows):
        if bar.low_ticks > min(bar.open_ticks, bar.close_ticks) or bar.high_ticks < max(bar.open_ticks, bar.close_ticks):
            raise ValueError("invalid OHLC range")
        if i and (bar.symbol != rows[0].symbol or bar.at <= rows[i - 1].at):
            raise ValueError("bars must be ordered and use one symbol")
    return _signals(normalized, rows)


def _proposal_input(proposals):
    if proposals is None:
        return []
    if isinstance(proposals, str):
        try:
            proposals = json.loads(proposals)
        except (json.JSONDecodeError, TypeError) as exc:
            raise ValueError("proposals must be valid JSON") from exc
    if isinstance(proposals, dict):
        proposals = [proposals]
    if not isinstance(proposals, list):
        raise ValueError("proposals must be a JSON array or proposal object")
    return [_idea(item) for item in proposals]


def _calibration_rows(calibration):
    rows = []
    for sample in calibration:
        if not isinstance(sample, QualificationResult) or not sample.accepted or not sample.bars:
            continue
        rows.append(sample.bars)
    return rows


def _score(idea, sessions):
    outcomes = []
    for bars in sessions:
        targets = _signals(idea, bars)
        i = next((j for j, side in enumerate(targets[:-1]) if side), None)
        if i is not None:
            # The session's last bar open is the simulator's mandatory flat cutoff.
            # Its close is later and cannot be credited to the trade.
            outcomes.append(targets[i] * (bars[-1].open_ticks - bars[i + 1].open_ticks))
    # Mean realized ticks; no signal is neutral and candidates need repeated evidence.
    return (fmean(outcomes) if len(outcomes) >= 2 else float("-inf")), len(outcomes)


def propose(calibration, *, proposals=None, budget=12) -> list[dict]:
    """Rank a fixed local candidate grid on calibration sessions and merge safe proposals.

    Caller proposals are syntax/schema checked, deduplicated, and count toward the
    hard budget. No candidate can set simulator controls beyond these fixed fields.
    """
    budget = _positive_int(budget, "budget", maximum=64)
    supplied = _proposal_input(proposals)
    seen = set()
    output = []
    for idea in supplied:
        key = (idea["family"], idea["lookback"], idea["threshold_ticks"], idea["regime"],
               idea["stop_ticks"], idea["reward_r"], idea["mode"])
        if key not in seen and len(output) < budget:
            output.append(idea)
            seen.add(key)

    sessions = _calibration_rows(calibration)
    candidates = []
    for family in _FAMILIES:
        for regime in _REGIMES:
            for lookback in (3, 5):
                for threshold in (1, 2):
                    for stop, reward, mode in ((8, 1.5, "fixed"), (10, 2.0, "volatility")):
                        idea = {"name": f"{family}:{regime}:L{lookback}:T{threshold}:{stop}t:{reward:g}R",
                                "stop_ticks": stop, "reward_r": reward, "mode": mode,
                                "family": family, "lookback": lookback,
                                "threshold_ticks": threshold, "regime": regime}
                        score, count = _score(idea, sessions)
                        candidates.append((score, count, idea))
    candidates.sort(key=lambda item: (-item[0], -item[1], item[2]["name"]))
    # Preserve family coverage in the local shortlist even when one family owns
    # the highest calibration scores. This remains a fixed three-slot reserve.
    family_best = []
    for family in _FAMILIES:
        family_best.append(next(item for item in candidates if item[2]["family"] == family))
    ordered = family_best + [item for item in candidates if item not in family_best]
    for _, _, idea in ordered:
        key = (idea["family"], idea["lookback"], idea["threshold_ticks"], idea["regime"],
               idea["stop_ticks"], idea["reward_r"], idea["mode"])
        if key not in seen and len(output) < budget:
            output.append(idea)
            seen.add(key)
    return output


def monitor(rows) -> dict:
    """Pause after a losing streak or material realized equity drawdown."""
    if not isinstance(rows, (list, tuple)):
        raise ValueError("rows must be a list of trade results")
    balance = peak = drawdown = 0
    loss_streak = max_loss_streak = 0
    reasons = []
    for row in rows:
        if not isinstance(row, dict) or isinstance(row.get("net_cents"), bool) or not isinstance(row.get("net_cents"), int):
            raise ValueError("each row needs integer net_cents")
        net = row["net_cents"]
        fills = row.get("fills")
        r_multiple = row.get("r_multiple")
        if not isinstance(fills, list) or (r_multiple is not None and
                (isinstance(r_multiple, bool) or not isinstance(r_multiple, (int, float)) or not isfinite(r_multiple))):
            raise ValueError("each row needs fills and a finite r_multiple or null")
        balance += net
        peak = max(peak, balance)
        drawdown = max(drawdown, peak - balance)
        loss_streak = loss_streak + 1 if net < 0 else 0
        max_loss_streak = max(max_loss_streak, loss_streak)
    if max_loss_streak >= 3:
        reasons.append("three_consecutive_losses")
    if drawdown >= 50_000:
        reasons.append("drawdown_limit")
    if len(rows) >= 8:
        recent = [row["r_multiple"] for row in rows[-8:] if row["r_multiple"] is not None]
        if len(recent) >= 6 and fmean(recent) < -0.25:
            reasons.append("recent_r_deterioration")
    return {"paused": bool(reasons), "reasons": reasons, "drawdown_cents": int(drawdown)}
