"""Synthetic inputs only. No test plan approvals, external calls or price archive."""
import tempfile
from unittest import TestCase
from unittest.mock import patch

from tests.test_futures_scout import card
from tests.test_historical_replay import fixture
from trading_research.futures import history, lab, prop, research_review as review, scout


class ReviewTests(TestCase):
    def test_brief_is_durable_separate_from_approval(self):
        with tempfile.TemporaryDirectory() as d, patch.object(history, "fingerprint", return_value="synthetic"):
            with self.assertRaisesRegex(ValueError, "sourced"):
                review.brief(d)
            first = scout.add(card(), d)
            proposal = review.brief(d)
            self.assertEqual(proposal["protocol"]["trial_budget"], 1)
            self.assertEqual(review.freeze(proposal["id"], d), proposal)
            scout.dismiss(first["id"], d)
            scout.add(card(11), d)
            with self.assertRaisesRegex(ValueError, "changed"):
                review.freeze(proposal["id"], d)
            self.assertEqual(review.frozen(d)["items"][0]["protocol"], proposal["protocol"])
            self.assertEqual(lab.status(d)["state"], "waiting")

    def test_immediate_close_stress_does_not_double_charge_a_settled_stop(self):
        day, _, _, _, _, result = fixture()
        original = prop.from_result(result, day.bars)
        stress = review.liquidation_stress(result, day.bars, lab.COSTS)
        self.assertEqual(stress.low, original.low - 100 - lab.COSTS["fee_cents"])
        self.assertEqual(stress.net, original.net)
        result.update(net_cents=-1000, reason="stop")
        self.assertEqual(review.liquidation_stress(result, day.bars, lab.COSTS).low, -1000)

    def test_lucid_intraday_touch_and_eod_lock(self):
        rules = prop.PRESETS["lucid"]
        self.assertEqual(prop.evaluate([prop.Day(100, -200000, 500, 1)], rules)["outcome"], "failed")
        days = [prop.Day(210000, 0, 210000, 1), prop.Day(0, -200000, 0, 1)]
        result = prop.evaluate(days, rules)
        self.assertEqual((result["outcome"], result["balance"]), ("failed", 10000))

    def test_equivalent_stops_and_condition_order_do_not_create_trials(self):
        with tempfile.TemporaryDirectory() as d:
            c = card()
            c["entry"]["conditions"].append(card(12)["entry"]["conditions"][0])
            scout.add(c, d)
            c["entry"]["conditions"].reverse()
            c["stop"].update(value=5.0, unit="points")
            with self.assertRaisesRegex(ValueError, "duplicate"):
                scout.add(c, d)
