"""Independent closing-price check. Never writes to the price archive."""
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from uuid import uuid4

from massive import RESTClient
from massive.exceptions import BadResponse

from trading_research import config, data
from trading_research.alpaca_history import NY


def key():
    config.load_dotenv()
    return os.environ.get("MASSIVE_API_KEY", "").strip()


def status(meta):
    if not key():
        return {"state": "API key needed"}
    if not meta.get("end"):
        return {"state": "Waiting for SIP history"}
    if meta["end"] in meta.get("massive_sessions", []):
        return {"state": "Not independent: Massive supplied this session", "session": meta["end"]}
    try:
        report = json.loads((data.DATA / "massive.json").read_text())
        if report["session"] == meta["end"] and report["revision"] == meta["refreshed"]:
            return report
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"state": "Pending"}


def client():
    return RESTClient(api_key=key(), retries=0, connect_timeout=5, read_timeout=12)


def daily_bars(day, symbols, doc):
    """Unadjusted grouped bars for one session, keyed by symbol."""
    if doc.get("adjusted") is not False or doc.get("status") not in ("OK", "DELAYED"):
        raise ValueError("Expected unadjusted daily bars")
    found = {}
    for bar in doc.get("results", []):
        symbol = bar["T"]
        if symbol not in symbols:
            continue
        date = datetime.fromtimestamp(bar["t"] / 1000, NY).date().isoformat()
        price = Decimal(str(bar["c"]))
        if date != day or symbol in found or not price.is_finite() or price <= 0:
            raise ValueError("Invalid daily close")
        found[symbol] = bar
    return found


def compare(day, closes, doc):
    prices = {s: Decimal(str(b["c"])) for s, b in daily_bars(day, closes, doc).items()}
    missing = sorted(set(closes) - prices.keys())
    differences = []
    for symbol, price in sorted(prices.items()):
        close = Decimal(str(closes[symbol]))
        if abs(price - close) > Decimal("0.01"):
            differences.append(dict(symbol=symbol, alpaca=float(close), massive=float(price)))
    state = "Incomplete" if missing else "Review" if differences else "Matched"
    return dict(state=state, total=len(closes), matched=len(prices) - len(differences),
                missing=missing, differences=differences)


def check(meta, force=False):
    previous = status(meta)
    if not meta.get("symbols") or not key():
        return previous
    if meta["end"] in meta.get("massive_sessions", []) or (not force and previous["state"] in ("Matched", "Review")):
        return previous

    day = meta["end"]
    try:
        frame = data.source(data.DATA, "history", meta["symbols"])
        closes = frame.loc[frame.date == day].set_index("symbol").close.to_dict()
        if set(closes) != set(meta["symbols"]):
            raise ValueError("Incomplete local cache")
        # The last cached session has no later splits applied in this archive.
        response = client().get_grouped_daily_aggs(day, adjusted=False, raw=True)
        result = compare(day, closes, json.loads(response.data))
    except BadResponse:
        result = dict(state="Request declined. Check API key, plan or rate limit")
    except Exception:
        # Provider exception text must never reach the desktop API or disk.
        result = dict(state="Check unavailable")
    result.update(session=day, revision=meta["refreshed"], at=datetime.now(timezone.utc).isoformat())
    temp = data.DATA / (uuid4().hex + ".tmp")
    temp.write_text(json.dumps(result, allow_nan=False))
    temp.replace(data.DATA / "massive.json")
    return result
