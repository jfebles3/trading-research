"""Read-only gold workspace data: cached datasets and saved gold development reports.

Nothing here writes a file, opens a connection or reads equity journals, research counts, approvals,
trials or orders. Ids come from listings of what is on disk and are never joined into a path.
Times leave this module as UTC epoch seconds.

shortcut: each candle request loads and verifies the whole cached version, so a multi-year M5 set
costs a few seconds per call. Add a per-version cache keyed by data_sha256 if that becomes slow.
"""
import csv
import json
import re
from dataclasses import asdict
from datetime import UTC, datetime
from math import ceil, isfinite
from pathlib import Path

from trading_research import config
from trading_research.xauusd import feed
from trading_research.xauusd.engine import Settings
from trading_research.xauusd.market import Bar, M5, aggregate, analyze, load as load_bars

LOGS = config.ROOT / "logs"
MAX_M5 = 20_000    # newest M5 candles returned per request; start/end pages further back
MAX_SERIES = 2_000  # points kept of a provider-difference series
VERSION = re.compile(r"\d{4}-[0-9a-f]{12}")
REPORT_FILES = ("config.json", "trades.csv", "pivots.csv", "metrics.csv", "gaps.csv", "missing.csv", "monthly.csv")
TIME_FIELDS = ("first", "pull", "second", "entry_bar", "exit_bar")
TRADE_NUMBERS = ("side", "entry", "stop", "target", "ounces", "exit", "commission", "net", "r")
COLUMNS = ["time", "open", "high", "low", "close", "ticks", "spread_mean", "spread_max"]


def epoch(t):
    return int(t.timestamp())


def number(text):
    if text in ("", None):
        return None
    value = float(text)
    return value if isfinite(value) else None


def when(text):
    t = datetime.fromisoformat(text)
    if t.tzinfo is None:
        raise ValueError(f"timestamp has no UTC offset: {text!r}")
    return epoch(t)


# -- datasets -------------------------------------------------------------------------------------

def versions():
    """Every cached version under the real and synthetic roots, with ids built from directory names."""
    out = []
    for kind, root in (("real", Path(feed.REAL)), ("synthetic", Path(feed.SYNTHETIC))):
        base = root / "datasets" / "XAUUSD" / "M5"
        if not base.is_dir():
            continue
        for folder in sorted(p for p in base.iterdir() if p.is_dir()):
            vdir = folder / "versions"
            if not vdir.is_dir():
                continue
            try:
                current = feed.current(folder)
            except ValueError:
                current = None
            for v in sorted(p for p in vdir.iterdir() if p.is_dir() and VERSION.fullmatch(p.name)):
                out.append(dict(id=f"{kind}/{folder.name}/{v.name}", kind=kind, root=root, folder=folder,
                                provider=folder.name, version=v.name, current=v.name == current))
    return out


def find(key):
    match = [v for v in versions() if v["id"] == key]
    if not match:
        raise ValueError("Unknown gold dataset.")
    return match[0]


def manifest_of(v):
    """The manifest, checked against its recorded hash. Candle bytes are checked when candles load."""
    path = v["folder"] / "versions" / v["version"]
    raw = (path / "manifest.json").read_bytes()
    if feed.sha(raw) != (path / "manifest.sha256").read_text().strip():
        raise feed.CorruptCache(f"{path / 'manifest.json'} is corrupt")
    return json.loads(raw)


def listing():
    rows = []
    for v in versions():
        row = dict(id=v["id"], kind=v["kind"], provider=v["provider"], version=v["version"], current=v["current"])
        try:
            m = manifest_of(v)
            row.update(synthetic=bool(m["synthetic"]) or v["kind"] == "synthetic", imported_at=m["imported_at"],
                       coverage=m["coverage"], quality=m["quality_findings"]["dataset"],
                       price_construction=m["price_construction"], data_sha256=m["data_sha256"])
        except (OSError, ValueError, KeyError) as exc:
            row.update(synthetic=v["kind"] == "synthetic", error=str(exc))
        rows.append(row)
    return dict(datasets=rows, real=sum(1 for r in rows if not r["synthetic"] and "error" not in r),
                assumed={k: v for k, v in asdict(Settings()).items() if k in ("spread", "slip", "fee")})


def thin(series):
    """Keep the largest absolute difference of each bucket so spikes survive."""
    step = ceil(len(series) / MAX_SERIES)
    if step <= 1:
        return series
    return [max(series[i:i + step], key=lambda p: abs(p[1])) for i in range(0, len(series), step)]


