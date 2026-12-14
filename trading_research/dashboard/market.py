"""Chart-only IEX stream. No orders, credential forwarding or writes to the research cache."""
from datetime import datetime, timedelta
from functools import lru_cache
import json
import re
import threading
import time
import urllib.parse

import exchange_calendars as xc
from websockets.sync.client import connect

from trading_research import config, data
from trading_research.alpaca_history import NY, pages
from trading_research.paper.broker import PAPER_URL, AlpacaPaper, NotFound

STREAM = "wss://stream.data.alpaca.markets/v2/iex"
# The chart list lives here, not in config.toml, so editing it never changes research groups or order guardrails.
CHARTS = config.ROOT / "logs" / "chart-symbols.json"


def limit():
    value = config.load().get("market", {}).get("stream_limit")
    if type(value) is not int or value < 1:
        raise ValueError("config.toml: market.stream_limit must be a whole number of at least 1")
    return value


def symbols():
    """Saved chart list. Seeded once from the watchlist and the Backtesting page's default group, so it leaves room."""
    if CHARTS.exists():
        return json.loads(CHARTS.read_text(encoding="utf8"))
    cfg = config.load()
    seed = cfg["limits"]["watchlist"] + cfg["groups"][cfg["study"]["default_group"]]
    return list(dict.fromkeys(seed))[:limit()]


def lists():
    return dict(symbols=symbols(), limit=limit())


def edit(symbol, add):
    symbol = symbol.strip().upper()
    names = symbols()
    if add:
        if not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", symbol):
            raise ValueError("Type a ticker like AMD.")
        if symbol in names:
            raise ValueError(f"{symbol} is already listed.")
        if len(names) >= limit():
            raise ValueError(f"The IEX feed allows {limit()} symbols (market.stream_limit). Remove one first.")
        try:
            asset = client()._call("GET", f"{PAPER_URL}/v2/assets/{urllib.parse.quote(symbol)}")
        except NotFound:
            raise ValueError(f"Alpaca has no ticker {symbol}.") from None
        if asset.get("status") != "active" or asset.get("class") != "us_equity":
            raise ValueError(f"{symbol} is not an active US stock or ETF.")
        names.append(symbol)
    elif symbol not in names:
        raise ValueError(f"{symbol} is not listed.")
    elif len(names) == 1:
        raise ValueError("Keep at least one ticker.")
    else:
        names.remove(symbol)
    CHARTS.parent.mkdir(parents=True, exist_ok=True)
    CHARTS.write_text(json.dumps(names), encoding="utf8")
    feed.resubscribe()
    return lists()


def client():
    config.load_dotenv()
    return AlpacaPaper()


@lru_cache(maxsize=512)
def hours(day):
    calendar = xc.get_calendar("XNYS", start="2016-01-01", end=str(datetime.now(NY).year+2)+"-12-31")
    if not calendar.is_session(day):
        return None
    return int(calendar.session_open(day).timestamp()), int(calendar.session_close(day).timestamp())


def minute_bar(item):
    stamp = datetime.fromisoformat(item["t"].replace("Z", "+00:00"))
    day = stamp.astimezone(NY).date().isoformat()
    session = hours(day)
    t = int(stamp.timestamp())
    if not session or not session[0] <= t < session[1]:
        return None
    return dict(time=t-t%60, day=day, start=session[0], open=item["o"], high=item["h"],
                low=item["l"], close=item["c"], volume=item["v"])


def recent(symbol, before=None):
    """Page back in New York calendar days. Never fill missing IEX minutes."""
    today = datetime.now(NY).date()
    end = min(today+timedelta(days=1), datetime.fromisoformat(before).date()) if before else today+timedelta(days=1)
    start = max(end-timedelta(days=14), datetime(2016, 1, 1).date())
    if start >= end:
        return dict(minutes=[], previous=None)
    params = dict(symbols=symbol, timeframe="1Min", feed="iex", adjustment="split", limit=10000,
                  start=start.isoformat(), sort="asc")
    if end <= today:
        params["end"] = (end-timedelta(days=1)).isoformat()
    rows = []
    for page in pages(client(), "/v2/stocks/bars", params):
        for item in page["bars"].get(symbol, []):
            bar = minute_bar(item)
            if bar and bar["day"] < end.isoformat():
                rows.append(bar)
    return dict(minutes=rows, previous=start.isoformat() if start.year>2016 or start.day>1 or start.month>1 else None)


def daily(symbol):
    if not data.available([symbol]):
        return fetched(symbol, data.manifest().get("end") or str(datetime.now(NY).date() - timedelta(days=1)))
    frame = data.source(data.DATA, "history", [symbol])
    frame["time"] = frame.date.dt.strftime("%Y-%m-%d")
    return frame[["time", "open", "high", "low", "close", "volume"]].to_dict("records")


@lru_cache(maxsize=64)
def fetched(symbol, end):
    """Chart-only SIP daily bars through `end` for tickers outside the research cache. Never saved."""
    params = dict(symbols=symbol, timeframe="1Day", feed="sip", adjustment="split", limit=10000, sort="asc",
                  start="2016-01-01", end=str(datetime.fromisoformat(end).date() + timedelta(days=1)))
    return [dict(time=datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(NY).strftime("%Y-%m-%d"),
                 open=b["o"], high=b["h"], low=b["l"], close=b["c"], volume=b["v"])
            for page in pages(client(), "/v2/stocks/bars", params) for b in page["bars"].get(symbol, [])]


