"""Finite, deterministic daily formula experiments using the shared equity validator.

Library v2 keeps every v1 signal (and so its id) and adds documented inputs, availability, parameter limits,
a replayable deterministic control and a lifetime search budget per family.
"""
from datetime import datetime, timezone
import json

from trading_research import data
from trading_research.backtest import skeptic, study
from trading_research.discovery import memory, pipeline
from trading_research.strategies import daily

VERSION = 2
MAX_BATCH = 3
MAX_SETTINGS = 75
AVAILABILITY = ("Daily close of a completed session. A signal formed at that close fills at the next session's "
                "open plus any extra delay. Formulas read only the current and earlier rows.")
# Refusals from pipeline.review/_evaluate that mean the signal was already known, not that a run failed.
REFUSED = ("Already tested", "Strategy already", "This strategy already", "Strategy name is already")
# Budget: twice the settings the family's two planned spans sweep (10, 30, 10), so a retune has room. Every
# distinct setting backtested in the group, passed or not, spends it. Raising a limit is a decision, not a retry.
FAMILIES = {
    "Relative momentum": dict(
        buy="change(close, span) > change(spy, span)", sell="change(close, span) < 0",
        hypothesis="Exiting only on absolute weakness could reduce turnover and improve the cost check.",
        inputs=("close", "spy"), limits=dict(span=(21, 252)), budget=20,
        control=dict(kind="Absolute momentum", seed=None,
                     description="Use the same span and exit. Enter on positive momentum without comparing to SPY.",
                     buy="change(close, span) > 0", sell="change(close, span) < 0")),
    "Trend pullback": dict(
        buy="(close > mean(close, span)) & (close < mean(close, fast))",
        sell="(close > mean(close, fast)) | (close < mean(close, span))", fixed=dict(fast=5),
        hypothesis="Buying a dip in a rising trend could retain its advantage after an extra day of delay.",
        inputs=("close",), limits=dict(span=(21, 252), fast=(2, 21)), budget=60,
        control=dict(kind="Trend only", seed=None,
                     description="Use the slow trend alone for entry and exit, without the pullback filter.",
                     buy="close > mean(close, span)", sell="close < mean(close, span)")),
    "Volatility filter": dict(
        buy="(close > mean(close, span)) & (std(change(close, 1), 21) < 0.015)",
        sell="(close < mean(close, span)) | (std(change(close, 1), 21) > 0.025)",
        hypothesis="Avoiding high realized volatility could prevent a conservative drawdown pause.",
        inputs=("close",), limits=dict(span=(21, 252)), budget=20,
        control=dict(kind="Unfiltered trend", seed=None,
                     description="Keep the same span and remove both volatility thresholds.",
                     buy="close > mean(close, span)", sell="close < mean(close, span)")),
}


def check_limits(family, spec):
    """Refuse a spec, or any setting its sweep would test, outside the family's period limits."""
    limits = FAMILIES[family]["limits"]
    for setting in skeptic.grid(spec):
        for key in (k for k in daily.periods(setting) if k != "formula"):
            low, high = limits.get(key, (1, 0))  # an unlisted period has no permitted range
            if not low <= setting[key] <= high:
                raise ValueError(f"{family}: {key}={setting[key]} is outside the permitted {low} to {high}.")


def setting_ids(spec):
    """The settings the sweep backtests. Matches the `settings` the skeptic journals."""
    return sorted({study.setting(c) for c in skeptic.grid(spec) if skeptic.valid(c)})


def library():
    for span in (63, 126):
        for family, meta in FAMILIES.items():
            spec = dict(type="formula", min_trades=10, span=span, formula=dict(buy=meta["buy"], sell=meta["sell"]))
            spec.update(meta.get("fixed", {}))
            daily.warmup(spec)
            check_limits(family, spec)
            control = meta["control"]
            baseline = dict(type="formula", span=span, min_trades=spec["min_trades"],
                            formula={side: control[side] for side in ("buy", "sell")})
            daily.warmup(baseline)
            yield dict(id=pipeline.identity(spec), name=f"{family} {span}d", spec=spec, family=family,
                       version=VERSION, hypothesis=meta["hypothesis"], inputs=list(meta["inputs"]),
                       availability=AVAILABILITY, limits={k: list(v) for k, v in meta["limits"].items()},
                       control=dict(control, spec=baseline), settings=len(setting_ids(spec)))


def _ledger_path():
    return skeptic.LOG.with_name("library-attempts.jsonl")


def _ledger(group):
    path = _ledger_path()
    rows = ([json.loads(line) for line in path.read_text(encoding="utf8").splitlines() if line.strip()]
            if path.exists() else [])
    return [r for r in rows if r["group"] == group]


def _record(cfg, item, exc):
    """Journal a batch attempt that produced no sweep, so it still spends budget (or shows as a repeat)."""
    path = _ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    row = dict(time=datetime.now(timezone.utc).isoformat(), group=pipeline.group(cfg), family=item["family"],
               name=item["name"], status="Duplicate" if str(exc).startswith(REFUSED) else "Errored",
               message=str(exc), settings=setting_ids(item["spec"]))
    with path.open("a", encoding="utf8") as f:
        f.write(json.dumps(row) + "\n")