def comparisons(v):
    mine = f"{v['provider']}-{v['version']}"
    out = []
    for path in sorted((v["root"] / "compare").glob("*.json")):
        if mine not in path.stem.split("__"):
            continue
        doc = json.loads(path.read_text(encoding="utf8"))
        series = thin([[when(t.replace("Z", "+00:00")), d] for t, d in doc["series"]])
        retained = {t for t, _ in series}
        closes = [[ts, a, b] for t, a, b in doc.get("closes", [])
                  if (ts := when(t.replace("Z", "+00:00"))) in retained]
        out.append({**{k: doc[k] for k in ("a", "b", "aligned", "mean", "mean_abs", "max_abs")},
                    "series": series, "series_total": len(doc["series"]), "closes": closes})
    return out


def dataset(key):
    v = find(key)
    m = manifest_of(v)
    path = v["folder"] / "versions" / v["version"]
    raw = (path / "quality.json").read_bytes()
    if feed.sha(raw) != m["quality_sha256"]:
        raise feed.CorruptCache(f"{path / 'quality.json'} is corrupt")
    return dict(id=key, kind=v["kind"], current=v["current"], synthetic=bool(m["synthetic"]) or v["kind"] == "synthetic",
                manifest=m, quality=json.loads(raw), comparisons=comparisons(v),
                assumed={k: x for k, x in asdict(Settings()).items() if k in ("spread", "slip", "fee")})


# -- candles --------------------------------------------------------------------------------------

def h4_bars(bars):
    """Four-hour bars exactly as the engine builds them: 48 consecutive M5 bars ending on a 4h boundary."""
    out = []
    for i in range(47, len(bars)):
        end = bars[i].time + M5
        if end.hour % 4 == end.minute == 0:
            four = aggregate(bars[i - 47:i + 1])
            if four:
                out.append(four)
    return out


