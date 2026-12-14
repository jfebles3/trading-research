"""Daily strategy registry. A strategy type is a module in this folder named after `type` in config.toml,
with warmup(**periods) and signals(close, spy, **periods) returning buy and sell masks at the close."""
from importlib import import_module
from pathlib import Path
import re

GRADING = ("type", "control", "min_trades")  # trial settings, not signal periods


def module(spec):
    kind = spec.get("type") if isinstance(spec, dict) else None
    if not (isinstance(kind, str) and re.fullmatch("[a-z][a-z0-9_]*", kind)
            and (Path(__file__).parent / f"{kind}.py").exists()):
        raise ValueError(f"Unknown strategy type {kind!r}. Expected a file in trading_research/strategies/.")
    found = import_module(f"trading_research.strategies.{kind}")
    if not (callable(getattr(found, "warmup", None)) and callable(getattr(found, "signals", None))):
        raise ValueError(f"Strategy type {kind!r} needs warmup() and signals().")
    return found


def periods(spec):
    return {k: v for k, v in spec.items() if k not in GRADING}


def warmup(spec):
    values = periods(spec)
    if not all(type(v) is int and v >= 1 for v in values.values()):
        raise ValueError(f"{spec.get('type')} periods must be positive whole numbers")
    try:
        return module(spec).warmup(**values)
    except TypeError as exc:  # missing or unknown setting names in config.toml
        raise ValueError(f"Check the {spec['type']} settings: {exc}") from None


def signals(close, spec):
    """Event masks at the close. SPY supplies the benchmark only."""
    return module(spec).signals(close.drop(columns="SPY"), close.SPY, **periods(spec))
