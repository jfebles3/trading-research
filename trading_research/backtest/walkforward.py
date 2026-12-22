"""Walk-forward validation: choose settings on a train window, then trade them on the next unseen window.

Every replay gets prices only up to its window's last session, so later prices cannot influence it.
Each window starts flat. Sessions from protected_from on are never read. Offline: no broker or model access.
Results go to logs/walkforward/ (logs/synthetic/walkforward/ for random-walk demos).
"""
import argparse
from dataclasses import asdict, replace
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd

from trading_research import config, data
from trading_research.backtest import forward, skeptic, study
from trading_research.backtest.research import Plan, metrics, replay, validate
from trading_research.strategies import daily

LOGS = config.ROOT / "logs"
SCHEMES = ("rolling", "expanding")
REGIMES = ("Rising calm", "Rising volatile", "Falling calm", "Falling volatile", "Unknown")


def folds(dates, train, test, purge, scheme, *, warmup=0, protected_from=None):
    """Prior-only windows by session position. Test windows are consecutive and never overlap."""
    dates = pd.DatetimeIndex(sorted(set(pd.to_datetime(list(dates)))))
    if protected_from is not None:
        dates = dates[dates < pd.Timestamp(protected_from)]
    if scheme not in SCHEMES or not all(type(n) is int for n in (train, test, purge, warmup)):
        raise ValueError("Use whole-number windows and a rolling or expanding scheme.")
    if train < 1 or test < 1 or purge < 0 or warmup < 0:
        raise ValueError("Train and test need at least one session. Purge and warmup cannot be negative.")
    out = []
    while True:
        k = len(out)
        a = warmup + (k * test if scheme == "rolling" else 0)
        b = warmup + train + k * test  # first session after training
        c = b + purge  # first test session
        if c + test > len(dates):
            break
        out.append(dict(index=k, train_start=dates[a], train_end=dates[b - 1],
                        purge_start=dates[b] if purge else None, purge_end=dates[c - 1] if purge else None,
                        test_start=dates[c], test_end=dates[c + test - 1]))
    if not out:
        raise ValueError(f"{len(dates)} sessions cannot fit warmup {warmup}, train {train}, purge {purge} and test {test}.")
    return out


def score(panel, name, spec, plan, start, end):
    """One fresh replay over start..end that sees nothing after end."""
    return replay(panel[panel.date <= pd.Timestamp(end)], name, start, replace(plan, strategies={name: spec}),
                  end, fresh_signals=True)


def causal(panel, name, spec, plan, start, end, cut):
    """False when equity through `cut` changes after every later price is scaled, which exposes a lookahead signal."""
    def curve(scale):
        p = panel.copy()
        p.loc[p.date > pd.Timestamp(cut), ["open", "high", "low", "close"]] *= scale
        return score(p, name, spec, plan, start, end)[1].equity.loc[:pd.Timestamp(cut)]
    return all(curve(scale).equals(curve(1.)) for scale in (0.5, 2.))


def regime(spy, last):
    """Trend and volatility using only SPY closes up to `last`, the final session before the test window."""
    close = spy[spy.index <= last]
    vol = close.pct_change().rolling(60).std().dropna()
    if len(close) < 200 or len(vol) < 60:  # too little history for the 200-session trend or the volatility median
        return "Unknown"
    return ("Rising" if close.iloc[-1] > close.iloc[-200:].mean() else "Falling") + \
           (" volatile" if vol.iloc[-1] > vol.median() else " calm")


def finite(x):
    return None if x is None or not math.isfinite(x) else float(x)


