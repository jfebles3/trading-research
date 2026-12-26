"""Scout storage and eligibility tests use synthetic proposal cards only."""
from tempfile import TemporaryDirectory
from unittest import TestCase

from trading_research.futures import scout


def card(value=10, *, data_available=True):
    return {
        "root": "MNQ",
        "source_url": "https://example.test/research/flow",
        "source_title": "Synthetic order flow note",
        "mechanism": "Thin liquidity can extend directional order flow during the session.",
        "entry": {"side": "long", "conditions": [{
            "field": "close", "operator": "gt", "value": value, "unit": "points", "timeframe": "5m",
        }]},
        "stop": {"type": "fixed", "value": 20, "unit": "ticks"},
        "exit": {"type": "fixed_target", "value": 30, "unit": "ticks"},
        "data_requirements": "Five minute close and high/low bars.",
        "data_available": data_available,
        "cost_hurdle": "Positive after fees and two ticks of slippage.",
        "falsification": "Reject if net expectancy is nonpositive in the holdout.",
        "closest_existing_idea": "Synthetic five minute breakout candidate.",
    }


class ScoutTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = temp.name

    def test_rejects_vague_or_unsupported_filters(self):
        bad = card()
        bad["entry"]["conditions"][0]["field"] = "momentum"
        with self.assertRaisesRegex(ValueError, "field is unsupported"):
            scout.add(bad, self.directory)
        bad = card()
        bad["entry"]["conditions"][0]["timeframe"] = "anytime"
        with self.assertRaisesRegex(ValueError, "timeframe"):
            scout.add(bad, self.directory)
        bad = card()
        bad["entry"]["conditions"][0]["value"] = "above the open"
        with self.assertRaisesRegex(ValueError, "finite number"):
            scout.add(bad, self.directory)

    def test_duplicate_rule_card_is_rejected(self):
        saved = scout.add(card(), self.directory)
        changed_source = card()
        changed_source["source_url"] = "https://example.test/another-source"
        changed_source["source_title"] = "Another synthetic source"
        with self.assertRaisesRegex(ValueError, "duplicate Scout card"):
            scout.add(changed_source, self.directory)
        self.assertEqual(scout.status(self.directory)["cards"][0]["id"], saved["id"])

    def test_status_separates_active_shortlist_archived_and_dismissed(self):
        saved = [scout.add(card(10 + n), self.directory) for n in range(8)]
        blocked = scout.add(card(100, data_available=False), self.directory)
        scout.dismiss(saved[0]["id"], self.directory)
        scout.archive(saved[1]["id"], self.directory)

        out = scout.status(self.directory)
        self.assertFalse(out["routing"])
        self.assertEqual(len(out["shortlist"]), 5)
        self.assertTrue(all(row["eligible"] for row in out["shortlist"]))
        self.assertEqual({row["id"] for row in out["cards"]}, {row["id"] for row in saved[2:]} | {blocked["id"]})
        self.assertEqual(out["archived"][0]["id"], saved[1]["id"])
        self.assertEqual(out["dismissed"][0]["id"], saved[0]["id"])
        self.assertEqual(blocked["status"], "blocked_data")
        self.assertFalse(blocked["eligible"])
        rules = out["accepted_rules"]
        self.assertEqual(rules["max_conditions"], 4)
        self.assertEqual(rules["max_cards"], 5)
        self.assertIn("crosses_above", rules["operators"])

    def test_status_root_filter_is_validated(self):
        with self.assertRaisesRegex(ValueError, "root"):
            scout.status(self.directory, root="ES")
