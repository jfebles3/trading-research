"""Exercise both discovery sources with temporary journals and no external services."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch
import json
import shutil

from tests.test_skeptic import walk
from trading_research import config, data
from trading_research.ai import research
from trading_research.backtest import skeptic
from trading_research.dashboard import server
from trading_research.discovery import pipeline, quant, registry
from trading_research.strategies import daily


class DiscoveryTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(config, "ADDED", self.root / "strategies.json"))
        self.enterContext(patch.object(skeptic, "LOG", self.root / "research.jsonl"))
        self.enterContext(patch.object(skeptic, "NOTES", self.root / "research.md"))
        self.enterContext(patch.object(data, "DATA", self.root / "logs/alpaca"))
        self.enterContext(patch.dict(pipeline.progress, {"results": []}, clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("trading_research.dashboard.market.client", side_effect=AssertionError("broker")))
        self.cfg = config.load()
        self.jobs = list(quant.library())

    def test_offline_catalog_is_finite_and_validated(self):
        self.assertEqual(len({j["id"] for j in self.jobs}), 6)
        self.assertEqual(quant.catalog(self.cfg, []), server.dispatch("research", {"catalog": True})["library"])
        ids = [j["id"] for j in self.jobs]
        for bad in (None, [], ids[:4], [ids[0], ids[0]], ["unknown"], [{"formula": "x"}]):
            with self.assertRaises(ValueError):
                server.dispatch("quant-run", {"ids": bad})
        with self.assertRaisesRegex(ValueError, "cache"):
            server.dispatch("quant-run", {"ids": ids[:1]})
        panel = walk(["SPY", "ABC"]).pivot(index="date", columns="symbol", values="close")
        for job in self.jobs:
            buy, sell = daily.signals(panel, job["spec"])
            self.assertEqual(buy.shape, sell.shape)
            self.assertEqual(job["settings"], len(skeptic.grid(job["spec"])))
        self.assertFalse(skeptic.history())

    def test_real_worker_on_isolated_synthetic_cache(self):
        # Child reloads the application from its cwd. Never write synthetic attempts into the real log.
        src = config.ROOT
        shutil.copytree(src / "trading_research", self.root / "trading_research",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(src / "config.toml", self.root / "config.toml")
        group = pipeline.group(self.cfg)
        other = self.cfg["study"]["other_group"][group]
        symbols = sorted(set(self.cfg["groups"][group] + self.cfg["groups"][other]))
        data.save(dict(provider=data.PROVIDER, symbols=symbols), walk(symbols).to_csv(index=False), "date,symbol\n")
        job = self.jobs[0]
        with patch.object(config, "ROOT", self.root):
            quant.batch(self.cfg, quant.select(self.cfg, [job["id"]]), Event())
        result, = pipeline.progress["results"]
        self.assertNotIn("error", result)
        self.assertEqual(pipeline.origin(result), "Local quant")
        self.assertNotIn("Locked years", {c["check"] for c in result["checks"]})
        self.assertEqual(len(result["settings"]), job["settings"])
        self.assertTrue((self.root / "logs/research.sqlite3").exists())
        self.assertFalse(registry.approved())

    def test_common_queue_stop_and_no_automatic_approval(self):
        stop = Event()

        def offline(name, spec, note, origin):
            stop.set()
            return dict(name=name, spec=spec, note=pipeline.tag(origin)+note, group=pipeline.group(self.cfg),
                        verdict="Robust", settings=[], checks=[])

        with patch.object(pipeline, "trial", offline):
            quant.batch(self.cfg, self.jobs[:2], stop)
        self.assertEqual(len(pipeline.progress["results"]), 1)
        self.assertEqual(list(research.candidates()), [self.jobs[0]["name"]])
        self.assertFalse(registry.approved())
        with self.assertRaisesRegex(ValueError, "waiting"):
            pipeline.submit(self.cfg, "Alias", self.jobs[0]["spec"], "", "", offline)
        with patch.dict(pipeline.progress, running=True), self.assertRaisesRegex(ValueError, "already going"):
            research.start(self.cfg)

    def test_source_tags_and_duplicate_protection_cross_generators(self):
        job = self.jobs[1]
        row = dict(name="AI idea", spec=job["spec"], verdict="Failed", note=pipeline.tag("Claude")+"study",
                   settings=["a", "b"], group=pipeline.group(self.cfg), checks=[])
        self.assertEqual(pipeline.origin(row), "Claude")
        self.assertEqual(pipeline.origin(dict(note="Older idea")), "Unattributed")
        with patch.object(skeptic, "history", return_value=[row]):
            with self.assertRaisesRegex(ValueError, "already tested"):
                quant.select(self.cfg, [job["id"]])
            self.assertEqual(research.state(self.cfg)["settings_count"], 2)
        self.assertEqual(registry.approved(), {})

    def test_concurrent_submissions_cannot_both_start_sweeps(self):
        job = self.jobs[0]
        def evaluate(name, spec, note):
            with self.assertRaisesRegex(RuntimeError, "Another research process"):
                pipeline.submit(self.cfg, name, spec, note, "", self.fail)
            return dict(verdict="Failed")
        pipeline.submit(self.cfg, job["name"], job["spec"], "", "", evaluate)
        pipeline.submit(self.cfg, job["name"], job["spec"], "", "", evaluate)

    def test_original_research_group_remains_supported(self):
        legacy = dict(self.cfg, ai={"research_group": "Sector ETFs"})
        legacy.pop("research", None)
        self.assertEqual(pipeline.group(legacy), "Sector ETFs")
        self.assertEqual(pipeline.group(dict(legacy, research={"group": "Asset classes"})), "Asset classes")
