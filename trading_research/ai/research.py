"""AI research runs. `claude -p` on your Claude subscription proposes daily strategies, with web search for
published ideas, and the skeptic tries to break each one. A run stops after WANT Robust ideas or PASSES tries.
Robust ideas wait for approval. Proposals are data interpreted by a closed formula language.
"""
import ast
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re

from trading_research import config
from trading_research.discovery import memory
from trading_research.discovery.pipeline import (
    state as shared_state, STOP, approve, candidates, dismiss, group, identity, launch, origin, progress, remove, review, submit, trial,
)
from trading_research.ai.picks import ask
from trading_research.backtest import skeptic
from trading_research.backtest.research import BENCHMARKS, PORTFOLIO
from trading_research.strategies import daily, formula

TYPES = Path(daily.__file__).parent
BUILTINS = {"breakout", "crossover", "relative_strength"}
MODEL = "opus"  # proposals are few and judged hard, so quality beats Pro plan usage
PASSES, WANT = 25, 3  # a run stops after this many tries, or once this many Robust ideas are found
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}")
SYSTEM = """You are a quant researcher for a long-only daily stock and ETF backtester. Propose ONE new strategy
idea worth testing. Prefer ideas from published research (search the web) over invented ones, and never repeat an
idea from the research log. Signals use daily closes only and fill at the next open.

Reply with one JSON object and nothing else:
{"name":"short unique name", "type":"formula", "periods":{"days":20},
 "formula":{"buy":"close > mean(close, days)", "sell":"close < mean(close, days)"},
 "idea":"rule and rationale", "source":"paper, book or URL",
 "hypothesis":"prior weakness, mechanism, and a prediction that could fail"}
Use research memory to target a recurring failure with a different mechanism. Explain why it might work
and which check would disprove it. Do not tune to held-out outcomes. Distinguish the current universe
from pooled history. Market context uses training dates only, with prior-day SPY vs its 200-day average,
high volatility defined as 21-day annualized SPY volatility >=20%, and mean pairwise asset return correlation.
These are descriptive observations only. A parameter-only variation requires an explicit hypothesis.
Use 1-12 positive whole-number periods. Expressions support close, spy, numeric literals, period names,
+ - * /, comparisons, & and | with parenthesized comparisons, and mean/std/highest/lowest/ema/lag/change
with arguments (price expression, positive window). change is fractional return. No Python or code.
Alternatively use one of the listed existing types with its periods and omit formula."""


def state(cfg):
    return shared_state(cfg, PASSES, WANT)


def prompt(cfg, headlines=(), refused=()):
    types = {p.stem: p.read_text(encoding="utf8") for p in sorted(TYPES.glob("*.py"))
             if p.stem in BUILTINS}
    entries = memory.public(skeptic.history())
    feedback = memory.build(cfg, group(cfg), entries)
    log = [dict(name=e["name"], origin=origin(e), group=e["group"], spec=e["spec"], verdict=e["verdict"],
                failed=[r["check"] for r in e["checks"] if not r["passed"]]) for e in entries[-30:]]
    text = ("Existing strategy types (file name = type):\n" + "\n".join(f"--- {k}.py\n{v}" for k, v in types.items())
            + "\nCurrent strategies:\n" + json.dumps({k: v for k, v in cfg["strategies"].items() if k not in cfg.get("added", [])})
            + "\nResearch memory (all attempts before approval):\n" + json.dumps(feedback)
            + "\nResearch log (most recent last):\n" + json.dumps(log)
            + "\nTested on: " + ", ".join(cfg["groups"][group(cfg)])
            # Ideas known only from later years would carry hindsight into the locked years.
            + f"\nUse only research published before {cfg['study']['lockbox_start']}.")
    if headlines:
        text += ("\nRecent headlines, for context only (backtests cannot see news):\n"
                 + "\n".join(f"{h['time'][:10]} {h['headline']}" for h in headlines))
    if refused:
        text += ("\nYour earlier replies in this run were refused. Fix the problem or propose another idea:\n"
                 + "\n".join(refused))
    return text


def parse(text, cfg, *, with_hypothesis=False):
    match = re.search(r"\{.*\}", text, re.S)
    try:
        idea = json.loads(match.group()) if match else None
        name, kind, periods = idea["name"], idea["type"], idea["periods"]
        note = f"{idea['idea']} Source: {idea['source']}"
        code = idea.get("code") or ""
    except (ValueError, KeyError, TypeError):
        raise ValueError("The AI reply was not the expected JSON.") from None
    if (not isinstance(name, str) or not NAME.fullmatch(name) or name in cfg["strategies"]
            or name in (*BENCHMARKS, PORTFOLIO)):
        raise ValueError(f"The AI proposed an unusable or taken name: {name!r}.")
    if code or not isinstance(kind, str) or kind not in BUILTINS | {"formula"}:
        raise ValueError("Use a listed type or a formula. Python code is disabled.")
    if (not isinstance(periods, dict) or not 1 <= len(periods) <= 12
            or not all(re.fullmatch("[a-z][a-z0-9_]{0,30}", k) and type(v) is int and 1 <= v <= 2520
                       for k, v in periods.items()) or set(periods) & {*daily.GRADING, "formula"}):
        raise ValueError("Supply 1-12 named positive periods up to 2520.")
    spec = dict(type=kind, **periods, min_trades=10)
    if kind == "formula":
        spec["formula"] = idea.get("formula")
        used = {n.id for tree in formula.parse(spec["formula"]) for n in ast.walk(tree) if isinstance(n, ast.Name)} - formula.WINDOWS.keys()
        if not periods.keys() <= used:
            raise ValueError("Unused formula period.")
    daily.warmup(spec)
    hypothesis = idea.get("hypothesis", "")
    if not isinstance(hypothesis, str) or len(hypothesis) > 800:
        raise ValueError("Give a concise, testable hypothesis in 800 characters or fewer.")
    if with_hypothesis:
        return name, spec, note, hypothesis.strip()
    return name, spec, note


def run(cfg, ask=ask, headlines=(), refused=()):
    reply = ask(prompt(cfg, headlines, refused), SYSTEM, "WebSearch,WebFetch", MODEL)
    name, spec, note, hypothesis = parse(reply, cfg, with_hypothesis=True)
    return submit(cfg, name, spec, note, hypothesis, trial)


def hunt(cfg, ask=ask, headlines=(), stop=None):
    """Research passes until WANT Robust ideas or PASSES tries. An unusable idea moves on to the next pass;
    a failed claude call (often the plan's usage limit) ends the run."""
    found = 0
    progress["results"] = []
    for n in range(1, PASSES + 1):
        if stop and stop.is_set():
            break
        progress["step"] = f"Pass {n} of {PASSES} · {found} of {WANT} found"
        try:
            # Refusals go back to the AI, or it repeats the same reply every pass.
            result = run(cfg, ask, headlines, [r["error"] for r in progress["results"] if "error" in r])
        except ValueError as exc:
            result = dict(error=str(exc))
        progress["results"].append(result)
        found += result.get("verdict") == "Robust"
        if found >= WANT:
            break
    progress["step"] = f"Done · {found} found in {len(progress['results'])} passes"
    return progress["results"]


def start(cfg, headlines=()):
    return launch("Claude", lambda stop: hunt(cfg, headlines=headlines, stop=stop))


def headlines(client, symbols, days=3):
    start = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return client.news(",".join(s for s in symbols if s != "SPY"), 50, start)


if __name__ == "__main__":
    raise SystemExit("Equity research retired in futures-only mode.")
