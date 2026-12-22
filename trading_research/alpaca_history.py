"""Refresh the local Alpaca SIP cache with completed sessions only."""
from datetime import datetime, timedelta, timezone
import json
from zoneinfo import ZoneInfo

import exchange_calendars as xc
import pandas as pd

from trading_research import config, data
from trading_research.backtest import intraday, research
from trading_research.paper.broker import AlpacaPaper, DATA_URL

NY = ZoneInfo("America/New_York")
START = "2016-01-01"


def pages(client, path, params):
    seen = set()
    while True:
        doc = client._call("GET", DATA_URL + path, params)
        yield doc
        token = doc.get("next_page_token")
        if not token:
            break
        if token in seen:
            raise ValueError("Repeated Alpaca pagination token")
        seen.add(token)
        params = dict(params, page_token=token)


def bars(client, symbols, start, end, timeframe):
    args = dict(symbols=",".join(symbols), timeframe=timeframe, feed="sip", adjustment="raw",
                start=start, end=end, limit=10000, sort="asc")
    rows = []
    for page in pages(client, "/v2/stocks/bars", args):
        for symbol, group in page["bars"].items():
            rows.extend((r["t"], symbol, r["o"], r["h"], r["l"], r["c"], r["v"]) for r in group)
    frame = pd.DataFrame(rows, columns=["date", "symbol", "open", "high", "low", "close", "volume"])
    if set(frame.symbol) != set(symbols):
        raise ValueError("Incomplete Alpaca symbol coverage")
    frame["date"] = pd.to_datetime(frame.date, utc=True).dt.tz_convert(NY).dt.tz_localize(None)
    return frame


def normalize(frame, actions):
    """Convert raw prices and per-share cash payments into common split-adjusted units."""
    df = frame.copy()
    df["lot"] = 1.
    df["dividend"] = 0.
    seen = set()
    for group in actions:
        for kind, events in group.items():
            for event in events:
                date = pd.Timestamp(event["ex_date"])
                symbol = event["symbol"]
                if date > df.date.max() or date < df.date.min():
                    continue
                cash = kind == "cash_dividends"
                rate = event["rate"] if cash else event["new_rate"] / event["old_rate"]
                # The feed may repeat the same payment with a different ID or processing date.
                key = (kind, symbol, date, rate)
                if key in seen:
                    continue
                seen.add(key)
                match = df.symbol == symbol
                if cash:
                    df.loc[match & (df.date == date), "dividend"] += rate
                else:
                    df.loc[match & (df.date < date), "lot"] *= rate
    for col in ("open", "high", "low", "close", "dividend"):
        df[col] /= df.lot
    df["volume"] *= df.lot
    return df


def check_split_day(client, raw):
    """Reconcile one known anomalous daily high without relaxing validation."""
    mask = (raw.symbol == "NVDA") & (raw.date == "2024-06-10") & (raw.high == 195.95)
    if not mask.any():
        return []
    day = "2024-06-10"
    minutes = bars(client, ["NVDA"], day, day, "1Min").set_index("date").between_time("09:30", "15:59")
    expected = pd.date_range(day + " 09:30", periods=390, freq="min")
    if not minutes.index.equals(expected) or minutes.low.min() != raw.loc[mask, "low"].iloc[0]:
        raise ValueError("Cannot reconcile NVDA split-day prices")
    high = float(minutes.high.max())
    raw.loc[mask, "high"] = high
    return [dict(symbol="NVDA", session=day, field="high", original=195.95,
                 replacement=high, source="Alpaca SIP 390 regular-session minute bars")]


def refresh():
    config.load_dotenv()
    cfg = config.load()
    watch = cfg["limits"]["watchlist"]
    symbols = sorted(set(watch).union(*cfg["groups"].values()))
    client = AlpacaPaper()
    today = datetime.now(NY).date()
    calendar = xc.get_calendar("XNYS", start=START, end=str(today))
    dates = calendar.sessions[calendar.sessions < pd.Timestamp(today)]
    end = str(dates[-1].date())
    raw = bars(client, symbols, START, end, "1Day")
    raw["date"] = raw.date.dt.normalize()
    corrections = check_split_day(client, raw)
    args = dict(symbols=",".join(symbols), types="cash_dividend,forward_split,reverse_split",
                start=START, end=str(today + timedelta(days=90)), limit=1000)
    actions = [page["corporate_actions"] for page in pages(client, "/v1/corporate-actions", args)]
    daily = research.validate(normalize(raw, actions))
    if not pd.DatetimeIndex(daily.date.unique()).equals(dates):
        raise ValueError("Alpaca daily data does not match the NYSE session calendar.")
    morning_dates = dates[-42:]
    minute = bars(client, watch, str(morning_dates[0].date()), end, "5Min")
    minute = minute.set_index("date").between_time("09:30", "11:00").reset_index()
    intraday.prepare(minute)
    if not pd.DatetimeIndex(minute.date.dt.normalize().unique()).sort_values().equals(morning_dates):
        raise ValueError("Missing morning sessions.")
    meta = dict(provider=data.PROVIDER, corrections=corrections, start=str(dates[0].date()), end=end, symbols=symbols,
                sessions=len(dates), intraday=watch, refreshed=datetime.now(timezone.utc).isoformat())
    data.save(meta, daily.to_csv(index=False), minute.to_csv(index=False))
    return meta


if __name__ == "__main__":
    raise SystemExit("Equity imports retired in futures-only mode.")
