from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from trading_research.futures import scout_test
from trading_research.futures.replay import Bar


def card():
    return {
        "root": "MNQ", "source_url": "https://example.test/scout", "source_title": "Synthetic card",
        "mechanism": "A completed five minute close above a fixed level implies continuation.",
        "entry": {"side": "long", "conditions": [{"field": "close", "operator": "gt", "value": 100,
                    "unit": "ticks", "timeframe": "5m"}]},
        "stop": {"type": "fixed", "value": 8, "unit": "ticks"},
        "exit": {"type": "fixed_target", "value": 8, "unit": "ticks"},
        "data_requirements": "MNQ minute OHLC", "data_available": True,
        "cost_hurdle": "Positive after costs", "falsification": "Reject nonpositive holdout net",
        "closest_existing_idea": "Synthetic range breakout",
    }


def days(count=568):
    out = []
    start = datetime(2020, 1, 1, tzinfo=timezone.utc)
    for n in range(count):
        base = 110 if n % 3 else 90
        bars = tuple(Bar(start + timedelta(days=n, minutes=i), "MNQH20", base, base + 4, base - 1, base + 2)
                     for i in range(10))
        out.append(SimpleNamespace(date=date(2020, 1, 1) + timedelta(days=n), bars=bars))
    return out


class ScoutTestEngineTests(TestCase):
    def test_rejects_fields_without_archive_data(self):
        value = card()
        value["entry"]["conditions"][0]["field"] = "volume"
        with self.assertRaisesRegex(ValueError, "absent"):
            scout_test.validate(value)

    def test_rejects_session_close_condition_that_cannot_enter_causally(self):
        value = card()
        value["entry"]["conditions"][0]["timeframe"] = "session"
        with self.assertRaisesRegex(ValueError, "timeframe"):
            scout_test.validate(value)

    def test_range_accepts_tick_and_point_units(self):
        value = card()
        value["entry"]["conditions"][0].update(field="range", value=2, unit="points")
        self.assertEqual(scout_test.validate(value)["entry"]["conditions"][0]["unit"], "points")

    def test_evaluate_returns_screen_and_prop_evidence(self):
        with patch("trading_research.futures.scout_test.history.load", return_value=(days(), [])):
            result = scout_test.evaluate(card(), attempts=5, directory="unused")
        self.assertEqual(set(("trades", "net_cents", "payout_cents", "promising", "reason", "evidence")) - set(result), set())
        self.assertFalse(result["evidence"]["routing"])
        self.assertTrue(result["evidence"]["splits"])
        self.assertIn("net_cents", result["evidence"]["prop"])

    def test_attempts_is_validated(self):
        with patch("trading_research.futures.scout_test.history.load", return_value=(days(), [])):
            with self.assertRaisesRegex(ValueError, "attempts"):
                scout_test.evaluate(card(), attempts=0, directory="unused")
