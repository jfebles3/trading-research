"""Massive fills missing sessions only while Alpaca is down, with no network access."""
from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import pandas as pd

from trading_research import daily_update, data, massive_check, massive_fallback
from trading_research.dashboard import server

# The market closed on 2025-01-09, so the gap after 01-08 is one session.
OLD = pd.DataFrame(dict(date=["2025-01-07"] * 2 + ["2025-01-08"] * 2, symbol=["QQQ", "SPY"] * 2,
                        open=[500., 580.] * 2, high=[505., 585.] * 2, low=[495., 575.] * 2,
                        close=[501.5, 581.25] * 2, volume=[1e6, 2e6] * 2, lot=[1.] * 4, dividend=[0.] * 4))
META = dict(provider=data.PROVIDER, start="2025-01-07", end="2025-01-08", symbols=["QQQ", "SPY"],
            sessions=2, intraday=["SPY"], refreshed="v1")
STAMP = int(datetime.fromisoformat("2025-01-10T16:00:00-05:00").timestamp() * 1000)


def reply(doc):
    return Mock(data=json.dumps(doc))


class FallbackTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(data, "DATA", Path(tmp.name)))
        self.enterContext(patch.object(massive_fallback.time, "sleep"))
        self.enterContext(patch.object(daily_update, "target", return_value="2025-01-10"))
        self.enterContext(patch.object(massive_check, "key", return_value="test-key"))
        self.alpaca = self.enterContext(patch.object(daily_update.alpaca_history, "refresh",
                                                     side_effect=RuntimeError("down")))
        self.client = self.enterContext(patch.object(massive_check, "client")).return_value
        self.client.list_stocks_splits.return_value = reply(dict(status="OK", results=[]))
        dividend = dict(ticker="QQQ", ex_dividend_date="2025-01-10", cash_amount=.5, currency="USD")
        self.client.list_stocks_dividends.return_value = reply(dict(status="OK", results=[dividend, dividend]))
        self.client.get_grouped_daily_aggs.return_value = reply(dict(status="OK", adjusted=False, results=[
            dict(T=s, o=o, h=o + 4, l=o - 4, c=o + 1, v=9e5, t=STAMP) for s, o in [("SPY", 582.), ("QQQ", 502.), ("X", 1.)]]))
        data.save(META, OLD.to_csv(index=False), "date,symbol\n")
        self.before = data.raw("history.csv")

    def test_fills_gap_and_alpaca_replaces_it(self):
        meta = daily_update.update()
        self.client.get_grouped_daily_aggs.assert_called_once_with("2025-01-10", adjusted=False, raw=True)
        self.assertEqual((meta["end"], meta["sessions"], meta["massive_sessions"]), ("2025-01-10", 3, ["2025-01-10"]))
        self.assertEqual(data.manifest(), meta)
        self.assertTrue(data.raw("history.csv").startswith(self.before))
        self.assertEqual(data.raw("bars.csv"), "date,symbol\n")
        frame = data.source(data.DATA, "history", ["SPY", "QQQ"])
        new = frame[frame.date == "2025-01-10"].set_index("symbol")
        self.assertEqual(new.dividend.to_dict(), {"QQQ": .5, "SPY": 0})
        self.assertEqual(new.close.to_dict(), {"QQQ": 503, "SPY": 583})
        self.assertIn("Massive filled through 2025-01-10", daily_update.status()["state"])
        self.assertEqual(daily_update.status()["massive"]["state"], "Not independent: Massive supplied this session")

        # Still down: retry Alpaca, but the gap is already filled, so Massive is not called again.
        self.client.reset_mock()
        daily_update.update()
        self.assertEqual(self.alpaca.call_count, 2)
        self.client.get_grouped_daily_aggs.assert_not_called()

        self.alpaca.side_effect = None
        self.alpaca.return_value = dict(META, end="2025-01-10")
        daily_update.update()
        self.assertEqual(daily_update.status()["state"], "Updated")

    def test_split_or_missing_symbol_keeps_cache(self):
        self.client.list_stocks_splits.return_value = reply(dict(status="OK", results=[dict(ticker="SPY")]))
        with self.assertRaisesRegex(RuntimeError, "Alpaca: RuntimeError. Massive: A split occurred"):
            daily_update.update()
        self.client.list_stocks_splits.return_value = reply(dict(status="OK", results=[]))
        self.client.get_grouped_daily_aggs.return_value = reply(dict(status="OK", adjusted=False, results=[
            dict(T="SPY", o=1, h=1, l=1, c=1, v=1, t=STAMP)]))
        with self.assertRaisesRegex(RuntimeError, "Incomplete Massive symbol coverage"):
            daily_update.update()
        self.assertEqual(data.manifest(), META)
        self.assertEqual(data.raw("history.csv"), self.before)
        self.assertTrue(daily_update.status()["state"].startswith("Refresh failed"))

    def test_provider_text_never_reaches_status(self):
        self.client.list_stocks_splits.side_effect = massive_check.BadResponse("secret body")
        with self.assertRaises(RuntimeError) as caught:
            daily_update.update()
        self.assertNotIn("secret", str(caught.exception))
        self.assertNotIn("secret", (data.DATA / "update.json").read_text())

    def test_forward_trials_wait_for_alpaca(self):
        daily_update.update()
        with patch.object(server.forward, "trials", return_value={"t": dict(symbols=["SPY"])}), \
                patch.object(server.forward, "evaluate") as evaluate:
            with self.assertRaisesRegex(ValueError, "Massive fallback"):
                server.dispatch("update", {"id": "t"})
            evaluate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
