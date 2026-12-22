"""Settings from config.toml and provider keys from .env."""
import os
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADDED = ROOT / "logs" / "ai-strategies.json"  # legacy import, registry uses the .sqlite3 sibling


def load(path=ROOT / "config.toml"):
    """Read config.toml and check the values, so a typo fails with a clear message instead of odd behavior."""
    with path.open("rb") as f:
        cfg = tomllib.load(f)
    try:
        limits = cfg["limits"]
        watchlist = limits["watchlist"]
        if (not isinstance(watchlist, list) or not watchlist or
                not all(isinstance(s, str) and re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", s.strip().upper())
                        for s in watchlist)):
            raise ValueError('watchlist must be a non-empty list of tickers, like ["AAPL", "SPY"]')
        limits["watchlist"] = [s.strip().upper() for s in watchlist]
        for key in ("max_position_pct", "daily_loss_limit_pct"):
            if type(limits[key]) not in (int, float) or not 0 < limits[key] <= 1:
                raise ValueError(f"{key} must be between 0 and 1 (0.10 means 10%)")
        if type(limits["max_orders_per_run"]) is not int or limits["max_orders_per_run"] < 1:
            raise ValueError("max_orders_per_run must be a whole number of at least 1")
        study = cfg.get("study")  # the agent reads a config with [limits] only
        if study and (study["default_group"] not in cfg["groups"]
                      or not set(study["hindsight_groups"]) <= set(cfg["groups"])):
            raise ValueError("[study] default_group and hindsight_groups must name [groups] entries")
        if study and not study["holdout_start"] < study["lockbox_start"]:
            raise ValueError("[study] lockbox_start must come after holdout_start")
        pairs = study.get("other_group", {}) if study else {}
        if pairs and not set(pairs) | set(pairs.values()) <= set(cfg["groups"]):
            raise ValueError("[study] other_group must name [groups] entries")
        if study and research_group(cfg) not in cfg["groups"]:
            raise ValueError("[research] group must name a [groups] entry")
        if "strategies" in cfg:
            from trading_research.discovery.registry import approved
            added = approved()
            if set(added) & set(cfg["strategies"]):
                raise ValueError("an approved research strategy has the same name as one in [strategies]")
            cfg["strategies"].update(added)
            cfg["added"] = list(added)
    except KeyError as e:
        raise ValueError(f"{path.name} is missing {e}") from None
    except ValueError as e:
        raise ValueError(f"{path.name}: {e}") from None
    return cfg


def research_group(cfg):
    legacy = cfg.get("ai", {}).get("research_group", cfg["study"]["default_group"])
    return cfg.get("research", {}).get("group", legacy)


def load_dotenv(path=ROOT / ".env"):
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def save_env(values, path=ROOT / ".env"):
    """Set keys in .env (creating it if needed), keeping every other line, and in this process."""
    if any("\n" in x or "\r" in x for x in values.values()):
        raise ValueError("keys must each be a single line")
    lines = path.read_text().splitlines() if path.exists() else []
    todo = dict(values)
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if "=" in line and not line.lstrip().startswith("#") and key in todo:
            lines[i] = f"{key}={todo.pop(key)}"
    lines += [f"{k}={v}" for k, v in todo.items()]
    path.write_text("\n".join(lines) + "\n")
    os.environ.update(values)
