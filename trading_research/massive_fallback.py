"""Append missing completed sessions from Massive while Alpaca is unavailable.

The next successful Alpaca refresh rebuilds the whole archive, which drops these rows.
"""
from datetime import datetime, timezone
import json
import time

import exchange_calendars as xc
import pandas as pd

from trading_research import data, massive_check
from trading_research.backtest import research

PAUSE = 13  # shortcut: the free Massive plan allows 5 requests a minute, remove the pause on a paid plan


def reference(response, label):
    doc = json.loads(response.data)
    if doc.get("status") != "OK" or doc.get("next_url"):
        raise ValueError(f"Unexpected Massive {label} response")
    return doc.get("results", [])


def fill(meta, end):
    symbols = meta["symbols"]
    calendar = xc.get_calendar("XNYS", start=meta["start"], end=end)
    days = [str(d.date()) for d in calendar.sessions if str(d.date()) > meta["end"]]
    if not days:
        return meta
    client = massive_check.client()
    names = ",".join(symbols)
    if reference(client.list_stocks_splits(ticker_any_of=names, execution_date_gt=meta["end"],
                                           execution_date_lte=days[-1], limit=1000, raw=True), "split"):
        # shortcut: a split re-adjusts every earlier row, so wait for Alpaca's full rebuild instead.
        raise ValueError("A split occurred since the last Alpaca refresh. Wait for Alpaca to rebuild history.")
    time.sleep(PAUSE)
    dividends = reference(client.list_stocks_dividends(ticker_any_of=names, ex_dividend_date_gt=meta["end"],
                                                       ex_dividend_date_lte=days[-1], limit=1000, raw=True),
                          "dividend")
    rows = []
    for day in days:
        time.sleep(PAUSE)
        bars = massive_check.daily_bars(day, symbols, json.loads(
            client.get_grouped_daily_aggs(day, adjusted=False, raw=True).data))
        if bars.keys() != set(symbols):
            raise ValueError("Incomplete Massive symbol coverage")
        rows += [dict(date=day, symbol=s, open=b["o"], high=b["h"], low=b["l"], close=b["c"], volume=b["v"],
                      lot=1., dividend=0.) for s, b in bars.items()]
    new = pd.DataFrame(rows)
    new["date"] = pd.to_datetime(new.date)
    seen = set()
    for item in dividends:
        if item.get("currency") != "USD":
            raise ValueError("Non-USD dividend")
        # The same payment can appear under several IDs, as with Alpaca.
        key = (item["ticker"], item["ex_dividend_date"], item["cash_amount"])
        if key not in seen:
            seen.add(key)
            new.loc[(new.symbol == item["ticker"]) & (new.date == item["ex_dividend_date"]),
                    "dividend"] += item["cash_amount"]
    daily = research.validate(pd.concat([data.source(data.DATA, "history", symbols), new], ignore_index=True))
    if not pd.DatetimeIndex(daily.date.unique()).equals(calendar.sessions):
        raise ValueError("Massive data does not match the NYSE session calendar.")
    meta = dict(meta, end=days[-1], sessions=len(calendar.sessions),
                massive_sessions=meta.get("massive_sessions", []) + days,
                refreshed=datetime.now(timezone.utc).isoformat())
    data.save(meta, daily.to_csv(index=False), data.raw("bars.csv"))
    return meta