def _states(cfg, history):
    """Per family: every setting tried, oldest first, and the set that has spent budget."""
    group = pipeline.group(cfg)
    shapes = {memory.structure(item["spec"]): item["family"] for item in library()}
    events = [(e.get("time", ""), e["name"], e["verdict"], e["settings"], shapes[memory.structure(e["spec"])])
              for e in memory.public(history) if e["group"] == group and memory.structure(e["spec"]) in shapes]
    events += [(r["time"], r["name"], r["status"], r["settings"], r["family"]) for r in _ledger(group)]
    states = {f: dict(tried=[], seen=set(), charged=set()) for f in FAMILIES}
    for time, name, verdict, settings, family in sorted(events, key=lambda e: e[0]):
        state = states[family]
        for s in settings:
            try:
                params = {k: v for k, v in json.loads(s).items() if k not in ("type", "formula")}
            except (ValueError, AttributeError):  # a journal row this version cannot place on the map
                params = {}
            if verdict == "Duplicate" or (verdict != "Errored" and s in state["seen"]):
                status = "duplicate"  # a repeat spends nothing
            else:
                status = "passed" if verdict == "Robust" else "failed"
                state["charged"].add(s)
                if verdict != "Errored":  # a later clean run of an errored setting is not a repeat
                    state["seen"].add(s)
            state["tried"].append(dict(params=params, status=status, attempt=name, time=time,
                                       verdict={"Errored": "Error", "Duplicate": "Refused"}.get(verdict, verdict)))
    return states


def _present(cfg):
    """Series the group's price panel supplies. daily.signals needs SPY as the benchmark column."""
    symbols = cfg["groups"][pipeline.group(cfg)]
    return ({"close"} if any(s != "SPY" for s in symbols) else set()) | ({"spy"} if "SPY" in symbols else set())


def catalog(cfg, history):
    group = pipeline.group(cfg)
    known = {pipeline.identity(e["spec"]) for e in memory.public(history) if e["group"] == group}
    known.update(pipeline.identity(s) for s in cfg["strategies"].values())
    states, present, out = _states(cfg, history), _present(cfg), []
    for item in library():
        state, limit = states[item["family"]], FAMILIES[item["family"]]["budget"]
        missing = [i for i in item["inputs"] if i not in present]
        out.append(dict(item, tested=item["id"] in known or item["name"] in cfg["strategies"],
                        available=not missing, missing=missing,
                        budget=dict(limit=limit, used=len(state["charged"]),
                                    remaining=max(0, limit - len(state["charged"]))),
                        new_settings=len(set(setting_ids(item["spec"])) - state["charged"]),
                        tried=state["tried"]))
    return out


def select(cfg, ids):
    if not isinstance(ids, list) or not 1 <= len(ids) <= MAX_BATCH or not all(isinstance(i, str) for i in ids):
        raise ValueError(f"Choose one to {MAX_BATCH} local experiments.")
    history = skeptic.history()
    available = {i["id"]: i for i in catalog(cfg, history) if not i["tested"]}
    if len(set(ids)) != len(ids) or any(i not in available for i in ids):
        raise ValueError("Unknown, duplicate or already tested experiment. Refresh the catalog.")
    jobs = [available[i] for i in ids]
    for item in jobs:
        if item["missing"]:
            raise ValueError(f"{item['name']} needs {', '.join(item['missing'])}, "
                             "which this group's prices do not provide.")
    if sum(item["settings"] for item in jobs) > MAX_SETTINGS:
        raise ValueError("Reduce the number of sweep settings.")
    _check_budget(cfg, jobs, history)
    if not data.available(cfg["groups"][pipeline.group(cfg)]):
        raise ValueError("Refresh the local Alpaca cache for this group first.")
    return jobs


def _check_budget(cfg, jobs, history):
    states = _states(cfg, history)
    for family in {item["family"] for item in jobs}:
        mine = [item for item in jobs if item["family"] == family]
        charged = states[family]["charged"]
        limit = FAMILIES[family]["budget"]
        remaining = max(0, limit - len(charged))
        new = {s for item in mine for s in setting_ids(item["spec"])} - charged
        if len(new) > remaining:
            raise ValueError(f"{family} has {remaining} of {limit} "
                             f"search settings left and this batch needs {len(new)}.")


def batch(cfg, jobs, stop):
    progress = pipeline.progress
    for index, item in enumerate(jobs, 1):
        if stop.is_set():
            break
        progress["step"] = f"{index} of {len(jobs)} · {item['name']}"
        attempted = False

        def evaluate(*args):
            nonlocal attempted
            # Another process can spend settings after selection. Recheck and journal
            # evaluator failures while pipeline.submit still holds its process lock.
            _check_budget(cfg, [item], skeptic.history())
            attempted = True
            try:
                return pipeline.trial(*args, origin="Local quant")
            except Exception as exc:
                _record(cfg, item, exc)
                raise

        try:
            result = pipeline.submit(cfg, item["name"], item["spec"], f"Daily formula library v{VERSION}.",
                                     item["hypothesis"], evaluate)
        except ValueError as exc:
            result = dict(name=item["name"], error=str(exc))
            if not attempted and str(exc).startswith(REFUSED):
                _record(cfg, item, exc)
        progress["results"].append(result)
    progress["step"] = f"Finished {len(progress['results'])} of {len(jobs)} local experiments."


def start(cfg, ids):
    jobs = select(cfg, ids)
    pipeline.launch("Local quant", lambda stop: batch(cfg, jobs, stop))
