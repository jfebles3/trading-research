"""Bounded, offline futures day-trading ideas: schema, causal signals, AI prompt.

Pure functions only. No data, provider, model, account or order access.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from itertools import product
from math import isfinite

FAMILIES = ("trend", "reversal", "breakout")
WINDOWS = (5, 15, 30, 60)
THRESHOLDS = (0.0, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4)
STOPS = (0.05, 0.1, 0.15, 0.2, 0.3)
REWARDS = (1.0, 1.5, 2.0, 3.0)
MODES = ("fixed", "trailing")
# Optional filters. "any" means unused and keeps the key and label of older ideas unchanged.
FILTERS = {"time_of_day": ("any", "morning", "midday", "afternoon"),
           "overnight_jump": ("any", "with", "against"),
           "bigger_trend": ("any", "with", "against"),
           "yesterday": ("any", "calm", "wild")}
HOURS = {"any": (0, None), "morning": (0, 120), "midday": (120, 240), "afternoon": (240, None)}  # minutes after open
MIN_JUMP = 0.1  # smallest overnight jump that counts, as a fraction of unit
RULE_FIELDS = ("family", "window", "threshold", "stop", "reward_r", "mode")
_FIELDS = set(RULE_FIELDS) | {"rationale"}
_NO_SIGNAL_TAIL = 30  # the exchange close time is public in advance, so only len(bars) is used

_MONTHS = ("january|february|march|april|may|june|july|august|september|october|november|december|"
           "jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec")
_EVENTS = ("covid|covid-19|coronavirus|pandemic|lockdown|crash|crashes|crisis|bubble|election|elections|"
           "war|brexit|silicon valley bank|svb|flash crash|black monday|volmageddon|lehman|dotcom|"
           "dot-com|great recession|taper tantrum|ukraine")
_BAD_RATIONALE = re.compile("|".join((
    r"(?<!\d)(?:19|20)\d{2}(?!\d)",
    r"(?<!\w)['’]\d{2}(?!\d)",
    rf"\b(?:{_MONTHS})\b\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b",
    rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{_MONTHS})\b",
    r"\b\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}\b",
    r"\b\d{1,2}/\d{1,2}\b",
    rf"\b(?:{_EVENTS})\b",
)), re.IGNORECASE)


def _num(value, allowed, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value not in allowed:
        raise ValueError(f"{name} must be one of {list(allowed)}")
    return float(value)


def _rationale(value):
    if not isinstance(value, str):
        raise ValueError("rationale must be a string")
    text = value.strip()
    if not 30 <= len(text) <= 500:
        raise ValueError("rationale must be 30 to 500 characters")
    if _BAD_RATIONALE.search(unicodedata.normalize("NFKC", text)):
        raise ValueError("rationale must not name dates, years or known events")
    return text


def check(idea) -> dict:
    """Return a normalized copy of idea or raise ValueError."""
    if not isinstance(idea, dict) or not _FIELDS <= set(idea) <= _FIELDS | set(FILTERS):
        raise ValueError("idea must contain: " + ", ".join(sorted(_FIELDS)) + "; optional: " + ", ".join(FILTERS))
    filters = {f: idea.get(f, "any") for f in FILTERS}
    for f, value in filters.items():
        if not isinstance(value, str) or value not in FILTERS[f]:
            raise ValueError(f"{f} must be one of {list(FILTERS[f])}")
    family, mode, window = idea["family"], idea["mode"], idea["window"]
    if not isinstance(family, str) or family not in FAMILIES:
        raise ValueError(f"family must be one of {list(FAMILIES)}")
    if not isinstance(mode, str) or mode not in MODES:
        raise ValueError(f"mode must be one of {list(MODES)}")
    if isinstance(window, bool) or not isinstance(window, int) or window not in WINDOWS:
        raise ValueError(f"window must be one of {list(WINDOWS)}")
    threshold = _num(idea["threshold"], THRESHOLDS, "threshold")
    if family != "breakout" and threshold <= 0:
        raise ValueError("trend and reversal need threshold above 0")
    return {"family": family, "window": window, "threshold": threshold,
            "stop": _num(idea["stop"], STOPS, "stop"), "reward_r": _num(idea["reward_r"], REWARDS, "reward_r"),
            "mode": mode, **filters, "rationale": _rationale(idea["rationale"])}


def _used(idea) -> dict:
    return {f: idea[f] for f in FILTERS if idea.get(f, "any") != "any"}


def key(idea) -> str:
    """Hash of the rule fields only; rewording the rationale is not a new idea."""
    rule = {f: float(idea[f]) if isinstance(idea[f], (int, float)) and f != "window" else idea[f]
            for f in RULE_FIELDS} | _used(idea)
    return hashlib.sha256(json.dumps(rule, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def label(idea) -> str:
    return (f"{idea['family']}-w{idea['window']}-t{idea['threshold']:g}-s{idea['stop']:g}"
            f"-r{idea['reward_r']:g}-{idea['mode']}" + "".join(f"-{f}:{v}" for f, v in _used(idea).items()))


def sides(idea, *, unit, jump, drift, calm) -> tuple:
    """Directions the day-level filters allow. All inputs are known at the open; a None jump is unknown."""
    want = idea.get("yesterday", "any")
    if want != "any" and calm != (want == "calm"):
        return ()
    if jump is not None and abs(jump) < MIN_JUMP * unit:
        jump = 0
    out = (1, -1)
    for field, move in (("overnight_jump", jump), ("bigger_trend", drift)):
        want = idea.get(field, "any")
        if want != "any":
            side = 0 if not move else (1 if move > 0 else -1) * (1 if want == "with" else -1)
            out = tuple(s for s in out if s == side)
    return out


def signals(idea, bars, unit, allowed=(1, -1)) -> list[int]:
    """One causal -1/0/1 per bar, known at its close; zeros after the first signal and in the last 30 bars."""
    if isinstance(unit, bool) or not isinstance(unit, (int, float)) or not isfinite(unit) or unit <= 0:
        raise ValueError("unit must be a positive finite number")
    n, w = len(bars), idea["window"]
    out = [0] * n
    end = n - _NO_SIGNAL_TAIL
    opens, closes_at = HOURS[idea.get("time_of_day", "any")]
    begin = max(w, opens)
    end = end if closes_at is None else min(end, closes_at)
    if end <= begin or not allowed:
        return out
    family = idea["family"]
    t = round(idea["threshold"] * 100) * unit  # percent-scaled integers keep edge cases exact
    if family == "breakout":
        hi = max(b.high_ticks for b in bars[:w])
        lo = min(b.low_ticks for b in bars[:w])
        for i in range(begin, end):
            c = bars[i].close_ticks
            if (c - hi) * 100 > t and 1 in allowed:
                out[i] = 1
                break
            if (lo - c) * 100 > t and -1 in allowed:
                out[i] = -1
                break
        return out
    closes = [b.close_ticks for b in bars[:end]]
    if family == "trend":
        for i in range(begin, end):
            d = (closes[i] - closes[i - w]) * 100
            if d >= t and 1 in allowed:
                out[i] = 1
                break
            if d <= -t and -1 in allowed:
                out[i] = -1
                break
        return out
    t *= w
    s = sum(closes[begin - w:begin])
    for i in range(begin, end):
        d = (closes[i] * w - s) * 100
        if d >= t and -1 in allowed:
            out[i] = -1
            break
        if d <= -t and 1 in allowed:
            out[i] = 1
            break
        s += closes[i] - closes[i - w]
    return out


_RATIONALES = {
    "trend": "Moves that persist as orders are worked through the session may continue in the same direction.",
    "reversal": "Prices stretched far from their recent average often drift back as liquidity providers lean against them.",
    "breakout": "Leaving the opening range with conviction may show one side absorbing the other's orders.",
}


def catalogue() -> list[dict]:
    """The fixed starting list: 72 checked ideas."""
    cells = {"breakout": (0.0, 0.05), "trend": (0.15, 0.3), "reversal": (0.15, 0.3)}
    return [check({"family": f, "window": w, "threshold": t, "stop": s, "reward_r": r, "mode": "fixed",
                   "rationale": _RATIONALES[f]})
            for f in FAMILIES for w in (15, 30, 60) for t in cells[f] for s in (0.1, 0.2) for r in (1.5, 3.0)]


def _no_dupes(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"duplicate JSON key {k!r}")
        out[k] = v
    return out


def _nan(token):
    raise ValueError(f"JSON constant {token} is not allowed")


def merge(proposals=None, limit: int = 12) -> list[dict]:
    """Catalogue plus checked, deduplicated proposals. More than limit is an error, never truncated."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise ValueError("limit must be a non-negative integer")
    if isinstance(proposals, str):
        try:
            proposals = json.loads(proposals, object_pairs_hook=_no_dupes, parse_constant=_nan)
        except json.JSONDecodeError as exc:
            raise ValueError("proposals must be valid JSON") from exc
    if proposals is None:
        proposals = []
    if not isinstance(proposals, list):
        raise ValueError("proposals must be a list")
    if len(proposals) > limit:
        raise ValueError(f"at most {limit} proposals allowed, got {len(proposals)}")
    out = catalogue()
    seen = {key(i) for i in out}
    for p in proposals:
        idea = check(p)
        if (k := key(idea)) not in seen:
            seen.add(k)
            out.append(idea)
    return out


