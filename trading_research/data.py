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
        if meta.get("price_source") in (PROVIDER, CSV):
            yield path.parent


def archive_path():
    return DATA / "audit" / "results.json"
