"""Read the local consolidated Alpaca cache without network or account access."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

import pandas as pd

from trading_research.config import ROOT

DATA = ROOT / "logs" / "alpaca"
PROVIDER = "Alpaca SIP"
CSV = "Imported CSV"


def cache_path(folder):
    return Path(folder) / "prices.zip"


def manifest(folder=None):
    path = cache_path(DATA if folder is None else folder)
    if not path.exists():
        return {}
    with ZipFile(path) as archive:
        meta = json.loads(archive.read("manifest.json"))
    if meta.get("provider") != PROVIDER:
        raise ValueError("Unexpected market data provider")
    return meta


def save(meta, history, bars):
    """Replace the cache atomically so a failed write leaves the previous archive intact."""
    DATA.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=DATA) as temp:
        path = cache_path(temp)
        with ZipFile(path, "w", compression=ZIP_DEFLATED) as out:
            out.writestr("manifest.json", json.dumps(meta))
            out.writestr("history.csv", history)
            out.writestr("bars.csv", bars)
        path.replace(cache_path(DATA))


def raw(name):
    with ZipFile(cache_path(DATA)) as archive:
        return archive.read(name).decode()


def available(symbols, suffix="history"):
    return set(symbols).issubset(manifest().get("symbols" if suffix == "history" else "intraday", []))


def source(folder, suffix, universe):
    if suffix not in ("history", "bars") or not manifest(folder):
        raise ValueError("Refresh the Alpaca cache first.")
    with ZipFile(cache_path(folder)) as archive, archive.open(suffix + ".csv") as stream:
        df = pd.read_csv(stream, parse_dates=["date"], float_precision="round_trip")
    if not set(universe).issubset(df.symbol):
        raise ValueError("Missing symbols in the Alpaca cache")
    return df.loc[df.symbol.isin(universe)].copy()


def sourced_runs(root):
    """Leave pre-migration runs on disk, outside the current research workspace."""
    for path in sorted(root.glob("*/settings.json"), reverse=True):
        if path.parent.is_symlink():
            continue
        meta = json.loads(path.read_text(encoding="utf8"))
        if meta.get("environment", "research") == "research" and (
                meta.get("price_source") == PROVIDER or
                (meta.get("price_source") == CSV and csv_origin(meta.get("csv_origin")))):
            yield path.parent


def csv_origin(value):
    """User attribution only. A provider name cannot authenticate the underlying prices."""
    return value.strip() if isinstance(value, str) and 0 < len(value.strip()) <= 120 else ""


def update_csv_trial(key, source, origin):
    """Keep provenance beside the trial journal without changing the frozen replay engine."""
    from trading_research.backtest import forward
    origin = csv_origin(origin)
    if not origin:
        raise ValueError("Identify the market data provider before updating a trial. Test data is excluded.")
    outcome = forward.evaluate(key, source)
    record = dict(trial=key, provider=origin, end=outcome["end"], digest=outcome["digest"])
    try:
        with forward.DB.with_suffix(".sources.jsonl").open("a", encoding="utf8") as journal:
            journal.write(json.dumps(record) + "\n")
    except OSError as exc:
        raise OSError("Trial updated, but the CSV source log could not be written. Check disk access.") from exc


def save_comparison(result, root, cached, origin=""):
    from trading_research.backtest import study
    origin = "" if cached else csv_origin(origin)
    research = cached or bool(origin)
    result[0].update(environment="research" if research else "development",
                     price_source=PROVIDER if cached else CSV, csv_origin=origin,
                     cache=manifest() if cached else None)
    return study.save_run(result, root if research else root / "development")


def archive_path():
    return DATA / "audit" / "results.json"
