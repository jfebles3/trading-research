"""Paper runner, equal portfolio and AI forward trial. Offline: fake broker, fake model, synthetic prices."""
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

import pandas as pd

from tests.test_agent import FakeBroker
from trading_research import config
from trading_research.ai import picks
from trading_research.backtest import research, study
from trading_research.paper import runner

NOW = datetime(2026, 12, 14, 15, tzinfo=timezone.utc)  # Monday 10:00 New York, market open


def fill(name, side, symbol, qty, price, time="2026-11-20T15:00:00+00:00"):
    return dict(source=runner.SOURCE + name, side=side, symbol=symbol, filled_qty=qty, filled_price=price, time=time)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.object(runner, "RUNS", Path(tmp.name) / "runs.sqlite3"))
        self.enterContext(mock.patch.object(runner, "LEDGER", Path(tmp.name) / "ledger.jsonl"))
        self.cfg = config.load()
        self.cfg["paper"] = dict(strategies=["Crossover", "Breakout"], budget=5000)
        self.close = pd.DataFrame(100., index=pd.bdate_range(end="2026-12-11", periods=30),
                                  columns=["AAPL", "MSFT", "SPY"])
        self.buy = self.close.drop(columns="SPY").astype(bool) & False
        self.sell = self.buy.copy()
        self.enterContext(mock.patch.object(runner.daily, "signals", lambda close, spec: (self.buy, self.sell)))
        self.enterContext(mock.patch.object(runner, "prices", lambda cfg: self.close))
        self.enterContext(mock.patch.object(runner.data, "manifest", lambda: {"end": "2026-12-11"}))
        self.broker = FakeBroker()
        self.broker.lookup = mock.Mock(return_value=dict(order_id="1", broker_status="filled",
                                                         filled_qty=2, filled_price=100.))

    def test_books_from_own_fills(self):
        rows = [fill("Crossover", "buy", "AAPL", 4, 100.), fill("Crossover", "sell", "AAPL", 4, 110.),
                fill("Breakout", "buy", "MSFT", 3, 50.), dict(source="agent", side="buy", symbol="MSFT",
                                                               filled_qty=9, filled_price=1., time="2026-11-20")]
        books = runner.books(rows, ["Crossover", "Breakout"], 5000)
        self.assertEqual((books["Crossover"]["cash"], books["Crossover"]["qty"]), (2540., {}))
        self.assertEqual((books["Breakout"]["cash"], books["Breakout"]["qty"]), (2350., {"MSFT": 3}))

    def test_sizes_buys_and_keeps_exits_pending(self):
        self.buy.iloc[-1, 0] = True
        self.sell.loc["2026-12-01", "MSFT"] = True  # after the buy, so the exit is still owed
        result = runner.plan(self.cfg, self.close, [fill("Breakout", "buy", "MSFT", 3, 50.)], {})
        orders = {s["name"]: [(o["side"], o["symbol"], o["qty"]) for o in s["orders"]] for s in result["strategies"]}
        # int(10% of equity / (100 x 1.01 gap reserve x 1.0005 fee))
        self.assertEqual(orders, {"Crossover": [("buy", "AAPL", 2)], "Breakout": [("sell", "MSFT", 3), ("buy", "AAPL", 2)]})

    def test_pauses_block_buys_not_exits(self):
        self.buy.iloc[-1, 0] = True
        self.sell.iloc[-1, 1] = True
        rows = [fill("Breakout", "buy", "MSFT", 3, 50.)]
        strategy = runner.plan(self.cfg, self.close, rows, {"Crossover": (5000., False)})
        self.assertEqual([s["paused"] for s in strategy["strategies"]], [True, False])
        self.assertEqual(strategy["strategies"][0]["orders"], [])
        combined = runner.plan(self.cfg, self.close, rows, {runner.PORTFOLIO: (5000., True)})
        self.assertEqual([o["side"] for s in combined["strategies"] for o in s["orders"]], ["sell"])

    def test_sends_once_per_session(self):
        self.buy.iloc[-1, 0] = True
        self.broker.is_open = False
        with self.assertRaisesRegex(ValueError, "closed"):
            runner.send(self.broker, self.cfg, NOW)
        self.broker.is_open = True
        result = runner.send(self.broker, self.cfg, NOW)
        self.assertEqual(self.broker.submitted, [("AAPL", "buy", 2), ("AAPL", "buy", 2)])
        self.assertEqual([o["result"]["status"] for s in result["strategies"] for o in s["orders"]], ["submitted"] * 2)
        with self.assertRaisesRegex(ValueError, "already sent"):
            runner.send(self.broker, self.cfg, NOW)
        self.assertEqual(len(self.broker.submitted), 2)

    def test_unfinished_orders_stop_the_next_run(self):
        self.buy.iloc[-1, 0] = True
        self.broker.lookup.return_value = dict(order_id="1", broker_status="accepted")
        runner.send(self.broker, self.cfg, NOW)
        with mock.patch.object(runner.data, "manifest", lambda: {"end": "2026-12-14"}):
            with self.assertRaisesRegex(ValueError, "not final"):
                runner.send(self.broker, self.cfg, datetime(2026, 12, 15, 15, tzinfo=timezone.utc))

    def test_admission_changes_only_while_flat(self):
        self.buy.iloc[-1, 0] = True
        runner.send(self.broker, self.cfg, NOW)
        self.cfg["paper"]["strategies"] = ["Crossover"]
        with mock.patch.object(runner.data, "manifest", lambda: {"end": "2026-12-14"}):
            with self.assertRaisesRegex(ValueError, "holds nothing"):
                runner.send(self.broker, self.cfg, datetime(2026, 12, 15, 15, tzinfo=timezone.utc))

    def test_admission_must_name_strategies(self):
        self.cfg["paper"]["strategies"] = ["Missing"]
        with self.assertRaisesRegex(ValueError, "unique names"):
            runner.settings(self.cfg)
        self.cfg["paper"]["strategies"] = []
        with self.assertRaisesRegex(ValueError, "No strategies"):
            runner.send(self.broker, self.cfg, NOW)


