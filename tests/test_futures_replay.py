from datetime import datetime, timezone
import unittest

from trading_research.futures.replay import Bar, replay


UTC = timezone.utc


def bar(minute, symbol, open_, high, low, close):
    return Bar(datetime(2027, 1, 4, 14, minute, tzinfo=UTC), symbol,
               open_, high, low, close)


def run(bars, targets, **kwargs):
    defaults = dict(cutoff=bars[-1].at, starting_cents=100_000,
                    margin_cents=10_000, fee_cents=25,
                    slippage_ticks=0, spread_ticks=0)
    defaults.update(kwargs)
    return replay(bars, targets, **defaults)


class FuturesReplayTests(unittest.TestCase):
    def test_mnq_long_next_open_and_cutoff_exit_uses_integer_cash_ledger(self):
        bars = [bar(0, "MNQH27", 100, 104, 99, 103),
                bar(1, "MNQH27", 105, 108, 104, 107),
                bar(2, "MNQH27", 111, 112, 110, 111)]
        out = run(bars, [1, 0, 0])
        self.assertEqual(out["fills"], [
            {"at": bars[1].at.isoformat(), "symbol": "MNQH27", "quantity": 1,
             "price_ticks": 105, "fee_cents": 25, "balance_cents": 99_975},
            {"at": bars[2].at.isoformat(), "symbol": "MNQH27", "quantity": -1,
             "price_ticks": 111, "fee_cents": 25, "balance_cents": 100_250},
        ])
        self.assertEqual(out["net_cents"], 250)  # six ticks x 50 cents less two fees
        self.assertEqual(out["marks"][-1], {
            "at": "2027-01-04T14:03:00+00:00", "equity_cents": 100_250,
            "margin_cents": 0, "available_cents": 100_250, "position": 0,
        })

    def test_mgc_short_and_adverse_spread_slippage_accounting(self):
        bars = [bar(0, "MGCJ27", 200, 202, 198, 201),
                bar(1, "MGCJ27", 195, 197, 193, 194),
                bar(2, "MGCJ27", 190, 192, 189, 191)]
        out = run(bars, [-1, 0, 0], fee_cents=50, slippage_ticks=1, spread_ticks=2)
        # Full 2 tick spread is split as one adverse tick per side; plus one slip.
        self.assertEqual([f["price_ticks"] for f in out["fills"]], [193, 192])
        self.assertEqual([f["quantity"] for f in out["fills"]], [-1, 1])
        self.assertEqual(out["net_cents"], 0)

    def test_gap_is_filled_at_next_bar_open_not_signal_close(self):
        bars = [bar(0, "MNQH27", 100, 103, 99, 102),
                bar(1, "MNQH27", 120, 123, 119, 122),
                bar(2, "MNQH27", 121, 123, 120, 122)]
        out = run(bars, [1, 0, 0], fee_cents=0)
        self.assertEqual(out["fills"][0]["price_ticks"], 120)
        self.assertEqual(out["fills"][1]["price_ticks"], 121)
        self.assertEqual(out["net_cents"], 50)

    def test_entry_fails_closed_when_margin_or_fees_are_unaffordable(self):
        bars = [bar(0, "MGCJ27", 100, 102, 99, 101),
                bar(1, "MGCJ27", 101, 103, 100, 102),
                bar(2, "MGCJ27", 102, 104, 101, 103)]
        with self.assertRaisesRegex(ValueError, "margin"):
            run(bars, [1, 0, 0], margin_cents=100_001)
        with self.assertRaisesRegex(ValueError, "available cash"):
            run(bars, [1, 0, 0], starting_cents=10, margin_cents=1, fee_cents=11)

    def test_reversal_requires_margin_for_new_signed_position(self):
        bars = [bar(0, "MNQH27", 100, 102, 99, 101),
                bar(1, "MNQH27", 101, 103, 100, 102),
                bar(2, "MNQH27", 100, 101, 99, 100),
                bar(3, "MNQH27", 99, 100, 98, 99)]
        # The first fill leaves 99,975. Closing the long and opening the short
        # loses one tick and costs two fees, leaving 99,875 before the cutoff.
        result = run(bars, [1, -1, -1, 0], margin_cents=99_875)
        self.assertEqual([f["quantity"] for f in result["fills"]], [1, -2, 1])
        self.assertEqual(result["fills"][1]["balance_cents"], 99_875)
        self.assertEqual(result["net_cents"], -100)
        with self.assertRaisesRegex(ValueError, "post-fill initial margin"):
            run(bars, [1, -1, -1, 0], margin_cents=99_876)

    def test_missing_cutoff_open_fails_closed(self):
        bars = [bar(0, "MNQH27", 100, 102, 99, 101),
                bar(1, "MNQH27", 101, 103, 100, 102)]
        with self.assertRaisesRegex(ValueError, "missing cutoff open"):
            replay(bars, [1, 0], cutoff=datetime(2027, 1, 4, 14, 2, tzinfo=UTC),
                   starting_cents=100_000, margin_cents=10_000, fee_cents=0,
                   slippage_ticks=0, spread_ticks=0)

    def test_discontinuous_grid_and_breached_open_equity_fail_closed(self):
        gap = [bar(0, "MNQH27", 100, 102, 99, 101),
               bar(2, "MNQH27", 101, 103, 100, 102)]
        with self.assertRaisesRegex(ValueError, "continuous one-minute"):
            run(gap, [1, 0])

        underwater = [bar(0, "MNQH27", 100, 102, 99, 101),
                      bar(1, "MNQH27", 101, 101, 1, 1),
                      bar(2, "MNQH27", 102, 104, 101, 103)]
        with self.assertRaisesRegex(ValueError, "open equity fell below"):
            run(underwater, [1, 0, 0], fee_cents=0, margin_cents=96_000)

    def test_rejects_naive_time_off_tick_types_and_mixed_symbols(self):
        bars = [bar(0, "MNQH27", 100, 102, 99, 101),
                bar(1, "MNQH27", 101, 103, 100, 102)]
        bad = [Bar(bars[0].at.replace(tzinfo=None), "MNQH27", 100, 102, 99, 101), bars[1]]
        with self.assertRaisesRegex(ValueError, "UTC"):
            run(bad, [1, 0])
        off_minute = bars[1].at.replace(second=1)
        with self.assertRaisesRegex(ValueError, "whole minute"):
            replay([bars[0], Bar(off_minute, "MNQH27", 101, 103, 100, 102)], [1, 0],
                   cutoff=off_minute, starting_cents=100_000, margin_cents=10_000,
                   fee_cents=0, slippage_ticks=0, spread_ticks=0)
        with self.assertRaisesRegex(ValueError, "integer ticks"):
            run([bars[0], Bar(bars[1].at, "MNQH27", 101.5, 103, 100, 102)], [1, 0])
        with self.assertRaisesRegex(ValueError, "one dated symbol"):
            run([bars[0], Bar(bars[1].at, "MGCJ27", 101, 103, 100, 102)], [1, 0])


if __name__ == "__main__":
    unittest.main()
