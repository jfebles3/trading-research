"""Offline tests for bounded Scout source discovery and deterministic extraction."""
import json
from unittest import TestCase
from unittest.mock import patch

from trading_research.futures import scout, scout_sources


class ScoutSourceTests(TestCase):
    def test_extracts_only_explicit_supported_parameters(self):
        text = ("MNQ futures: buy when close above 18000 points on 5-minute bars. "
                "Use a stop loss of 12 ticks and take-profit target of 24 ticks.")
        row = scout_sources.extract("Concrete MNQ setup", "https://example.test/setup", text)
        self.assertIsNotNone(row["card"])
        self.assertEqual(row["card"]["entry"]["side"], "long")
        self.assertEqual(row["card"]["entry"]["conditions"][0], {
            "field": "close", "operator": "gt", "value": 18000.0, "unit": "points", "timeframe": "5m",
        })
        self.assertEqual(row["card"]["stop"], {"type": "fixed", "value": 12.0, "unit": "ticks"})
        self.assertEqual(row["card"]["exit"], {"type": "fixed_target", "value": 24.0, "unit": "ticks"})

    def test_incomplete_and_unsupported_rules_do_not_become_cards(self):
        partial = "MNQ futures: buy on momentum. Stop loss of 10 ticks and target 20 ticks."
        self.assertIsNone(scout_sources.extract("A", "https://example.test/a", partial)["card"])
        unsupported = "MNQ futures long close above prior high on 5-minute bars; stop 10 ticks; target 20 ticks."
        self.assertIsNone(scout_sources.extract("B", "https://example.test/b", unsupported)["card"])

    def test_extracts_range_threshold_with_explicit_interval(self):
        text = "MNQ futures: buy when 5-minute range exceeds 20 points; stop 1 point; target 2 points."
        card = scout_sources.extract("Range setup", "https://example.test/range", text)["card"]
        self.assertEqual(card["entry"]["conditions"], [{
            "field": "range", "operator": "gt", "value": 20.0, "unit": "points", "timeframe": "5m",
        }])
        self.assertEqual(card["stop"]["value"], 4.0)
        self.assertEqual(card["exit"]["value"], 8.0)

    def test_extracted_card_is_valid_scout_input_for_ohlc_scheduler(self):
        text = "MNQ futures: short when close below 20000 on 15-minute bars, stop 2 points, target 3 points."
        card = scout_sources.extract("Concrete short", "https://example.test/short", text)["card"]
        self.assertTrue(card["data_available"])
        self.assertEqual(card["entry"]["side"], "short")
        self.assertEqual(card["stop"], {"type": "fixed", "value": 8.0, "unit": "ticks"})
        self.assertEqual(card["exit"]["value"], 12.0)
        saved = scout.add(card, self.directory)
        self.assertEqual(saved["status"], "shortlist")

    def setUp(self):
        from tempfile import TemporaryDirectory
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = temporary.name

    def test_discover_reads_multiple_public_sources_and_deduplicates(self):
        api = json.dumps({"items": [
            {"full_name": "example/one", "html_url": "https://example.test/one",
             "description": "MNQ futures long close above 18000 on 5-minute bars."},
            {"full_name": "example/copy", "html_url": "https://example.test/one", "description": "Same"},
            {"full_name": "example/mnq", "html_url": "https://example.test/two",
             "description": "No explicit trade rule."}]}).encode()
        atom = b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Paper</title>
          <link href="https://example.test/three"/><summary>No rule.</summary></entry></feed>'''
        hits = json.dumps({"items": [{"id": {"videoId": "aB3_-567890"}}, {"id": {"videoId": "bB3_-567890"}}]}).encode()
        videos = json.dumps({"items": [
            {"id": "aB3_-567890", "snippet": {"title": "Range video", "description": "Stop < 10 points,\ntarget 20 points."}},
            {"id": "bB3_-567890", "snippet": {"title": "Advert", "description": "Join my group."}}]}).encode()
        with patch.object(scout_sources, "GITHUB_SEARCHES", 1), patch.object(scout_sources, "VIDEO_SEARCHES", 1), \
                patch.object(scout_sources, "_get", side_effect=[api, atom, hits, videos]) as get, \
                patch.object(scout_sources, "credential", return_value="secret-key"):
            found = scout_sources.discover(10)
        self.assertEqual(get.call_count, 4)
        self.assertEqual([row["url"] for row in found], ["https://example.test/one", "https://example.test/two",
                                                         "https://example.test/three", "https://youtu.be/aB3_-567890"])
        self.assertIn("Stop < 10 points, target 20", found[3]["excerpt"])
        self.assertNotIn("secret-key", str([c.args[0] for c in get.call_args_list]) + str(found))
        self.assertIsNone(found[0]["card"])  # feed text lacks both explicit risk distances
        self.assertNotIn("error", found[0])

    def test_each_hour_searches_new_topics_within_the_free_limits(self):
        def night(kind, start):
            with patch.object(scout_sources, "_get", return_value=b"{}") as get:
                for hour in range(start, start + 10):
                    with patch.object(scout_sources.time, "time", return_value=hour * 3600):
                        list(scout_sources._searches(kind, "https://example.test/search", "key"))
            return [call.args[0] for call in get.call_args_list]
        for kind, count in (("github", 20), ("youtube", 50)):
            first = night(kind, 1000)
            self.assertEqual(len(set(first)), len(first))
            self.assertEqual(len(first), count)
        self.assertNotEqual(night("github", 1000), night("github", 1024))

    def test_discover_limit_and_network_failure(self):
        with self.assertRaises(ValueError):
            scout_sources.discover(0)
        with patch.object(scout_sources, "_get", side_effect=OSError("offline")):
            rows = scout_sources.discover(2)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row.get("error") and row["card"] is None for row in rows))

    def test_youtube_needs_a_key_and_never_leaks_it(self):
        with patch.object(scout_sources, "_get", side_effect=OSError("secret-key")), \
                patch.object(scout_sources, "credential", return_value="secret-key"):
            self.assertNotIn("secret-key", str(scout_sources.discover(10)))
        with patch.object(scout_sources, "_get", side_effect=OSError("offline")) as get, \
                patch.object(scout_sources, "credential", return_value=""):
            rows = scout_sources.discover(10)
        self.assertEqual(get.call_count, 2)
        self.assertIn("YOUTUBE_API_KEY", rows[-1]["reason"])
        with self.assertRaises(ValueError):
            scout_sources._get("https://api.github.com/x", "secret-key")
