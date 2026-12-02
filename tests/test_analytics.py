import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from market_replay.analytics import (
    aroon, average, macd, net_greeks, put_credit_spread, realized_volatility,
    relative_volume, stochastic_macd, volatility_slices,
)


class AnalyticsTests(unittest.TestCase):
    def test_macd_and_two_histogram_differences_match_hand_calculation(self):
        # EMA(2) for [1,2,1] is [1,5/3,11/9]. EMA(3) is [1,3/2,5/4].
        rows = macd([1, 2, 1], fast=2, slow=3, signal=2)
        expected = (-1 / 36, 1 / 54, -5 / 108, -11 / 108, -17 / 108)
        for observed, reference in zip(rows[-1], expected, strict=True):
            self.assertAlmostEqual(observed, reference)

    def test_macd_has_no_future_dependency_and_resets_across_gap(self):
        series = [3, 4, None, 3, 3, 2, 1]
        observed = macd(series, fast=2, slow=3, signal=2)
        self.assertEqual(observed[:5], macd(series[:5], fast=2, slow=3, signal=2))
        self.assertEqual(observed[2], (None,) * 5)
        self.assertEqual(observed[3], (0, 0, 0, None, None))

    def test_moving_average_variants(self):
        self.assertEqual(average([1, 4, 7], 2, "simple"), [None, 2.5, 5.5])
        self.assertEqual(average([1, 4, 7], 2, "weighted"), [None, 3, 6])
        self.assertEqual(average([1, 4, 7], 2, "wilders"), [None, 2.5, 4.75])
        self.assertEqual(average([1, 4, 7], 2, "hull"), [None, 5, 8])
        with self.assertRaises(ValueError):
            average([1, 4, 7], 0, "simple")

    def test_aroon_uses_recent_ties_and_full_window(self):
        self.assertEqual(aroon([2, 4, 4], [1, 2, 3], lookback=2), [None, None, (100.0, 0.0)])

    def test_stochastic_macd_flat_range_is_missing(self):
        self.assertEqual(stochastic_macd([4, 4, 4], [4, 4, 4], [4, 4, 4], lookback=2),
                         [(None, None), (None, None), (None, None)])

    def test_relative_volume_excludes_current_from_baseline(self):
        self.assertEqual(relative_volume([10, 20, 30], lookback=2), [None, None, 2])
        self.assertEqual(relative_volume([10, None, 30], lookback=2), [None, None, None])

    def test_realized_volatility_rejects_incomplete_return_window(self):
        values = realized_volatility([1, 2, 4, None, 8], lookback=2, periods_per_year=252)
        self.assertEqual(values, [None, None, 0, None, None])

    def test_iv_profiles_do_not_average_across_moneyness_or_missing_iv(self):
        surface = volatility_slices([("2026-12-18", 1, 25), ("2027-01-15", 1, 26),
                                     ("2026-12-18", 0.9, 30), ("2027-01-15", 0.9, None)])
        self.assertEqual(surface["term"][1], (("2026-12-18", 25), ("2027-01-15", 26)))
        self.assertEqual(surface["skew"]["2026-12-18"], ((0.9, 30), (1, 25)))

    def test_vertical_uses_bid_ask_fees_and_rejects_stale_quotes(self):
        now = datetime(2026, 12, 1, tzinfo=timezone.utc)
        shared = dict(underlying="DEMO", expiry="2026-12-18", multiplier=100, option_side="put",
                      deliverable="100 DEMO", as_of=now, realtime=True)
        short = dict(shared, strike=20, bid="1.25", ask="1.35")
        long = dict(shared, strike=17, bid="0.50", ask="0.60")
        result = put_credit_spread(short, long, now=now, max_quote_age=timedelta(seconds=2), total_fees="1.30")
        self.assertEqual(result, (Decimal("63.70"), Decimal("236.30")))
        with self.assertRaises(ValueError):
            put_credit_spread(short, long, now=now + timedelta(seconds=3),
                              max_quote_age=timedelta(seconds=2), total_fees="1.30")

    def test_net_greeks_preserve_direction_and_multiplier(self):
        full = {"delta": -.25, "gamma": .02, "theta": -.03, "vega": .04, "rho": .05}
        self.assertEqual(net_greeks([(-2, 100, full), (1, 100, full)])["delta"], Decimal("25"))
        with self.assertRaises(ValueError):
            net_greeks([(1, 100, {"delta": 0})])
