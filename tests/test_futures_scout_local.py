"""The local model is mocked. These check what the code accepts from it, and the Markdown library around it."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from trading_research.futures import mnq_library, scout, scout_local, scout_night as night, scout_sources, scout_test

TEXT = "MNQ: buy a 5-minute close above yesterday's high. Risk 20 points and aim for 2R."
REPLY = dict(complete=True, other_conditions=False, side="long", action="close_beyond", level="previous_high", close="above", minutes=5, stop=20, stop_unit="points",
             exit=2, exit_unit="risk_multiple", entry_quote="buy a 5-minute close above yesterday's high", stop_quote="Risk 20 points", exit_quote="aim for 2R")


class Reader(TestCase):
    def read(self, text=TEXT, **changes):
        with patch.object(scout_local, "ask", return_value={**REPLY, **changes}) as ask:
            got = scout_local.read_rule("Post", text)
        self.asked = ask.called
        return got

    def test_a_quoted_rule_becomes_a_valid_proposal(self):
        got = self.read()
        self.assertEqual((got["side"], got["stop"]["value"], got["exit"]["value"]), ("long", 80, 160))
        card = scout_sources.proposal("Post", "https://example.test/a", got["rule"], got["side"], got["stop"], got["exit"], "Local AI read")
        scout_test.validate(card)
        self.assertEqual(self.read(level="previous_low"), got)  # the quoted words decide the level
        self.assertEqual(self.read(exit=40, exit_unit="points"), got)  # and the multiple

    def test_anything_not_in_the_words_is_refused(self):
        for changes in (dict(stop=25), dict(minutes=15), dict(side="short"), dict(close="below"), dict(stop_unit="ticks"), dict(complete=False),
                        dict(other_conditions=True), dict(level="other"), dict(entry_quote="buy a 5-minute close above yesterday's low"),
                        dict(stop_quote="Risk 20 points."), dict(exit_quote=""), dict(exit_quote="aim for")):
            self.assertIsNone(self.read(**changes), changes)

    def test_two_sided_sweep_with_a_stop_past_the_candle(self):
        text = ("NQ opening range: the first 15 minutes. Short when a 5-minute bar sweeps the range high and closes back below it, long when it sweeps "
                "the range low and closes back above it. Stop two ticks past the sweep bar. Target 2R.")
        reply = dict(side="both", action="reject", level="opening_low", close="above", stop=0, stop_unit="signal_candle", exit=2, exit_unit="risk_multiple",
                     entry_quote=text[text.index("Short"):text.index(". Stop")], stop_quote="Stop two ticks past the sweep bar", exit_quote="Target 2R")
        got = self.read(text, **reply)
        self.assertEqual(got["rule"], dict(field="reject_opening15_low", operator="gt", value=0, unit="ticks", timeframe="5m"))
        self.assertEqual((got["side"], got["stop"], got["exit"]), ("both", dict(type="candle", value=2, unit="ticks"), dict(type="risk_multiple", value=2, unit="r")))
        scout_test.validate(scout_sources.proposal("Post", "https://example.test/a", got["rule"], got["side"], got["stop"], got["exit"], "Local AI read"))
        self.assertIsNone(self.read(text, **{**reply, "side": "long"}))
        self.assertIsNone(self.read(text, **{**reply, "level": "opening_high"}))
        self.assertIsNone(self.read(text.replace("first 15 minutes", "opening minutes"), **reply))  # no stated length
        self.assertIsNone(self.read(text + " Then wait for a retest.", **reply))
        faded = "NQ: short a 5-minute close above yesterday's high, buy a 5-minute close below yesterday's low. Risk 20 points and aim for 2R."
        self.assertIsNone(self.read(faded, side="both", entry_quote=faded[4:faded.index(". Risk")]))

    def test_a_fair_value_gap_return(self):
        text = "NQ: buy when price returns to a bullish 5-minute fair value gap. Stop one tick below candle 1. Target 2R."
        reply = dict(entry_quote="buy when price returns to a bullish 5-minute fair value gap", stop_quote="Stop one tick below candle 1", exit_quote="Target 2R", stop=0, stop_unit="first_candle")
        got = self.read(text, **reply)
        self.assertEqual(got["rule"], dict(field="touch_gap_high", operator="gt", value=0, unit="ticks", timeframe="5m"))
        self.assertEqual((got["side"], got["stop"]), ("long", dict(type="candle", value=1, unit="ticks")))
        proposal = scout_sources.proposal("Post", "https://example.test/a", got["rule"], got["side"], got["stop"], got["exit"], "Local AI read")
        self.assertEqual(scout_test.validate(proposal)["closest_existing_idea"], "Fair value gap")
        for change in (dict(minutes=1), dict(side="short"), dict(stop_quote="Stop one tick below")):
            self.assertIsNone(self.read(text, **{**reply, **change}), change)
        self.assertIsNone(self.read(text.replace("bullish", "bearish"), **{**reply, "entry_quote": reply["entry_quote"].replace("bullish", "bearish")}))
        for extra in (" Needs a market structure shift.", " Trade 10:00 to 11:00.", " Confirm with order flow."):
            self.assertIsNone(self.read(text + extra, **reply))
            self.assertFalse(self.asked, extra)

    def test_an_average_cross_with_an_atr_stop(self):
        text = "NQ: buy when the 9 EMA crosses above the 21 EMA on the 5-minute chart. Stop 1.5 ATR(14) from entry. Target 3 ATR."
        reply = dict(entry_quote="buy when the 9 EMA crosses above the 21 EMA", stop_quote="Stop 1.5 ATR(14) from entry", exit_quote="Target 3 ATR",
                     stop=1.5, stop_unit="atr", exit=3, exit_unit="atr")
        got = self.read(text, **reply)
        self.assertEqual(got["rule"], dict(field="cross_ema9_ema21", operator="crosses_above", value=0, unit="ticks", timeframe="5m"))
        self.assertEqual((got["stop"], got["exit"]), (dict(type="atr", value=1.5, unit="atr14"), dict(type="risk_multiple", value=2, unit="r")))
        scout_test.validate(scout_sources.proposal("Post", "https://example.test/a", got["rule"], got["side"], got["stop"], got["exit"], "Local AI read"))
        for old, new in (("ATR(14)", "ATR"), (" Target", " Only above the 200 SMA. Target"), (" Target", " Use the daily chart for bias. Target"), ("5-minute", "daily")):
            self.assertIsNone(self.read(text.replace(old, new), **{k: v.replace(old, new) if isinstance(v, str) and k != "exit_quote" else v for k, v in reply.items()}), new)
        for change in (dict(minutes=15), dict(side="short"), dict(stop=2), dict(exit=2), dict(stop_unit="points")):
            self.assertIsNone(self.read(text, **{**reply, **change}), change)
        both = text.replace(" on the", ", short when it crosses below, on the")
        quote = "buy when the 9 EMA crosses above the 21 EMA, short when it crosses below"
        self.assertEqual(self.read(both, **{**reply, "side": "both", "entry_quote": quote})["side"], "both")
        self.assertIsNone(self.read(both.replace("short when", "sell when"), **{**reply, "side": "both", "entry_quote": quote.replace("short when", "sell when")}))
        filtered = TEXT + " Only when the ATR is rising."
        self.assertIsNone(self.read(filtered))
        self.assertIsNone(self.read(TEXT + " Only above the 50 EMA."))

    def test_a_rule_is_read_apart_from_unrelated_parts_of_its_page(self):
        filler = "Traders have used charts for many years and this page explains some history. " * 20
        for page in (TEXT + " " + filler + "VWAP is a popular line.", filler + "Volume was high last year. " + filler + TEXT, filler * 5 + TEXT):
            self.assertEqual(self.read(page), self.read(), page[-60:])
        for rule in ("Only take this trade above VWAP.", "Rising volume must confirm the break.", "Avoid trades under the 50 EMA."):
            self.assertIsNone(self.read(TEXT + " " + filler + rule + " VWAP is a line."))
            self.assertFalse(self.asked, rule)
        self.assertIsNone(self.read(filler + "Nasdaq volume was high. " + filler + TEXT.replace("MNQ", "ES")))
        self.assertFalse(self.asked)

    def test_unsupported_sources_never_reach_the_model(self):
        for text in (TEXT.replace("MNQ", "ES"), TEXT + " Only above VWAP.", TEXT + " Trail the rest.", TEXT + " Final target 60."):
            self.assertIsNone(self.read(text))
            self.assertFalse(self.asked, text)

    def test_overnight_reading_is_recorded_and_not_repeated(self):
        with TemporaryDirectory() as root, closing(night._db(root)) as db, patch.object(night, "_local_model", return_value=str(scout_local.MODEL)), \
                patch.object(mnq_library, "search", return_value=[]), patch.object(scout_local, "assess", side_effect=ValueError), \
                patch.object(scout_local, "ask", return_value=dict(REPLY)) as ask:
            def fetch():
                url = "https://github.com/a/b"
                return [dict(scout_sources.extract("Post", url, TEXT), provider="github", excerpt=TEXT)]
            items = fetch()
            self.assertIsNone(items[0]["card"])
            night._annotate(items, db, root)
            ask.assert_not_called()  # paused
            with db:
                db.execute("UPDATE settings SET enabled=1")
            night._annotate(items, db, root)
            with db:
                night._record(db, "2026-12-26", items[0], root)
            row = db.execute("SELECT * FROM items").fetchone()
            self.assertEqual(row["status"], "queued")
            self.assertIn("Risk 20 points", row["card"])
            again = fetch()
            night._annotate(again, db, root)
            self.assertEqual(ask.call_count, 1)
            self.assertEqual(scout.normalize(again[0]["card"]), scout.normalize(items[0]["card"]))


class Library(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_search_reads_only_the_library(self):
        for folder, name, text in (("01 - A", "Opening range", "# Opening range\n\nThe opening range is the first fifteen minutes of trading."),
                                   ("07 - Research Opportunities", "Scout sources and disagreements", "# Opening range\n\nOpening range opening range from strangers.")):
            (self.root / folder).mkdir()
            (self.root / folder / (name + ".md")).write_text(text, encoding="utf8")
        found = mnq_library.search("opening range", self.root)
        self.assertEqual([hit["title"] for hit in found], ["Opening range"])
        self.assertEqual(mnq_library.search("zebra", self.root), [])

    def test_handwritten_changes_are_never_overwritten(self):
        for body in ("first", "second"):
            mnq_library._publish(self.root, "x", "note", body)
        path = self.root / "x/note.md"
        self.assertTrue(path.read_text(encoding="utf8").endswith("second\n"))
        path.write_text(path.read_text(encoding="utf8") + "mine\n", encoding="utf8")
        with self.assertRaises(ValueError):
            mnq_library._publish(self.root, "x", "note", "third")
        self.assertIn("mine", path.read_text(encoding="utf8"))

    def test_only_plain_public_links_are_published(self):
        self.assertEqual(mnq_library.public_url("https://github.com/a/b?token=x"), "https://github.com/a/b")
        self.assertEqual(mnq_library.public_url("https://youtu.be/aB3_-567890"), "https://youtu.be/aB3_-567890")
        for url in ("http://github.com/a", "https://user@github.com/a", "https://evil.test/a", "https://github.com/a)b"):
            self.assertEqual(mnq_library.public_url(url), "")
