from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd

from trading_research import daily_update, massive_check as mc, data
from trading_research.dashboard.server import dispatch


DAY = "2025-01-10"
STAMP = int(datetime.fromisoformat(DAY + "T16:00:00-05:00").timestamp() * 1000)
META = dict(end=DAY, refreshed="v1", symbols=["SPY"])


def daily(*prices):
    return dict(status="OK", adjusted=False,
                results=[dict(T=symbol, c=price, t=STAMP) for symbol, price in prices])


class MassiveTests(unittest.TestCase):
    def test_tolerance_coverage_and_differences(self):
        result = mc.compare(DAY, {"SPY": 500, "QQQ": 400, "XLV": 150},
                            daily(("SPY", 499.99), ("QQQ", 400.02), ("X", 30)))
        self.assertEqual(result["matched"], 1)
        self.assertEqual(result["missing"], ["XLV"])
        self.assertEqual(result["differences"], [dict(symbol="QQQ", alpaca=400, massive=400.02)])

    def test_wrong_session_adjustment_duplicates_and_bad_values(self):
        doc = daily(("SPY", 500))
        for bad in [dict(doc, adjusted=True), daily(("SPY", 0)), daily(("SPY", float("nan"))),
                    daily(("SPY", 500), ("SPY", 501)), dict(doc, results=[dict(T="SPY", c=5, t=0)])]:
            with self.assertRaises(ValueError):
                mc.compare(DAY, {"SPY": 500}, bad)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(data, "DATA", Path(tmp.name)))
        self.enterContext(patch.object(data, "manifest", return_value=META))
        self.enterContext(patch.object(daily_update, "target", return_value=DAY))
        self.enterContext(patch.object(data, "source", return_value=pd.DataFrame(
            [dict(date=pd.Timestamp(DAY), symbol="SPY", close=500)])))
        self.key = self.enterContext(patch.object(mc, "key", return_value="test-key"))
        self.request = self.enterContext(patch.object(mc, "RESTClient")).return_value.get_grouped_daily_aggs
        self.request.return_value.data = json.dumps(daily(("SPY", 500)))

    def test_current_cache_verified_once_and_manual_recheck(self):
        daily_update.update()
        daily_update.update()
        self.request.assert_called_once_with(DAY, adjusted=False, raw=True)
        self.assertEqual(dispatch("cache", {})["update"]["massive"]["state"], "Matched")
        self.assertEqual(mc.status(dict(META, refreshed="v2"))["state"], "Pending")
        self.request.return_value.data = json.dumps(daily(("SPY", 501)))
        self.assertEqual(dispatch("check-closes", {})["state"], "Review")
        self.assertEqual(self.request.call_count, 2)

    def test_no_key_no_request(self):
        self.key.return_value = ""
        daily_update.update()
        self.request.assert_not_called()
        self.assertEqual(mc.status(META)["state"], "API key needed")

    def test_rejection_is_sanitized_and_retried(self):
        self.request.side_effect = mc.BadResponse("test-key")
        self.assertEqual(daily_update.update(), META)
        self.assertNotIn("test-key", (data.DATA / "massive.json").read_text())
        self.request.side_effect = None
        daily_update.update()
        self.assertEqual(mc.status(META)["state"], "Matched")