def neighbors(idea) -> list[dict]:
    """The same idea with one number moved one step. Used to probe a winner, never to select one."""
    out = []
    for field, values in (("window", WINDOWS), ("threshold", THRESHOLDS), ("stop", STOPS), ("reward_r", REWARDS)):
        at = values.index(idea[field])
        for value in values[max(0, at - 1):at] + values[at + 1:at + 2]:
            if field != "threshold" or value > 0 or idea["family"] == "breakout":
                out.append(check({**idea, field: value}))
    return out


def prompt(tested=(), limit: int = 12, market: str = "index and gold futures") -> str:
    """Plain-English request for at most limit ideas. A dict adds a coarse outcome per label, never numbers."""
    notes = tested if isinstance(tested, dict) else {}
    listed = "\n".join(f"- {name}" + (f" ({notes[name]})" if notes.get(name) else "")
                       for name in sorted(tested)) or "- none yet"
    return f"""You are helping design simple day-trading rules for {market}, traded one position at a time during the regular session and closed by the end of it.

Reply with a JSON array of at most {limit} ideas and nothing else. Each idea is an object with these fields:
- family: one of {list(FAMILIES)}
  trend: follow a move over the window. reversal: bet against a stretch away from the recent average. breakout: trade out of the opening range, which is the first `window` minutes.
- window: minutes, one of {list(WINDOWS)}
- threshold: how far price must move to trigger, as a fraction of unit, one of {list(THRESHOLDS)}. Trend and reversal need a threshold above 0.
- stop: distance to the stop, as a fraction of unit, one of {list(STOPS)}
- reward_r: profit target as a multiple of the stop distance, one of {list(REWARDS)}
- mode: one of {list(MODES)}
- rationale: {30} to {500} characters explaining the cause that would make the idea work.
Each idea may also use these filters. Leave one out, or use "any", to ignore it:
- time_of_day: one of {list(FILTERS["time_of_day"])}. Morning is the first 120 minutes, midday the next 120, afternoon the rest.
- overnight_jump: one of {list(FILTERS["overnight_jump"])}. Trade only with, or only against, the jump from yesterday's close to today's open. Days with a jump under {MIN_JUMP:g} of unit are skipped.
- bigger_trend: one of {list(FILTERS["bigger_trend"])}. Trade only with, or only against, the price change over the previous 20 days.
- yesterday: one of {list(FILTERS["yesterday"])}. Calm means yesterday's range was no wider than unit. Wild means it was wider.
unit is a typical daily high-low range, measured from earlier days only.

Rules:
- Costs matter. Each round trip pays the price gap, slippage and fees, so prefer fewer and larger moves.
- Prefer a different cause over a small change to a setting that already failed.
- Choose only simple rules from the values above. Do not invent other fields or values.
- Explain a cause for each idea that would hold in any period, not only in one stretch of time.
- Do not mention dates, years, months with days, or named events. Do not quote remembered prices or past performance.
- You may already know market history. Do not use it.
- Ideas are locked before any testing. Every idea counts against you, including the ones that fail.
- Results cannot be used to adjust ideas on data that is locked.

Already tested labels, do not repeat them:
{listed}
"""
