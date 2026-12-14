"""Rebuild the offline evidence. No API keys or order access."""
import argparse
import hashlib
import json
from dataclasses import asdict, replace
from pathlib import Path
from trading_research.data import DATA, source, manifest, archive_path

import pandas as pd

from trading_research.backtest import intraday
from trading_research.backtest.research import Plan, metrics, replay, validate

UNIVERSE = ("AAPL", "AMZN", "GOOGL", "META", "MSFT", "NVDA", "QQQ", "SPY")
SECTORS = ("XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY", "SPY")



def periods(plan, **changes):
    """Shift every strategy's matching periods, for the robustness rows."""
    return replace(plan, strategies={name: {k: changes.get(k, v) for k, v in spec.items()}
                                     for name, spec in plan.strategies.items()})


def build(folder, output):
    def historical(symbols):
        frame = source(folder, "history", symbols)
        return validate(frame)

    data = historical(UNIVERSE)
    sectors = historical(SECTORS)
    micro = intraday.prepare(source(folder, "bars", UNIVERSE))
    provider = manifest(folder)
    folder = output.parent / "ledgers"
    folder.mkdir(parents=True, exist_ok=True)
    # Keep the legacy report schema and settings independent of active user settings.
    plan = Plan()
    out = {"plan": asdict(plan), "provider": provider, "universe": UNIVERSE, "daily": [], "intraday": [], "stress": [], "years": [],
           "dates": {}, "hash": {}, "curves": {}, "correlations": {}}
    out["sector_universe"] = SECTORS
    out["sectors"] = []
    for rule in plan.strategies:
        stats, series, trades = replay(sectors, rule, "2022-01-01", plan)
        out["sectors"].append({"rule": rule, **stats})
        trades.to_csv(folder / f"Sectors-{rule}.csv", index=False)
    out["sectors"].append({"rule": "Sector basket", **metrics(series.basket, plan.starting_cash)})
    for name, frame in [("sectors", sectors), ("daily", data), ("intraday", micro)]:
        payload = frame.to_csv(index=False, lineterminator="\n").encode()
        out["hash"][name] = hashlib.sha256(payload).hexdigest()
        out["dates"][name] = [str(frame.date.min().date()), str(frame.date.max().date()), frame.date.nunique()]
        (folder / f"{name}.csv").write_bytes(payload)
    for label, start, end in [("Early", "2017-01-01", "2021-12-31"), ("Later", "2022-01-01", None)]:
        curves = {}
        returns = {}
        for rule in plan.strategies:
            stats, daily, trades = replay(data, rule, start, plan, end)
            trades.to_csv(folder / f"{label}-{rule}.csv", index=False)
            # Diagnostic only. This weight is known only after replay.
            weight = stats["exposure_pct"] / 100
            mixed = weight * daily.spy + (1-weight) * plan.starting_cash
            stats["spy_cash_pct"] = metrics(mixed, plan.starting_cash)["return_pct"]
            out["daily"].append({"period": label, "rule": rule, **stats})
            curves[rule] = daily.equity
            returns[rule] = daily["return"]
            if label == "Later":
                ex = replay(data[data.symbol != "NVDA"], rule, start, plan, end)[0]
                out["stress"].append({"rule": rule, "test": "Without NVDA", **ex})
                for test, variation in [("5% cap", replace(plan, cap=.05)), ("Cost 20 bp", replace(plan, bps=20)),
                                        ("One more day", replace(plan, delay=2)),
                                        ("Shorter", periods(plan, fast=45, slow=180, entry=50, exit=18)),
                                        ("Longer", periods(plan, fast=55, slow=220, entry=60, exit=22))]:
                    scenario = replay(data, rule, start, variation, end)[0]
                    out["stress"].append({"rule": rule, "test": test, **scenario})
        out["correlations"][label] = pd.DataFrame(returns).corr().round(4).to_dict()
        for col, title in [("spy", "SPY hold"), ("basket", "Equal initial basket")]:
            equity = daily[col]
            curves[title] = equity
            out["daily"].append({"period": label, "rule": title, **metrics(equity, plan.starting_cash)})
        curve = pd.DataFrame(curves)
        curve.to_csv(folder / f"{label}-equity.csv")
        yearly = curve.groupby(curve.index.year).last()
        for i, (year, row) in enumerate(yearly.iterrows()):
            out["years"].append({"year": str(year), **((row / (yearly.iloc[i-1] if i else plan.starting_cash)-1)*100).to_dict()})
        monthly = curve.groupby(curve.index.strftime("%Y-%m")).last().round(2)
        out["curves"][label] = monthly.to_dict(orient="index")
    for minutes in [5, 15]:
        for test, variant in [("Base", plan), ("Cost 20 bp", replace(plan, bps=20)),
                              ("Extra bar", replace(plan, delay=2))]:
            stats, day, trades = intraday.morning(micro, minutes, variant)
            out["intraday"].append({"bars": minutes, "test": test, **stats})
            if test == "Base":
                trades.to_csv(folder / f"morning-{minutes}.csv", index=False)
                out["curves"][str(minutes)] = day[["equity", "spy"]].rename(
                    index=lambda dt: str(dt.date())).round(2).to_dict(orient="index")
    output.write_text(json.dumps(out, indent=2, allow_nan=False), encoding="utf8")
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=DATA)
    parser.add_argument("--output", type=Path, default=archive_path())
    args = parser.parse_args()
    args.output.parent.mkdir(exist_ok=True, parents=True)
    report = build(args.folder, args.output)
    for section in ("sectors", "daily", "intraday", "stress"):
        print(pd.DataFrame(report[section]).round(3).to_string(index=False))
