"""Exercise cache and source isolation with no network access."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import pandas as pd

from trading_research import alpaca_history as history, data
from trading_research.dashboard import server


class AlpacaHistoryTests(unittest.TestCase):
    def test_pagination_only_reads_alpaca(self):
        client = Mock()
        client._call.side_effect = [{"next_page_token": "more"}, {"next_page_token": None}]
        self.assertEqual(len(list(history.pages(client, "/v2/stocks/bars", {}))), 2)
        client._call.assert_called_with("GET", "https://data.alpaca.markets/v2/stocks/bars",
                                        {"page_token": "more"})

    def test_distribution_and_split_use_same_units(self):
        prices = pd.DataFrame(dict(date=pd.to_datetime(["2024-06-07", "2024-06-10"]),
                                   symbol=["NVDA"] * 2, open=[1200, 120], high=[1210, 121],
                                   low=[1190, 119], close=[1200, 120], volume=[100, 1000]))
        div = dict(symbol="NVDA", ex_date="2024-06-07", rate=1.)
        split = dict(symbol="NVDA", ex_date="2024-06-10", old_rate=1, new_rate=10)
        panel = history.normalize(prices, [dict(cash_dividends=[div, div], forward_splits=[split])])
        self.assertEqual(panel.close.tolist(), [120, 120])
        self.assertEqual(panel.lot.tolist(), [10, 1])
        self.assertEqual(panel.dividend.tolist(), [.1, 0])
        self.assertEqual(panel.volume.tolist(), [1000, 1000])

    def test_pre_migration_files_are_excluded(self):
        with TemporaryDirectory() as folder, patch.object(server, "RUNS", Path(folder)):
            old = Path(folder) / "legacy"
            old.mkdir()
            (old / "settings.json").write_text("{}")
            self.assertEqual(server.folders(), {})
            for action in ("run", "orders", "journal", "analytics"):
                with self.assertRaises(KeyError):
                    server.dispatch(action, {"id": "legacy"})
            with self.assertRaises(ValueError):
                data.source(folder, "history", ["SPY"])

    def test_failed_refresh_preserves_previous_cache(self):
        with TemporaryDirectory() as folder, patch.object(data, "DATA", Path(folder)), \
                patch.object(history.config, "load_dotenv"), patch.object(history, "AlpacaPaper"), \
                patch.object(history, "bars", side_effect=RuntimeError("unavailable")):
            with ZipFile(data.cache_path(folder), "w") as out:
                out.writestr("manifest.json", json.dumps(dict(provider=data.PROVIDER, symbols=["SPY"])))
            before = data.cache_path(folder).read_bytes()
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                history.refresh()
            self.assertEqual(data.cache_path(folder).read_bytes(), before)
            self.assertTrue(data.available(["SPY"]))

    def test_split_day_requires_full_morning_and_afternoon(self):
        daily = pd.DataFrame([dict(symbol="NVDA", date=pd.Timestamp("2024-06-10"), high=195.95, low=117.01)])
        minute = pd.DataFrame(dict(date=pd.date_range("2024-06-10 09:30", periods=390, freq="min"),
                                   low=117.01, high=123.10))
        with patch.object(history, "bars", return_value=minute.iloc[:-1]):
            with self.assertRaises(ValueError):
                history.check_split_day(None, daily)
        with patch.object(history, "bars", return_value=minute):
            self.assertEqual(history.check_split_day(None, daily)[0]["original"], 195.95)
            self.assertEqual(daily.high.iloc[0], 123.10)