def digest(*parts):
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def run(panel, name, spec, plan, *, train, test, purge, scheme, protected_from, synthetic, label, group):
    panel = validate(panel[pd.to_datetime(panel.date) < pd.Timestamp(protected_from)])  # nothing later is ever read
    dates = panel.date.drop_duplicates().reset_index(drop=True)
    daily.warmup(spec)  # the chosen settings must be valid
    combos = [c for c in skeptic.grid(spec) if skeptic.valid(c)]
    warmup = max(daily.warmup(c) for c in combos) + plan.delay  # one start for every variant
    axes = [k for k in daily.periods(spec) if k != "formula"]
    spy = panel[panel.symbol == "SPY"].set_index("date").close
    rows = []
    for f in folds(dates, train, test, purge, scheme, warmup=warmup):
        scores = [finite(score(panel, name, c, plan, f["train_start"], f["train_end"])[0]["sharpe"]) for c in combos]
        best = 0  # the first setting wins ties. None is never selectable, so the base setting stays only when all are None.
        for i, s in enumerate(scores):
            if s is not None and (scores[best] is None or s > scores[best]):
                best = i
        stats, curve, trades = score(panel, name, combos[best], plan, f["test_start"], f["test_end"])
        rows.append(dict(
            index=f["index"], **{k: str(f[k].date()) if f[k] is not None else None for k in list(f)[1:]},
            chosen={k: combos[best][k] for k in axes}, is_sharpe=scores[best],
            chosen_reason="best finite in-sample Sharpe" if scores[best] is not None
            else "no finite in-sample Sharpe, base setting kept", oos_sharpe=finite(stats["sharpe"]),
            oos_benchmark_sharpe=finite(metrics(curve.spy, plan.starting_cash)["sharpe"]),
            oos_return_pct=finite(stats["return_pct"]), trades=forward.independent(trades),
            regime=regime(spy, f["purge_end"] or f["train_end"]),
            sweep=[dict(settings={k: c[k] for k in axes}, sharpe=s) for c, s in zip(combos, scores)]))
    mean = lambda xs: float(np.mean(xs)) if xs else None
    both = [r for r in rows if r["is_sharpe"] is not None and r["oos_sharpe"] is not None]  # folds with both scores
    ins, oos = (mean([r[k] for r in both]) for k in ("is_sharpe", "oos_sharpe"))
    regimes = [dict(regime=g, folds=len(rs), sessions=test * len(rs), oos_sharpe_mean=mean(
        [r["oos_sharpe"] for r in rs if r["oos_sharpe"] is not None]))
        for g in REGIMES if (rs := [r for r in rows if r["regime"] == g])]
    used = panel[panel.date <= pd.Timestamp(rows[-1]["test_end"])]
    window = dict(train=train, test=test, purge=purge, warmup=warmup)
    costs = dict(bps=plan.bps, delay=plan.delay)
    fingerprint = dict(
        inputs=digest(used.to_csv(index=False, lineterminator="\n")),
        engine=digest(study.engine_hash({name: spec}), Path(__file__).read_text(encoding="utf8"),
                      Path(skeptic.__file__).read_text(encoding="utf8"), Path(forward.__file__).read_text(encoding="utf8")),
        config=digest(json.dumps(dict(window=window, costs=costs, spec=spec, scheme=scheme, group=group,
                                      protected_from=protected_from,
                                      plan={k: v for k, v in asdict(plan).items() if k != "strategies"}), sort_keys=True)))
    now = datetime.now(timezone.utc)
    slug = re.sub("[^a-z0-9]+", "-", name.lower()).strip("-") or "strategy"
    return dict(id=f"{now:%Y%m%dT%H%M%SZ}-{slug}-{digest(*fingerprint.values())[:8]}", created_utc=now.isoformat(),
                synthetic=synthetic, label=label, strategy=name, spec=spec, group=group, scheme=scheme, window=window,
                costs=costs, protected_from=protected_from, fingerprint=fingerprint, axes=axes, folds=rows,
                efficiency=oos / ins if ins and ins > 0 else None, efficiency_folds=len(both), regimes=regimes)


def folder(synthetic, root=None):
    return Path(root or LOGS) / ("synthetic/walkforward" if synthetic else "walkforward")


def save(result, root=None):
    """Write once, atomically. Strict JSON, so a NaN fails here instead of in the browser."""
    if type(result["synthetic"]) is not bool or not re.fullmatch(r"[A-Za-z0-9-]+", result["id"]):
        raise ValueError("Invalid walk-forward ID or origin.")
    target = folder(result["synthetic"], root)
    path = target / (result["id"] + ".json")
    text = json.dumps(result, indent=2, allow_nan=False)
    target.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile("w", encoding="utf8", dir=target, suffix=".tmp", delete=False) as f:
            tmp = f.name
            f.write(text)
        os.link(tmp, path)  # fails if the name exists, so a concurrent save cannot overwrite
    except FileExistsError:
        raise ValueError(f"Walk-forward run {result['id']} is already saved.") from None
    finally:
        if tmp:
            Path(tmp).unlink(missing_ok=True)
    return path


def files(root=None):
    return [p for s in (False, True) for p in sorted(folder(s, root).glob("*.json"))]


def load(key, root=None):
    """A saved result. The id is matched against the listed files, never joined into a path."""
    match = [p for p in files(root) if p.stem == key]
    if len(match) != 1:
        raise ValueError("Unknown walk-forward run. Expected exactly one matching file.")
    return _read(match[0], match[0].parent == folder(True, root))