class PortfolioTests(unittest.TestCase):
    def test_compare_adds_portfolio_with_combined_pause(self):
        plan = replace(study.study_plan(config.load(), "moderate"), bps=50, combined=0.0001)
        dates = pd.bdate_range("2020-01-01", periods=260)
        raw = pd.DataFrame([dict(date=d, symbol=s, open=100., high=110., low=80., close=100., volume=500)
                            for d in dates for s in ("AAPL", "MSFT", "SPY")])
        buy = pd.DataFrame(False, index=dates, columns=["AAPL", "MSFT"])
        buy.iloc[-10, 0] = buy.iloc[-5, 1] = True
        with mock.patch.object(research, "signals", lambda close, spec: (buy, buy & False)):
            _, summary, equity, orders = study.compare(raw, plan, ["AAPL", "MSFT", "SPY"],
                                                       members=["Crossover", "Breakout"])
        self.assertTrue(summary.set_index("rule").at["Equal portfolio", "paused"])
        self.assertEqual(equity["Equal portfolio"].iloc[0], plan.starting_cash)
        # Fees on the AAPL buys drop combined equity past the 0.01% pause, so neither book buys MSFT.
        books = orders[orders.rule == "Equal portfolio"].groupby("book").status.apply(list).to_dict()
        self.assertEqual(books, {"Breakout": ["filled", "portfolio pause"], "Crossover": ["filled", "portfolio pause"]})


class PickTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.object(picks, "DB", Path(tmp.name) / "picks.sqlite3"))
        self.cfg = config.load()
        self.symbols = picks.settings(self.cfg)[0]
        dates = pd.bdate_range(end="2026-12-11", periods=80)
        self.raw = pd.DataFrame([dict(date=d, symbol=s, open=100. + i, high=110. + i, low=90. + i, close=100. + i,
                                      volume=500) for i, d in enumerate(dates) for s in self.symbols])

    def test_parse_checks_symbols_and_count(self):
        self.assertEqual(picks.parse('Sure: {"picks": ["NVDA", "AAPL"], "reason": "Trend."}', self.symbols, 3),
                         (["AAPL", "NVDA"], "Trend."))
        for reply in ('{"picks": ["SPY"], "reason": "x"}', '{"picks": ["GME"], "reason": "x"}',
                      '{"picks": ["AAPL", "MSFT", "NVDA", "META"], "reason": "x"}', '{"picks": []}', "no json"):
            with self.assertRaises(ValueError):
                picks.parse(reply, self.symbols, 3)

    def test_one_pick_per_session_before_the_open(self):
        sent = []
        def model(text):
            sent.append(text)
            return '{"picks": ["AAPL"], "reason": "Momentum."}'
        before = datetime(2026, 12, 14, 13, tzinfo=timezone.utc)  # 08:00 New York
        with mock.patch.object(picks.data, "manifest", lambda: {"end": "2026-12-10"}):
            with self.assertRaisesRegex(ValueError, "2026-12-11"):
                picks.pick(self.cfg, before, model)
        with (mock.patch.object(picks.data, "manifest", lambda: {"end": "2026-12-11"}),
              mock.patch.object(picks.data, "source", lambda *a: self.raw),
              mock.patch.object(picks, "datetime", mock.Mock(now=lambda tz: before))):
            news = lambda symbols: [dict(time="2026-12-13T20:00:00Z", symbols=["AAPL"], headline="Apple beats")]
            self.assertEqual(picks.pick(self.cfg, before, model, news)["session"], "2026-12-14")
            with self.assertRaisesRegex(ValueError, "never redone"):
                picks.pick(self.cfg, before, model)
        self.assertIn("Next session: 2026-12-14", sent[0])
        self.assertIn("2026-12-13T20:00 [AAPL] Apple beats", sent[0])
        self.assertEqual([p["picks"] for p in picks.picks()], [["AAPL"]])

    def test_late_reply_does_not_count(self):
        before = datetime(2026, 12, 14, 14, 29, tzinfo=timezone.utc)
        with (mock.patch.object(picks.data, "manifest", lambda: {"end": "2026-12-11"}),
              mock.patch.object(picks.data, "source", lambda *a: self.raw),
              mock.patch.object(picks, "datetime", mock.Mock(now=lambda tz: NOW))):
            with self.assertRaisesRegex(ValueError, "after the 2026-12-14 open"):
                picks.pick(self.cfg, before, lambda text: '{"picks": [], "reason": "Cash."}')
        self.assertEqual(picks.picks(), [])

    def test_grade_open_to_open_with_missed_sessions_in_cash(self):
        self.cfg["trials"]["sessions"] = 3
        self.cfg["ai"]["min_trades"] = 1
        dates = sorted(self.raw.date.unique())
        saved = [dict(session=str(dates[-4].date()), picks=["AAPL"]), dict(session=str(dates[-2].date()), picks=[])]
        result = picks.grade(self.cfg, self.raw, saved)
        # AAPL opens at 176 then 177: one session held, one missed in cash, one deliberate cash
        fee = self.cfg["study"]["bps"] / 10000
        expected = 100 * ((177 / 176 - fee) * (1 - fee) - 1)
        self.assertEqual((result["sessions"], result["picks"], result["missed"]), (3, 2, 1))
        self.assertAlmostEqual(result["ai_pct"], expected, places=6)
        self.assertEqual((result["result"], result["trades"]), ("Failed", 1))  # the rising basket beat it
        self.cfg["ai"]["min_trades"] = 2
        self.assertEqual(picks.grade(self.cfg, self.raw, saved)["result"], "Inconclusive")
