"""Read local snapshots only. Keep private market data outside version control."""
import json
import re

import pandas as pd

from trading_research.config import ROOT

DATA = ROOT / "logs" / "history"


def source(folder, suffix, universe):
    frames = []
    for symbol in universe:
        if not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", symbol) or suffix not in ("history", "bars"):
            raise ValueError("Invalid snapshot name")
        doc = json.loads((folder / f"{symbol}-{suffix}.json").read_bytes())["chart"]["result"][0]
        if doc["meta"]["symbol"] != symbol:
            raise ValueError("Unexpected instrument")
        stamps = pd.to_datetime(doc["timestamp"], utc=True, unit="s").tz_convert("America/New_York").tz_localize(None)
        df = pd.DataFrame(doc["indicators"]["quote"][0])
        df["symbol"] = symbol
        df["date"] = stamps
        if suffix == "history":
            df["date"] = stamps.normalize()
            splits = doc.get("events", {}).get("splits", {}).values()
            df["lot"] = 1.
            for event in splits:
                ex = pd.Timestamp(event["date"], unit="s", tz="UTC").tz_convert("America/New_York")
                df.loc[df.date < ex.tz_localize(None).normalize(), "lot"] *= event["numerator"] / event["denominator"]
            events = doc.get("events", {}).get("dividends", {}).values()
            dividends = {pd.Timestamp(e["date"], unit="s", tz="UTC").tz_convert("America/New_York").date():
                         e["amount"] for e in events}
            df["dividend"] = [dividends.get(d, 0.) for d in stamps.date]
        frames.append(df)
    return pd.concat(frames, ignore_index=True)
