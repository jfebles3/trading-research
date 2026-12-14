from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from trading_research import daily_update as updates, data
from trading_research.dashboard import market


class DailyTests(unittest.TestCase):
    def test_skip_holiday_and_weekend(self):
        self.assertEqual(updates.target(datetime.fromisoformat("2026-07-06T00:20:00-04:00")), "2026-07-02")

    def test_refresh_and_failure(self):
        with TemporaryDirectory() as folder, patch.object(data, "DATA", Path(folder)), \
                patch.object(updates, "target", return_value="2026-12-11"), \
                patch.object(data, "manifest", return_value={"end": "2026-12-11"}), \
                patch.object(updates.alpaca_history, "refresh", side_effect=ValueError) as refresh, \
                patch.object(updates.massive_fallback, "fill", side_effect=ConnectionError) as fill:
            updates.update()
            refresh.assert_not_called()
            with self.assertRaises(RuntimeError):
                updates.update(force=True)
            fill.assert_called_once_with({"end": "2026-12-11"}, "2026-12-11")
            self.assertEqual(updates.status()["state"],
                             "Refresh failed. Alpaca: ValueError. Massive: ConnectionError.")
            with updates.exclusive(), self.assertRaises(RuntimeError):
                updates.update()


class MarketTests(unittest.TestCase):
    def test_early_close(self):
        tape = market.Tape()
        for minute in ("17:59", "18:00"):
            tape.accept(dict(T="t", S="SPY", t=f"2026-11-27T{minute}:00Z", p=100, s=2))
        self.assertEqual(len(tape.minutes["SPY"]), 1)
        self.assertEqual(tape.quotes["SPY"]["time"], market.hours("2026-11-27")[1])

    def test_exchange_bar_supersedes_trade_estimate(self):
        tape = market.Tape()
        for sec, price in [(10, 20), (20, 21), (15, 12)]:
            tape.accept(dict(T="t", S="SPY", t=f"2026-11-27T15:00:{sec}Z", p=price, s=3))
        bar, = tape.minutes["SPY"].values()
        self.assertEqual((bar["open"], bar["close"], bar["volume"]), (20, 21, 6))
        for kind, volume in [("b", 7), ("u", 8)]:
            tape.accept(dict(T=kind, S="SPY", t="2026-11-27T15:00:00Z", o=19, h=21, l=19, c=21, v=volume))
            bar, = tape.minutes["SPY"].values()
            self.assertNotIn("pending", bar)
            self.assertEqual(bar["volume"], volume)

    def test_history_is_exclusive_and_iex_only(self):
        with patch.object(market, "client"), patch.object(market, "pages", return_value=[]) as pages:
            result = market.recent("SPY", "2025-01-15")
        self.assertEqual(result["previous"], "2025-01-01")
        params = pages.call_args.args[2]
        self.assertEqual((params["feed"], params["end"]), ("iex", "2025-01-14"))

    def test_daily_outside_cache(self):
        bar = dict(t="2026-12-11T05:00:00Z", o=1, h=2, l=0.5, c=1.5, v=9)
        with patch.object(market, "client"), patch.object(data, "available", return_value=False), \
                patch.object(data, "manifest", return_value={"end": "2026-12-11"}), \
                patch.object(market, "pages", return_value=[{"bars": {"AMD": [bar]}}]) as pages:
            market.fetched.cache_clear()
            self.assertEqual(market.daily("AMD"), [dict(time="2026-12-11", open=1, high=2, low=0.5,
                                                         close=1.5, volume=9)])
            with patch.object(market, "symbols", return_value=["AMD"]):
                self.assertEqual(market.market("closing-prices", {}), {"AMD": 1.5})
        params = pages.call_args.args[2]
        self.assertEqual((params["feed"], params["adjustment"], params["end"]), ("sip", "split", "2026-12-12"))

    def test_unknown_symbol(self):
        with self.assertRaises(ValueError):
            market.market("stream", {"symbol": "UNKNOWN"})

    def test_chart_symbols(self):
        with TemporaryDirectory() as folder, patch.object(market, "CHARTS", Path(folder) / "charts.json"),                 patch.object(market, "client") as client, patch.object(market.feed, "resubscribe") as resubscribe:
            seed = market.symbols()
            self.assertIn("SPY", seed)
            client()._call.return_value = dict(status="active", **{"class": "us_equity"})
            self.assertEqual(market.market("add-symbol", {"symbol": " amd "})["symbols"], seed + ["AMD"])
            resubscribe.assert_called_once()
            with self.assertRaisesRegex(ValueError, "already"):
                market.market("add-symbol", {"symbol": "AMD"})
            self.assertNotIn("SPY", market.market("remove-symbol", {"symbol": "SPY"})["symbols"])
            with self.assertRaisesRegex(ValueError, "not listed"):
                market.market("stream", {"symbol": "SPY"})
            client()._call.side_effect = market.NotFound
            with self.assertRaisesRegex(ValueError, "no ticker"):
                market.market("add-symbol", {"symbol": "ZZZZ"})
            client()._call.side_effect = None
            client()._call.return_value = dict(status="active", **{"class": "crypto"})
            with self.assertRaisesRegex(ValueError, "US stock"):
                market.market("add-symbol", {"symbol": "BTCUSD"})
            with patch.object(market, "limit", return_value=len(market.symbols())),                     self.assertRaisesRegex(ValueError, "allows"):
                market.market("add-symbol", {"symbol": "TSLA"})
            for name in market.symbols()[1:]:
                market.market("remove-symbol", {"symbol": name})
            with self.assertRaisesRegex(ValueError, "at least one"):
                market.market("remove-symbol", {"symbol": market.symbols()[0]})
