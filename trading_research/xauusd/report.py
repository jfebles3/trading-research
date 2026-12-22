"""Portable reports with no browser dependencies or remote scripts."""
import csv
from dataclasses import asdict
import json
from pathlib import Path
from statistics import mean

from .engine import Trade
from .market import M5


def summarize(trades, cash, months):
    curve = [cash]
    peak, dd, streak, longest = cash, 0, 0, 0
    wins, losses = [], []
    for t in trades:
        curve.append(curve[-1] + t.net)
        peak = max(peak, curve[-1])
        dd = max(dd, (peak - curve[-1]) / peak)
        streak = streak + 1 if t.net < 0 else 0
        longest = max(streak, longest)
        if t.net > 0:
            wins.append(t.r)
        elif t.net < 0:
            losses.append(t.r)
    n = len(trades)
    stats = {"Trades": n, "Win %": 100 * len(wins)/n if n else None,
             "Mean win R": mean(wins) if wins else None,
             "Mean loss R": mean(losses) if losses else None,
             "Net R/trade": mean(t.r for t in trades) if n else None,
             "Profit factor": sum(wins)/-sum(losses) if losses else None,
             "Max DD %": 100*dd, "Loss streak": longest,
             "Net USD": curve[-1] - cash}
    return dict(stats=stats, equity=curve, months=months)


def example(bars, t, levels, start, end):
    a, z = max(start, t.first-8), min(end, t.exit_bar+5)
    candles = [[b.time.isoformat()[:16], b.open, b.high, b.low, b.close]
               for b in bars[a:z]]
    markers = [[i-a, name, price] for i, name, price in (
        (t.first, "Break 1", bars[t.first].close), (t.pull, "Pullback",
         bars[t.pull].low if t.side == 1 else bars[t.pull].high),
        (t.second, "Break 2", bars[t.second].close),
        (t.entry_bar, "Entry", t.entry), (t.exit_bar, "Exit", t.exit))]
    lines = [[t.entry_bar-a, "Stop", t.stop], [t.entry_bar-a, "Target", t.target]]
    for key in ("high", "low"):
        prior = [e for e in levels if e[1] == key and e[3] <= bars[t.first].time + M5]
        if prior:
            event = prior[-1]
            index = next(i for i in range(a, t.first+1) if bars[i].time + M5 >= event[3])
            lines.append([index-a, "4h " + key, event[4]])
    return dict(bars=candles, marks=markers, lines=lines, reason=t.reason,
                direction="Long" if t.side == 1 else "Short")


def write_report(folder, label, bars, holes, events, gaps, runs):
    def save(name, columns, rows):
        with (folder / name).open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["source", *columns])
            writer.writerows((label, *row) for row in rows)

    save("missing.csv", ["missing_from", "resume", "missing_bars"], holes)
    save("pivots.csv", ["minutes", "type", "pivot", "confirmed", "price"], events)
    save("gaps.csv", ["created", "side", "lower", "upper", "filled"],
         (asdict(g).values() for g in gaps))
    levels = [e for e in events if e[0] == 240]
    results, rows, monthly = [], [], []
    for name, start, end, cfg, trades in runs:
        months = dict.fromkeys((b.time.strftime("%Y-%m") for b in bars[start:end]), 0.)
        for t in trades:
            data = asdict(t)
            for k in ("first", "pull", "second", "entry_bar", "exit_bar"):
                data[k] = bars[data[k]].time.isoformat()
            rows.append([name, *data.values()])
            months[data["exit_bar"][:7]] += t.net
        monthly.extend([name, m, v] for m, v in months.items())
        result = summarize(trades, cfg.cash, months)
        result.update(name=name, period=f"{bars[start].time.isoformat()} to "
                      f"{(bars[end-1].time + M5).isoformat()}",
                      example=example(bars, trades[0], levels, start, end) if trades else None)
        results.append(result)
    save("trades.csv", ["run", *Trade.__annotations__], rows)
    save("monthly.csv", ["run", "month", "net_usd"], monthly)
    save("metrics.csv", ["run", *results[0]["stats"]],
         ([r["name"], *r["stats"].values()] for r in results))
    html = Path(__file__).with_name("report.html").read_text(encoding="utf-8")
    html = html.replace("@SOURCE@", label).replace("@HOLES@", str(len(holes)))
    (folder / "report.html").write_text(
        html.replace("@RESULTS@", json.dumps(results, allow_nan=False)), encoding="utf-8")