def _read(path, synthetic):
    result = json.loads(path.read_text(encoding="utf8"))
    if not isinstance(result, dict) or result.get("synthetic") is not synthetic or result.get("id") != path.stem:
        raise ValueError("Walk-forward ID or origin disagrees with its location.")
    return result


def read(synthetic, root=None):
    """Readable saved results, newest first, and how many files were skipped as corrupt."""
    rows, bad = [], 0
    for p in folder(synthetic, root).glob("*.json"):
        try:
            if (folder(not synthetic, root) / p.name).exists():
                raise ValueError("Ambiguous walk-forward ID.")
            r = _read(p, synthetic)
            [r[k] for k in ("id", "created_utc", "synthetic", "label", "strategy", "scheme", "folds", "efficiency", "spec")]  # required keys
            rows.append(r)
        except (OSError, ValueError, KeyError, TypeError):
            bad += 1
    return sorted(rows, key=lambda r: r["created_utc"], reverse=True), bad


def scan(root=None):
    """Real runs, then synthetic ones, newest first, and the number of corrupt files skipped."""
    out, bad = [], 0
    for synthetic in (False, True):
        rows, n = read(synthetic, root)
        bad += n
        out += [dict(id=r["id"], created_utc=r["created_utc"], synthetic=r["synthetic"], label=r["label"],
                     strategy=r["strategy"], scheme=r["scheme"], folds=len(r["folds"]), efficiency=r["efficiency"])
                for r in rows]
    return out, bad


def runs(root=None):
    return scan(root)[0]


def tried(root=None):
    """Settings every real run swept, as study.setting strings. Synthetic runs never count toward multiple testing."""
    return {study.setting({**r["spec"], **p["settings"]}) for r in read(False, root)[0]
            for p in [dict(settings={})] + [p for f in r["folds"] for p in f["sweep"]]}


def development_panel(folder, symbols, protected_from):
    """Require a separately prepared development cache before opening its price member."""
    end = data.manifest(folder).get("end")
    cutoff = pd.Timestamp(protected_from)
    if not end or not pd.Timestamp(end) < cutoff:
        raise ValueError("Supply an isolated cache ending before the protected period.")
    raw = data.source(folder, "history", symbols)
    if not (raw.date < cutoff).all():
        raise ValueError("Cache dates contradict the development manifest.")
    return validate(raw[raw.date >= raw.groupby("symbol").date.min().max()])


def synthetic_panel(seed=7):
    """Random-walk SPY and three fake tickers ending before 2023, so no real price is involved."""
    dates = pd.bdate_range("2012-01-02", "2022-12-30")
    rng = np.random.default_rng(seed)
    rows = []
    for symbol in ("SPY", "SYNA", "SYNB", "SYNC"):
        close = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, len(dates))))
        for d, o, c in zip(dates, np.r_[close[0], close[:-1]], close):
            rows.append(dict(date=d, symbol=symbol, open=o, high=max(o, c) * 1.005, low=min(o, c) * 0.995,
                             close=c, volume=1000))
    return validate(pd.DataFrame(rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("strategy", nargs="?", help="a name from config.toml [strategies]")
    parser.add_argument("--synthetic", action="store_true", help="save a demo run on seeded random-walk prices")
    parser.add_argument("--development-cache", type=Path, help="isolated development-only cache folder")
    parser.add_argument("--scheme", choices=SCHEMES, default="rolling")
    parser.add_argument("--train", type=int, default=756)
    parser.add_argument("--test", type=int, default=126)
    parser.add_argument("--purge", type=int, default=5)
    a = parser.parse_args()
    window = dict(train=a.train, test=a.test, purge=a.purge, scheme=a.scheme)
    if a.synthetic:
        spec = dict(type="crossover", fast=20, slow=60)
        result = run(synthetic_panel(), "Crossover", spec, Plan(strategies={"Crossover": spec}),
                     protected_from="2023-01-01", synthetic=True, label="Synthetic random walk, seed 7",
                     group="Synthetic", **window)
    elif a.strategy:
        cfg = config.load()
        group = cfg["study"]["default_group"]
        plan = study.study_plan(cfg, cfg["study"]["default_risk"])
        if not a.development_cache:
            parser.error("Real strategies require --development-cache with no protected dates.")
        panel = development_panel(a.development_cache, cfg["groups"][group], cfg["study"]["holdout_start"])
        result = run(panel, a.strategy, cfg["strategies"][a.strategy], plan,
                     protected_from=cfg["study"]["holdout_start"], synthetic=False, label=f"Real prices, {group}",
                     group=group, **window)
    else:
        parser.error("name a strategy or pass --synthetic")
    print(save(result))
    print(f"{len(result['folds'])} folds, efficiency {result['efficiency']}")