class Tape:
    """Hold the latest trades and authoritative minute bars until REST catches up."""
    def __init__(self):
        self.minutes = {}
        self.quotes = {}

    def accept(self, item):
        kind, symbol = item["T"], item["S"]
        if kind == "t":
            stamp = datetime.fromisoformat(item["t"].replace("Z", "+00:00"))
            if stamp.timestamp() < self.quotes.get(symbol, {}).get("time", 0):
                return
            price = item["p"]
            self.quotes[symbol] = dict(price=price, time=stamp.timestamp())
            bar = minute_bar(dict(t=item["t"], o=price, h=price, l=price, c=price, v=item["s"]))
            if not bar:
                return
            bucket = self.minutes.setdefault(symbol, {})
            prior = bucket.get(bar["time"])
            if prior:
                if not prior.get("pending"):
                    return
                bar.update(open=prior["open"], high=max(price, prior["high"]), low=min(price, prior["low"]),
                           volume=prior["volume"]+item["s"])
            bar["pending"] = True
        else:
            bar = minute_bar(item)
            if not bar:
                return
            bucket = self.minutes.setdefault(symbol, {})
        bucket[bar["time"]] = bar
        if len(bucket)>400:
            del bucket[min(bucket)]


class Feed:
    """Share one WebSocket across tabs and stop after the last chart closes."""
    def __init__(self):
        self.lock = threading.Lock()
        self.worker = None
        self.until = 0
        self.state = "Connecting"
        self.generation = 0
        self.stale = False
        self.tape = Tape()

    def resubscribe(self):
        """Reconnect with the new symbol list. A running listener returns within 3 seconds."""
        with self.lock:
            self.stale = True

    def snapshot(self, symbol):
        now = datetime.now(NY)
        session = hours(str(now.date()))
        with self.lock:
            self.until = time.monotonic()+30
            if not self.worker or not self.worker.is_alive():
                self.state = "Connecting"
                self.worker = threading.Thread(target=self.run, daemon=True)
                self.worker.start()
            bars = self.tape.minutes.get(symbol, {})
            return dict(status=self.state, generation=self.generation, day=str(now.date()),
                        regular=bool(session and session[0]<=now.timestamp()<session[1]),
                        quotes=self.tape.quotes.copy(), minutes=sorted(bars.values(), key=lambda b: b["time"])[-4:])

    def listen(self):
        credentials = client().headers
        with connect(STREAM, open_timeout=8, close_timeout=2, ping_interval=20, ping_timeout=15) as ws:
            ws.recv(timeout=6)
            ws.send(json.dumps(dict(action="auth", key=credentials["APCA-API-KEY-ID"],
                                    secret=credentials["APCA-API-SECRET-KEY"])))
            if json.loads(ws.recv(timeout=6))[0].get("msg") != "authenticated":
                raise PermissionError()
            with self.lock:
                self.stale = False
            names = symbols()
            ws.send(json.dumps(dict(action="subscribe", trades=names, bars=names, updatedBars=names)))
            while time.monotonic()<self.until and not self.stale:
                try:
                    batch = json.loads(ws.recv(timeout=3))
                except TimeoutError:
                    continue
                with self.lock:
                    for item in batch:
                        kind = item["T"]
                        if kind == "subscription":
                            if any(not set(names).issubset(item.get(channel, []))
                                   for channel in ("trades", "bars", "updatedBars")):
                                raise RuntimeError("Incomplete IEX subscription")
                            self.state = "Connected"
                            self.generation += 1
                            self.tape = Tape()
                        elif kind=="error":
                            raise RuntimeError("Subscription failed")
                        elif kind in ("t", "b", "u"):
                            self.tape.accept(item)

    def run(self):
        delay = 2
        while time.monotonic()<self.until:
            try:
                self.listen()
                delay = 2
            except Exception as exc:
                with self.lock:
                    self.state = "Check Alpaca credentials" if isinstance(exc, PermissionError) else "Reconnecting"
                time.sleep(delay)
                delay = min(delay*2, 30)


feed = Feed()


def closes():
    """Last daily close for every cached ticker and every chart ticker."""
    cached = data.manifest().get("symbols", [])
    result = data.source(data.DATA, "history", cached).groupby("symbol").close.last().to_dict() if cached else {}
    for symbol in symbols():
        if symbol not in result:
            try:
                bars = daily(symbol)
            except (RuntimeError, ValueError, OSError):  # one failed ticker shows "—" instead of hiding every close
                continue
            if bars:
                result[symbol] = bars[-1]["close"]
    return result


def market(action, payload):
    if action=="closing-prices":
        return closes()
    if action=="chart-symbols":
        return lists()
    symbol = payload["symbol"]
    if action in ("add-symbol", "remove-symbol"):
        return edit(symbol, action=="add-symbol")
    if symbol not in symbols():
        raise ValueError(f"{symbol} is not listed. Add it in the market view.")
    if action=="stream":
        return feed.snapshot(symbol)
    if action=="minutes":
        return recent(symbol, payload.get("before"))
    return daily(symbol)
