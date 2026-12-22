"""Simulation books: allocation, limits, fees, partial fills, stale marks, restart and reconciliation by hand."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

from trading_research import config
from trading_research.backtest import books
from trading_research.backtest.books import DuplicateFill, Settings, Sim, Strategy
from trading_research.dashboard import server

BIG = 10 ** 9  # volume that never limits a fill


def settings(strategies, **over):
    base = dict(starting_cash_cents=1_000_000, gross_bps=10000, symbol_bps=10000, participation_bps=10000, strategies=strategies)
    return Settings(**{**base, **over})


def sim(strategies, prices, targets, **over):
    n = len(next(iter(prices.values())))
    dates = [f"2026-01-{d:02d}" for d in range(5, 5 + n)]
    volumes = {s: [BIG] * n for s in prices}
    return Sim(settings(strategies, **over), dates, prices, volumes).run(targets)


def stable(result):
    return {k: v for k, v in result.items() if k not in ("id", "created_utc")}


class Allocation(unittest.TestCase):
    def test_pro_rata_uses_largest_remainder_and_never_exceeds_wants(self):
        self.assertEqual(books.allocate([("A", 5), ("B", 3)], 4), [3, 1])  # floors 2 and 1, equal remainders, A first
        self.assertEqual(books.allocate([("A", 1), ("B", 1), ("C", 1)], 2), [1, 1, 0])
        self.assertEqual(books.allocate([("A", 400), ("B", 200)], 300), [200, 100])
        self.assertEqual(books.allocate([("A", 4), ("B", 3)], 100), [4, 3])
        self.assertEqual(books.allocate([("A", 4)], 0), [0])

    def test_equal_priority_conflict_splits_the_symbol_limit_pro_rata(self):
        # Symbol limit = 3000 bps x 1,000,000 = 300,000 = 300 shares at 1000. Each book wants 8000 bps x 500,000 / 1000 = 400.
        # 400 + 400 > 300: floor(400 x 300 / 800) = 150 each, nothing left over.
        s = sim((Strategy("A", 1, 5000), Strategy("B", 1, 5000)), {"X": [1000]},
                [{"A": {"X": 8000}, "B": {"X": 8000}}], symbol_bps=3000)
        got = {f["strategy"]: f for f in s.fills}
        for n in "AB":
            self.assertEqual((got[n]["requested_qty"], got[n]["filled_qty"], got[n]["status"], got[n]["reason"]),
                             (400, 150, "partial", "symbol_limit"))
            self.assertTrue(got[n]["competing"])
            self.assertEqual(s.cash[n], 500_000 - 150_000)
        self.assertEqual(s.sessions[0]["exposure"]["symbols"]["X"], 300_000)

    def test_priority_serves_the_first_book_in_full_and_the_second_gets_what_is_left(self):
        s = sim((Strategy("A", 1, 5000), Strategy("B", 2, 5000)), {"X": [1000]},
                [{"A": {"X": 8000}, "B": {"X": 8000}}], symbol_bps=5000)  # limit 500,000 = 500 shares; wants 400 and 400
        got = {f["strategy"]: f for f in s.fills}
        self.assertEqual((got["A"]["filled_qty"], got["A"]["status"], got["A"]["reason"]), (400, "filled", ""))
        self.assertEqual((got["B"]["filled_qty"], got["B"]["status"], got["B"]["reason"]), (100, "partial", "symbol_limit"))
        s = sim((Strategy("A", 1, 5000), Strategy("B", 2, 5000)), {"X": [1000]},
                [{"A": {"X": 8000}, "B": {"X": 8000}}], symbol_bps=3000)  # A takes all 300; nothing is left for B
        got = {f["strategy"]: f for f in s.fills}
        self.assertEqual((got["A"]["filled_qty"], got["B"]["filled_qty"], got["B"]["status"]), (300, 0, "rejected"))

    def test_gross_limit_binds_across_symbols(self):
        # Gross limit 5000 bps = 500,000. A buys 300 X (300,000) first by symbol order; B then has 200,000 = 100 Y at 2000.
        s = sim((Strategy("A", 1, 5000), Strategy("B", 1, 5000)), {"X": [1000], "Y": [2000]},
                [{"A": {"X": 6000}, "B": {"Y": 8000}}], gross_bps=5000)
        got = {f["strategy"]: f for f in s.fills}
        self.assertEqual(got["A"]["filled_qty"], 300)
        self.assertEqual((got["B"]["requested_qty"], got["B"]["filled_qty"], got["B"]["reason"]), (200, 100, "gross_limit"))
        self.assertEqual(s.sessions[0]["exposure"]["gross_cents"], 500_000)
        self.assertFalse(s.sessions[0]["exposure"]["over_gross"])

    def test_reserved_cash_caps_buys(self):
        # Reserve 2000 bps of a 500,000 book = 100,000 kept. Target 9000 bps wants 450 shares; cash above the reserve buys 400.
        s = sim((Strategy("A", 1, 5000, 2000),), {"X": [1000]}, [{"A": {"X": 9000}}])
        f = s.fills[0]
        self.assertEqual((f["requested_qty"], f["filled_qty"], f["reason"]), (450, 400, "cash_reserve"))
        book = s.sessions[0]["books"]["A"]
        self.assertEqual((book["cash_cents"], book["reserved_cents"], book["free_cents"]), (100_000, 100_000, 0))


class Fills(unittest.TestCase):
    def test_fees_round_half_up_and_come_out_of_the_book(self):
        st = settings((Strategy("A", 1, 5000),), fee_bps=25, per_order_cents=100)
        self.assertEqual([st.fee(n) for n in (0, 7021, 200, 40)], [0, 118, 101, 100])
        # 7021 x 25 bps = 17.5525 rounds to 18, plus 100 per order. Target 7021 / 500,000 bps buys 7 shares at 1003.
        s = sim((Strategy("A", 1, 5000),), {"X": [1003]}, [{"A": {"X": 141}}], fee_bps=25, per_order_cents=100)
        f = s.fills[0]
        self.assertEqual((f["filled_qty"], f["notional_cents"], f["fee_cents"]), (7, 7021, 118))
        self.assertEqual(s.cash["A"], 500_000 - 7021 - 118)
        self.assertEqual(s.fees["A"], 118)

    def test_partial_fill_cancels_the_remainder_instead_of_carrying_it(self):
        # Volume 2000 x 1000 bps = 200 shares. Wanted 400: fills 200, cancels 200.
        dates, prices = ["2026-01-05", "2026-01-06"], {"X": [1000, 1000]}
        s = Sim(settings((Strategy("A", 1, 5000),), participation_bps=1000), dates, prices, {"X": [2000, 2000]})
        s.step(0, {"A": {"X": 8000}})
        f = s.fills[0]
        self.assertEqual((f["requested_qty"], f["filled_qty"], f["status"], f["reason"]), (400, 200, "partial", "liquidity"))
        s.step(1, {})  # no new targets: the cancelled 200 are not retried
        self.assertEqual(len(s.fills), 1)
        self.assertEqual(s.pos["A"], {"X": 200})
        s2 = Sim(settings((Strategy("A", 1, 5000),), participation_bps=1000), dates, prices, {"X": [0, None]})
        s2.step(0, {"A": {"X": 8000}})
        self.assertEqual((s2.fills[0]["status"], s2.fills[0]["reason"]), ("rejected", "liquidity"))

    def test_liquidity_is_shared_between_books(self):
        s = Sim(settings((Strategy("A", 1, 5000), Strategy("B", 1, 5000)), participation_bps=1000), ["2026-01-05"],
                {"X": [1000]}, {"X": [3000]})  # 300 shares for both: wants 400 and 400 give 150 each
        s.step(0, {"A": {"X": 8000}, "B": {"X": 8000}})
        self.assertEqual([f["filled_qty"] for f in s.fills], [150, 150])

    def test_duplicate_fill_is_refused_and_changes_nothing(self):
        s = sim((Strategy("A", 1, 5000),), {"X": [1000, 1000]}, [{"A": {"X": 5000}}, {}])
        before = json.dumps([s.cash, s.pos, s.fees, s.fills], sort_keys=True)
        s.i = 1  # reopen only to prove the id check comes first
        with self.assertRaises(DuplicateFill):
            s.apply(dict(s.fills[0]))
        s.i = None
        self.assertEqual(json.dumps([s.cash, s.pos, s.fees, s.fills], sort_keys=True), before)
        self.assertEqual(books.reconcile(s)["status"], "ok")

    def test_apply_rejects_tampered_fills(self):
        base = Sim(settings((Strategy("A", 1, 5000),)), ["2026-01-05"], {"X": [1000]}, {"X": [BIG]})
        for change in (dict(fee_cents=1), dict(price_cents=999), dict(filled_qty=2, status="filled"), dict(strategy="Z"),
                       dict(side="sell"), dict(filled_qty=10 ** 6, requested_qty=10 ** 6, notional_cents=10 ** 9, status="filled"),
                       dict(reason="liquidity")):
            s = Sim(settings((Strategy("A", 1, 5000),)), ["2026-01-05"], {"X": [1000]}, {"X": [BIG]})
            s.open(0)
            rec = s.record("A", "X", "buy", 3, 3, 1000, "", False)
            with self.assertRaises(ValueError, msg=str(change)):
                s.apply({**rec, **change})
            self.assertEqual((s.cash["A"], s.pos["A"], s.fills), (500_000, {}, []))
        self.assertEqual(base.cash["A"], 500_000)


class Limits(unittest.TestCase):
    def test_mark_drift_reports_reserve_shortfall_without_phantom_cash(self):
        s = sim((Strategy("A", 1, 10000, 2000),), {"X": [1000, 2000]}, [{"A": {"X": 8000}}, {}])
        first, last = [row["books"]["A"] for row in s.sessions]
        self.assertEqual(first["reserve_shortfall_cents"], 0)
        self.assertEqual((last["reserved_cents"], last["free_cents"], last["reserve_shortfall_cents"]),
                         (200000, 0, 160000))
        self.assertEqual(books.reconcile(s)["status"], "ok")

    def test_fee_and_participation(self):
        strategies = (Strategy("A", 1, 10000),)
        with self.assertRaises(ValueError):
            settings(strategies, participation_bps=20000)
        s = sim(strategies, {"X": [9500, 1]}, [{"A": {"X": 10000}}, {"A": {}}],
                starting_cash_cents=10000, per_order_cents=500)
        self.assertEqual(s.fills[-1]["reason"], "unaffordable_fee")
        self.assertEqual(s.cash["A"], 0)
        self.assertEqual(books.reconcile(s)["status"], "ok")

    def test_replay_limits(self):
        for limits in [dict(participation_bps=1), dict(gross_bps=1), dict(symbol_bps=1), {}]:
            s = Sim(settings((Strategy("A", 1, 10000, 10000 if not limits else 0),), **limits),
                    ["2020-01-01"], {"X": [1000]}, {"X": [10]})
            s.open(0)
            with self.assertRaises(ValueError):
                s.apply(s.record("A", "X", "buy", 2, 2, 1000, "", False))


class Stale(unittest.TestCase):
    def test_stale_mark_is_flagged_blocks_trading_and_keeps_using_up_headroom(self):
        # X is priced on sessions 0 and 1 only. stale_after 2: age 2 on session 3 is missing, age 3 on session 4 is stale.
        # Gross limit 5000 bps = 500,000. A holds 400 X (400,000). On session 4 A tries to sell, but cannot without a price,
        # so B's 400 Y (400,000) is cut to the 100,000 of headroom: 100 shares.
        x = [1000, 1000, None, None, None]
        s = sim((Strategy("A", 1, 5000), Strategy("B", 2, 5000)), {"X": x, "Y": [1000] * 5},
                [{"A": {"X": 8000}}, {}, {}, {"A": {}}, {"A": {}, "B": {"Y": 8000}}], gross_bps=5000, stale_after=2)
        self.assertEqual([r["stale"] for r in s.sessions], [[], [], [], [], ["X"]])
        self.assertEqual([r["missing"] for r in s.sessions], [[], [], ["X"], ["X"], []])
        sell3, sell4 = (next(f for f in s.fills if f["session"] == i and f["side"] == "sell") for i in (3, 4))
        self.assertEqual((sell3["status"], sell3["reason"], sell3["filled_qty"]), ("rejected", "no_price", 0))
        self.assertEqual((sell4["status"], sell4["reason"]), ("rejected", "stale_mark"))
        buy = next(f for f in s.fills if f["strategy"] == "B")
        self.assertEqual((buy["requested_qty"], buy["filled_qty"], buy["reason"]), (400, 100, "gross_limit"))
        self.assertEqual(s.sessions[4]["exposure"]["symbols"], {"X": 400_000, "Y": 100_000})
        self.assertEqual(s.pos["A"], {"X": 400})
        self.assertEqual(books.reconcile(s)["status"], "ok")

    def test_never_priced_symbol_rejects_with_no_price(self):
        s = sim((Strategy("A", 1, 5000),), {"X": [None, 1000], "Y": [1000, 1000]}, [{"A": {"X": 5000}}, {}])
        self.assertEqual((s.fills[0]["status"], s.fills[0]["reason"], s.fills[0]["price_cents"]), ("rejected", "no_price", None))


class Reconciliation(unittest.TestCase):
    def three_sessions(self):
        # Fee: 10 bps half up plus 100 cents per fill. A 600,000, B 300,000, 100,000 unallocated. No limit binds.
        return sim((Strategy("A", 1, 6000), Strategy("B", 2, 3000)), {"X": [1000, 1100, 1050], "Y": [2000, 1900, 2100]},
                   [{"A": {"X": 5000}, "B": {"Y": 5000}}, {"B": {"Y": 5000}}, {"A": {"X": 0}, "B": {"Y": 0}}],
                   fee_bps=10, per_order_cents=100)

    def test_three_sessions_match_hand_calculated_balances(self):
        s = self.three_sessions()
        fills = {(f["session"], f["strategy"]): f for f in s.fills}
        # Session 0. A: 5000 bps x 600,000 = 300,000 -> 300 X at 1000. Fee 300,000 x 10 bps = 300 + 100 = 400.
        #   A cash 600,000 - 300,000 - 400 = 299,600. B: 150,000 -> 75 Y at 2000. Fee 150 + 100 = 250. B cash 149,750.
        #   Equity A 299,600 + 300,000 = 599,600 (pnl -400). B 149,750 + 150,000 = 299,750 (pnl -250).
        #   Account 100,000 + 599,600 + 299,750 = 999,350, fees 650.
        a0, b0 = fills[0, "A"], fills[0, "B"]
        self.assertEqual((a0["filled_qty"], a0["notional_cents"], a0["fee_cents"]), (300, 300_000, 400))
        self.assertEqual((b0["filled_qty"], b0["notional_cents"], b0["fee_cents"]), (75, 150_000, 250))
        r0 = s.sessions[0]
        self.assertEqual((r0["books"]["A"]["cash_cents"], r0["books"]["A"]["equity_cents"], r0["books"]["A"]["pnl_cents"]),
                         (299_600, 599_600, -400))
        self.assertEqual((r0["books"]["B"]["cash_cents"], r0["books"]["B"]["equity_cents"]), (149_750, 299_750))
        self.assertEqual((r0["equity_cents"], r0["fees_cents"]), (999_350, 650))
        # Session 1 (X 1100, Y 1900). B equity at open 149,750 + 75 x 1900 = 292,250. Target 146,125 -> 76 Y (77 would cost
        #   146,300). Buys 1: 1,900. Fee 1,900 x 10 bps = 1.9 -> 2, plus 100 = 102. B cash 149,750 - 1,900 - 102 = 147,748.
        #   A holds: 299,600 + 300 x 1100 = 629,600 (pnl +29,600). B 147,748 + 76 x 1900 = 292,148 (pnl -7,852).
        #   Account 100,000 + 629,600 + 292,148 = 1,021,748, fees 752.
        b1 = fills[1, "B"]
        self.assertEqual((b1["side"], b1["filled_qty"], b1["notional_cents"], b1["fee_cents"]), ("buy", 1, 1_900, 102))
        r1 = s.sessions[1]
        self.assertEqual((r1["books"]["A"]["equity_cents"], r1["books"]["B"]["equity_cents"]), (629_600, 292_148))
        self.assertEqual((r1["equity_cents"], r1["fees_cents"]), (1_021_748, 752))
        # Session 2 (X 1050, Y 2100). A sells 300: 315,000, fee 315 + 100 = 415, cash 299,600 + 315,000 - 415 = 614,185.
        #   B sells 76: 159,600, fee 159.6 -> 160 + 100 = 260, cash 147,748 + 159,600 - 260 = 307,088.
        #   Account 100,000 + 614,185 + 307,088 = 1,021,273 (pnl 21,273 = 14,185 + 7,088), fees 752 + 415 + 260 = 1,427.
        r2 = s.sessions[2]
        self.assertEqual((fills[2, "A"]["fee_cents"], fills[2, "B"]["fee_cents"]), (415, 260))
        self.assertEqual((r2["books"]["A"]["cash_cents"], r2["books"]["B"]["cash_cents"]), (614_185, 307_088))
        self.assertEqual((r2["equity_cents"], r2["fees_cents"]), (1_021_273, 1_427))
        self.assertEqual((s.pos["A"], s.pos["B"]), ({}, {}))
        result = books.build(s, synthetic=True, label="t", source_kind="synthetic")
        self.assertEqual(result["attribution"]["total_pnl_cents"], 21_273)
        # X round trip: 300 x (1050 - 1000) = 15,000 less fees 400 + 415 = 14,185. Y: 159,600 - 150,000 - 1,900 = 7,700 less
        #   fees 250 + 102 + 260 = 612 -> 7,088.
        self.assertEqual([(a["name"], a["pnl_cents"], a["gross_pnl_cents"], a["fees_cents"]) for a in result["attribution"]["strategies"]],
                         [("A", 14_185, 15_000, 815), ("B", 7_088, 7_700, 612)])
        self.assertEqual(result["reconciliation"]["status"], "ok")
        self.assertTrue(all(c["ok"] for c in result["reconciliation"]["checks"]))

    def test_reconciliation_catches_a_changed_balance_or_fee(self):
        for tamper in (lambda s: s.cash.__setitem__("A", s.cash["A"] + 1), lambda s: s.fees.__setitem__("B", 0),
                       lambda s: s.pos["A"].__setitem__("X", 1), lambda s: setattr(s, "unallocated", s.unallocated + 1),
                       lambda s: s.fills[0].__setitem__("fee_cents", 5)):
            s = self.three_sessions()
            tamper(s)
            self.assertEqual(books.reconcile(s)["status"], "mismatch")

    def test_correlation_of_identical_books_is_one_and_a_flat_book_has_none(self):
        s = sim((Strategy("A", 1, 3000), Strategy("B", 2, 3000), Strategy("C", 3, 3000)), {"X": [1000, 1100, 1000, 1200]},
                [{"A": {"X": 5000}, "B": {"X": 5000}}, {}, {}, {}])
        c = books.correlation(s)
        self.assertEqual(c["names"], ["A", "B", "C"])
        self.assertEqual(c["matrix"], [[1.0, 1.0, None], [1.0, 1.0, None], [None, None, None]])
        self.assertEqual(c["observations"], 4)


class Restart(unittest.TestCase):
    def inputs(self, n=80):
        return books.synthetic_inputs(5, n)

    def test_restart_from_a_saved_journal_reproduces_the_same_state_and_continues_identically(self):
        st, dates, prices, volumes, targets = self.inputs()
        full = Sim(st, dates, prices, volumes).run(targets)
        part = Sim(st, dates, prices, volumes)
        for i in range(37):
            part.step(i, targets[i])
        journal = json.loads(json.dumps(part.fills))  # as saved and loaded from disk
        back = Sim.restore(st, dates, prices, volumes, journal, 37)
        for attr in ("cash", "pos", "fees", "mark", "unallocated", "fills", "sessions"):
            self.assertEqual(getattr(back, attr), getattr(part, attr), attr)
        back.run(targets)
        self.assertEqual(json.dumps(back.sessions, sort_keys=True), json.dumps(full.sessions, sort_keys=True))
        self.assertEqual(back.fills, full.fills)
        self.assertEqual(books.reconcile(back), books.reconcile(full))

    def test_restoring_a_journal_with_a_repeated_or_foreign_record_fails(self):
        st, dates, prices, volumes, targets = self.inputs(30)
        part = Sim(st, dates, prices, volumes)
        for i in range(20):
            part.step(i, targets[i])
        with self.assertRaises(DuplicateFill):
            Sim.restore(st, dates, prices, volumes, part.fills + [part.fills[0]], 20)
        with self.assertRaises(ValueError):
            Sim.restore(st, dates, prices, volumes, part.fills, 5)
        bad = [dict(f, fee_cents=f["fee_cents"] + 1) if f["filled_qty"] else f for f in part.fills]
        with self.assertRaises(ValueError):
            Sim.restore(st, dates, prices, volumes, bad, 20)

    def test_sessions_run_in_order_one_at_a_time(self):
        st, dates, prices, volumes, targets = self.inputs(10)
        s = Sim(st, dates, prices, volumes)
        with self.assertRaises(ValueError):
            s.step(1, {})
        s.step(0, {})
        with self.assertRaises(ValueError):
            s.step(0, {})
        with self.assertRaises(ValueError):
            s.run(targets[:5])


class Inputs(unittest.TestCase):
    def test_demo_ranking_cannot_see_fill_or_future_prices(self):
        _, dates, prices, _, targets = books.synthetic_inputs(11, 31)
        self.assertNotIn("Momentum", targets[10])
        winner = next(iter(targets[15]["Momentum"]))
        prices[winner][15:] = [1] * 16
        changed = books._synthetic_targets(prices, len(dates))
        self.assertEqual(targets[:16], changed[:16])
        self.assertNotEqual(targets[20]["Momentum"], changed[20]["Momentum"])

    def test_bad_inputs_are_refused(self):
        one = (Strategy("A", 1, 5000),)
        d, v = ["2026-01-05", "2026-01-06"], {"X": [BIG, BIG]}
        for dates, prices, vols in ((d[::-1], {"X": [1, 1]}, v), (d, {"X": [1.5, 1]}, v), (d, {"X": [1]}, v), (d, {"X": [0, 1]}, v),
                                    (d, {"X": [1, 1]}, {"Y": [1, 1]}), (d, {"X": [1, 1]}, {"X": [-1, 1]}), ([], {"X": []}, {"X": []})):
            with self.assertRaises(ValueError, msg=str(prices)):
                Sim(settings(one), dates, prices, vols)
        for strategies, over in (((Strategy("A", 1, 6000), Strategy("B", 1, 5000)), {}), ((Strategy("A", 1, 5000),) * 2, {}),
                                 (one, dict(gross_bps=1.5)), (one, dict(fee_bps=-1)), (one, dict(participation_bps=0)), ((), {})):
            with self.assertRaises(ValueError):
                settings(strategies, **over)
        s = Sim(settings(one), d, {"X": [1000, 1000]}, v)
        for targets in ({"Z": {"X": 100}}, {"A": {"Q": 100}}, {"A": {"X": 10001}}, {"A": {"X": 1.5}}, {"A": {"X": 6000, "Y": 5000}}):
            with self.assertRaises(ValueError, msg=str(targets)):
                s.step(0, targets)
            s.i = None
            s.mark, s.sessions = {}, []

    def test_unallocated_cash_and_rounding_stay_in_the_account(self):
        s = Sim(settings((Strategy("A", 1, 3333), Strategy("B", 1, 3333)), starting_cash_cents=1_000_001), ["2026-01-05"],
                {"X": [1000]}, {"X": [BIG]}).run([{}])
        self.assertEqual(s.capital, {"A": 333_300, "B": 333_300})
        self.assertEqual(s.unallocated, 1_000_001 - 666_600)
        self.assertEqual(s.sessions[0]["equity_cents"], 1_000_001)


class Result(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        st, dates, prices, volumes, targets = books.synthetic_inputs(11)
        cls.inputs = (st, dates, prices, volumes, targets)
        cls.result = books.run(*cls.inputs, synthetic=True, label="test", source_kind="synthetic", seed=11)

    def test_demo_exercises_every_rule_and_balances_to_the_cent(self):
        r = self.result
        self.assertEqual(r["reconciliation"]["status"], "ok")
        self.assertTrue(all(s["recon_diff_cents"] == 0 for s in r["sessions"]))
        self.assertGreater(r["summary"]["conflicts"], 0)
        self.assertTrue({"liquidity", "gross_limit", "stale_mark", "no_price", "symbol_limit"} <= set(r["summary"]["reasons"]))
        self.assertEqual(sum(a["pnl_cents"] for a in r["attribution"]["strategies"]), r["attribution"]["total_pnl_cents"])
        self.assertEqual(r["summary"]["orders"], len(r["fills"]))
        self.assertTrue(any(s["stale"] for s in r["sessions"]))
        for s in r["sessions"]:
            for b in s["books"].values():
                self.assertEqual(b["cash_cents"], b["reserved_cents"] + b["free_cents"])
                self.assertGreaterEqual(b["free_cents"], 0)

    def test_same_seed_same_result_and_the_seed_matters(self):
        again = books.run(*self.inputs, synthetic=True, label="test", source_kind="synthetic", seed=11)
        self.assertEqual(stable(again), stable(self.result))
        other = books.run(*books.synthetic_inputs(12), synthetic=True, label="test", source_kind="synthetic", seed=12)
        self.assertNotEqual(stable(other)["sessions"], stable(self.result)["sessions"])

    def test_strict_json(self):
        json.dumps(self.result, allow_nan=False)
        bad = {**self.result, "id": "bad", "correlation": dict(names=[], matrix=[[float("nan")]], observations=1)}
        with TemporaryDirectory() as tmp, self.assertRaises(ValueError):
            books.save(bad, tmp)

    def test_books_never_import_the_paper_path_or_a_broker(self):
        code = ("import sys; import trading_research.backtest.books; "
                "bad = [m for m in sys.modules if m.startswith(('trading_research.paper', 'trading_research.broker', "
                "'trading_research.market', 'alpaca'))]; print(bad); sys.exit(1 if bad else 0)")
        done = subprocess.run([sys.executable, "-c", code], cwd=config.ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        text = Path(books.__file__).read_text(encoding="utf8")
        for name in ("trading_research.paper", "alpaca", "broker", "requests", "urllib"):
            self.assertNotIn("import " + name, text)
            self.assertNotIn("from " + name, text)


class Storage(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(mock.patch.object(books, "LOGS", self.root))
        self.result = books.run(*books.synthetic_inputs(3, 30), synthetic=True, label="test", source_kind="synthetic", seed=3)
        self.replay = {**self.result, "synthetic": False, "id": self.result["id"].replace("-synthetic-", "-run-"),
                       "source": dict(self.result["source"], kind="replay", id="fixture", seed=None)}

    def test_save_is_atomic_and_never_rewrites(self):
        path = books.save(self.result)
        self.assertEqual(path.parent, self.root / "synthetic" / "books")
        self.assertEqual(json.loads(path.read_text(encoding="utf8")), self.result)
        with self.assertRaises(ValueError):
            books.save(self.result)
        self.assertEqual([p.name for p in path.parent.iterdir()], [path.name])
        self.assertEqual(books.save(self.replay).parent, self.root / "books")

    def test_synthetic_mislabeling_and_duplicate_ids_are_refused(self):
        for changed in (dict(synthetic=False), dict(id="../other"), dict(source=self.replay["source"])):
            with self.assertRaises(ValueError):
                books.save(dict(self.result, **changed))
        path = books.save(self.result)
        second = self.root / "books" / path.name
        second.parent.mkdir()
        second.write_bytes(path.read_bytes())
        self.assertEqual(books.runs(), dict(runs=[], corrupt=2))
        with self.assertRaises(ValueError):
            books.load(path.stem)
        second.unlink()
        path.write_text(json.dumps(dict(self.result, synthetic=False)))
        self.assertEqual(books.runs(), dict(runs=[], corrupt=1))
        with self.assertRaises(ValueError):
            books.load(path.stem)

    def test_load_matches_listed_ids_only(self):
        books.save(self.result)
        self.assertEqual(books.load(self.result["id"]), self.result)
        for key in ("missing", "../research", "..\\..\\x", self.result["id"] + ".json", ""):
            with self.assertRaises(ValueError, msg=key):
                books.load(key)

    def test_listing_orders_real_first_and_counts_unreadable_files(self):
        self.assertEqual(books.runs(), dict(runs=[], corrupt=0))
        books.save(self.result)
        books.save(self.replay)
        listing = books.runs()["runs"]
        self.assertEqual([r["synthetic"] for r in listing], [False, True])
        self.assertEqual(set(listing[0]), {"id", "created_utc", "synthetic", "label", "sessions", "strategies", "reconciliation"})
        target = self.root / "synthetic" / "books"
        (target / "broken.json").write_text("{not json", encoding="utf8")
        (target / "partial.json").write_text(json.dumps({"id": "partial"}), encoding="utf8")
        (target / "list.json").write_text("[]", encoding="utf8")
        self.assertEqual(server.dispatch("books-runs", {})["corrupt"], 3)

    def test_server_actions_are_read_only_and_match_ids(self):
        self.assertEqual(server.dispatch("books-runs", {}), dict(runs=[], corrupt=0))
        with self.assertRaises(ValueError):
            server.dispatch("books-run", {"id": "missing"})
        books.save(self.result)
        self.assertEqual(server.dispatch("books-runs", {})["runs"][0]["id"], self.result["id"])
        self.assertEqual(server.dispatch("books-run", {"id": self.result["id"]}), self.result)
        with self.assertRaises(ValueError):
            server.dispatch("books-run", {"id": "../../config"})


if __name__ == "__main__":
    unittest.main()