def source(key):
    """Resolve the saved replay's exact width and boundary before computing any chart levels."""
    if key.startswith("report:"):
        folder = report_dirs().get(key[7:])
        if folder is None:
            raise ValueError("Unknown gold report.")
        cfg = json.loads((folder / "config.json").read_text(encoding="utf8"))
        csv_path = folder / "SYNTHETIC.csv"
        synthetic = "SYNTHETIC" in cfg["source"].upper()
        if csv_path.is_file() and feed.sha(csv_path.read_bytes()) == cfg["sha256"]:
            bars, _ = load_bars(csv_path)
            rows = [(b, None, None, None) for b in bars]
        else:
            linked = next((r for r in listing()["datasets"] if r.get("data_sha256") == cfg["sha256"]), None)
            if linked is None:
                raise ValueError("This report has no saved candles that match its recorded hash.")
            rows, bars = cached_rows(find(linked["id"]))
            synthetic |= linked["synthetic"]
        n = len(bars)
        if cfg["splits"] != [0, n*3//5, n*4//5, n]:
            raise ValueError("Report boundaries disagree with saved candles.")
        has_test = any(r["run"].startswith("Test /") for r in rows_of(folder / "metrics.csv"))
        limit = n if synthetic and has_test else cfg["splits"][2]
        return key[7:], synthetic, rows[:limit], bars[:limit], Settings(**cfg["settings"]).width
    v = find(key)
    rows, bars = cached_rows(v)
    synthetic = bool(manifest_of(v)["synthetic"]) or v["kind"] == "synthetic"
    limit = len(bars) if synthetic else len(bars)*4//5
    return f"{v['provider']} {v['version']}", synthetic, rows[:limit], bars[:limit], Settings().width


def cached_rows(v):
    _, candles = feed.read_version(v["folder"], v["version"])
    rows = [(c, c.ticks, c.spread_mean, c.spread_max) for c in candles]
    bars = [Bar(c.time, c.open, c.high, c.low, c.close) for c in candles]
    return rows, bars


def candles(payload):
    key = payload["id"]
    lo, hi = (feed.utc(payload[k]) if payload.get(k) else None for k in ("start", "end"))
    label, synthetic, rows, bars, width = source(key)
    events = [e for e in analyze(bars, width)[1] if e[0] == 240]
    picked = [r for r in rows if (lo is None or r[0].time >= lo) and (hi is None or r[0].time < hi)]
    total = len(picked)
    picked = picked[-MAX_M5:]
    if not picked:
        raise ValueError("No candles in that range.")
    first, last = picked[0][0].time, picked[-1][0].time
    start4 = first.replace(hour=first.hour // 4 * 4, minute=0)
    four = [b for b in h4_bars(bars) if start4 <= b.time and b.time + 48 * M5 <= last + M5]
    # The latest level of each side before the window is still the level in force at its start.
    shown = [e for e in events if e[3] <= last + M5]
    before = {k: [e for e in shown if e[1] == k and e[3] < first] for k in ("high", "low")}
    keep = [e for e in shown if e[3] >= first] + [v[-1] for v in before.values() if v]
    keep.sort(key=lambda e: (e[3], e[1]))
    return dict(id=key, label=label, synthetic=synthetic, columns=COLUMNS,
                window=dict(start=epoch(first), end=epoch(last) + 300, total=total, returned=len(picked),
                            truncated=total > len(picked)),
                m5=[[epoch(c.time), c.open, c.high, c.low, c.close, t, sm, sx] for c, t, sm, sx in picked],
                h4=[[epoch(b.time), b.open, b.high, b.low, b.close] for b in four],
                levels=[dict(type=e[1], pivot=epoch(e[2]), confirmed=epoch(e[3]), price=e[4]) for e in keep],
                level_width=width,
                aggregation="Engine market.aggregate: 48 consecutive M5 bars from a 00/04/08/12/16/20 UTC open. "
                            "A level is known only from its confirmed time.")


# -- saved development reports --------------------------------------------------------------------

def report_dirs():
    logs = Path(LOGS)
    found = [*logs.glob("gold-*"), *logs.glob("xauusd-*"), logs / "demo", *(logs / "gold" / "reports").glob("*")]
    return {p.relative_to(logs).as_posix(): p for p in sorted(found)
            if p.is_dir() and not p.is_symlink() and all((p / f).is_file() for f in REPORT_FILES)}


def rows_of(path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def report_summary(rid, folder, by_sha):
    cfg = json.loads((folder / "config.json").read_text(encoding="utf8"))
    csv_path = folder / "SYNTHETIC.csv"
    own = csv_path.is_file() and feed.sha(csv_path.read_bytes()) == cfg["sha256"]
    dataset_id = by_sha.get(cfg["sha256"])
    runs = sorted({r["run"] for r in rows_of(folder / "metrics.csv")})
    return dict(id=rid, label=cfg["source"], synthetic="SYNTHETIC" in cfg["source"].upper(), sha256=cfg["sha256"],
                saved=epoch(datetime.fromtimestamp((folder / "config.json").stat().st_mtime, UTC)),
                dataset_id=dataset_id, candles_id=f"report:{rid}" if dataset_id or own else None,
                runs=len(runs), has_test=any(r.startswith("Test /") for r in runs),
                trades=len(rows_of(folder / "trades.csv")), splits=cfg["splits"])


def reports():
    by_sha = {r["data_sha256"]: r["id"] for r in listing()["datasets"] if "data_sha256" in r}
    rows = [report_summary(rid, p, by_sha) for rid, p in report_dirs().items()]
    return dict(reports=sorted(rows, key=lambda r: r["saved"], reverse=True))


def report(key):
    folder = report_dirs().get(key)
    if folder is None:
        raise ValueError("Unknown gold report.")
    by_sha = {r["data_sha256"]: r["id"] for r in listing()["datasets"] if "data_sha256" in r}
    cfg = json.loads((folder / "config.json").read_text(encoding="utf8"))
    trades = []
    for row in rows_of(folder / "trades.csv"):
        t = {"run": row["run"], "reason": row["reason"], "ambiguous": row["ambiguous"] == "True"}
        t.update({k: number(row[k]) for k in TRADE_NUMBERS})
        t.update({k: when(row[k]) for k in TIME_FIELDS})
        trades.append(t)
    metrics = [{k: (v if k in ("source", "run") else number(v)) for k, v in row.items() if k != "source"}
               for row in rows_of(folder / "metrics.csv")]
    pivots = [dict(type=r["type"], pivot=when(r["pivot"]), confirmed=when(r["confirmed"]), price=number(r["price"]))
              for r in rows_of(folder / "pivots.csv") if r["minutes"] == "240"]
    missing = [dict(start=when(r["missing_from"]), resume=when(r["resume"]), bars=int(r["missing_bars"]))
               for r in rows_of(folder / "missing.csv")]
    summary = report_summary(key, folder, by_sha)
    # The engine writes CSV and config.json only (no JSON sidecar). Equity curves and charts live in report.html.
    return dict(summary, config=cfg, metrics=metrics, trades=trades, h4_levels=pivots, missing=missing,
                sidecar=False)


def dispatch(action, payload):
    if action == "gold-datasets":
        return listing()
    if action == "gold-dataset":
        return dataset(payload["id"])
    if action == "gold-candles":
        return candles(payload)
    if action == "gold-reports":
        return reports()
    if action == "gold-report":
        return report(payload["id"])
    raise ValueError("Unknown operation")
