from __future__ import annotations

import math
import unittest
from datetime import date, datetime, timedelta, timezone
from statistics import stdev

from stockagent.market import (
    OhlcvBar,
    OptionContract,
    SelectedOptionExpirations,
    compute_options_expiration_summary,
    compute_options_sentiment,
    compute_price_volume_summary,
    select_option_expirations,
)


def _trading_dates(start: date, count: int) -> list[date]:
    days: list[date] = []
    current = start
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return days


class PriceVolumeMetricsTest(unittest.TestCase):
    def test_computes_full_metrics_without_mutating_input_bars(self) -> None:
        dates = _trading_dates(date(2025, 10, 1), 270)
        bars: list[OhlcvBar] = []
        for idx, trade_date in enumerate(dates):
            # Mild trend with periodic oscillation so drawdowns and volatility are non-zero.
            close = 100.0 + idx * 0.25 + (6.0 if idx % 10 < 5 else -4.0)
            bars.append(
                OhlcvBar(
                    trade_date=trade_date,
                    open=close - 0.5,
                    high=close + 2.0,
                    low=close - 2.0,
                    close=close,
                    volume=1_000_000 if idx < 250 else 2_000_000,
                )
            )
        # Provide unsorted input with a duplicate date to verify deterministic sorting/dedupe.
        shuffled = list(reversed(bars))
        shuffled.append(bars[-1])
        snapshot_before = list(shuffled)

        summary = compute_price_volume_summary(" aapl ", shuffled)

        self.assertEqual(shuffled, snapshot_before)
        self.assertEqual(summary.ticker, "AAPL")
        self.assertEqual(summary.as_of_date, bars[-1].trade_date)
        self.assertEqual(summary.latest_close, bars[-1].close)
        self.assertEqual(summary.observation_count, len(bars))
        self.assertIsNotNone(summary.fifty_two_week_high)
        self.assertIsNotNone(summary.fifty_two_week_low)
        self.assertIsNotNone(summary.fifty_two_week_position)
        assert summary.fifty_two_week_position is not None
        self.assertGreaterEqual(summary.fifty_two_week_position, 0.0)
        self.assertLessEqual(summary.fifty_two_week_position, 1.0)

        for value in (
            summary.return_1m,
            summary.return_3m,
            summary.return_6m,
            summary.return_1y,
        ):
            self.assertIsNotNone(value)
        for drawdown in (
            summary.max_drawdown_1m,
            summary.max_drawdown_3m,
            summary.max_drawdown_6m,
            summary.max_drawdown_1y,
        ):
            self.assertIsNotNone(drawdown)
            assert drawdown is not None
            self.assertLessEqual(drawdown, 0.0)

        # Last 20 bars all have volume 2_000_000; prior 40 bars have 1_000_000.
        self.assertEqual(summary.avg_volume_10d, 2_000_000.0)
        self.assertEqual(summary.avg_volume_20d, 2_000_000.0)
        expected_avg_60d = (20 * 2_000_000 + 40 * 1_000_000) / 60
        self.assertAlmostEqual(summary.avg_volume_60d or 0.0, expected_avg_60d)
        self.assertAlmostEqual(summary.latest_volume_to_20d_avg or 0.0, 1.0)
        self.assertAlmostEqual(
            summary.volume_ratio_20d_to_60d or 0.0,
            2_000_000.0 / expected_avg_60d,
        )

        # Verify exact 60D & 252D annualized log-return volatility.
        closes = [bar.close for bar in bars if bar.close is not None]
        log_returns_60 = [
            math.log(c2 / c1)
            for c1, c2 in zip(closes[-61:-1], closes[-60:], strict=False)
        ]
        log_returns_252 = [
            math.log(c2 / c1)
            for c1, c2 in zip(closes[-253:-1], closes[-252:], strict=False)
        ]
        self.assertAlmostEqual(
            summary.volatility_60d or 0.0,
            stdev(log_returns_60) * math.sqrt(252),
        )
        self.assertAlmostEqual(
            summary.volatility_252d or 0.0,
            stdev(log_returns_252) * math.sqrt(252),
        )

    def test_handles_empty_single_bar_and_insufficient_samples(self) -> None:
        empty = compute_price_volume_summary("AAPL", [])
        self.assertEqual(empty.ticker, "AAPL")
        self.assertEqual(empty.observation_count, 0)
        self.assertIsNone(empty.as_of_date)
        self.assertIsNone(empty.latest_close)
        self.assertIsNone(empty.fifty_two_week_position)
        self.assertIsNone(empty.return_1m)
        self.assertIsNone(empty.avg_volume_10d)
        self.assertIsNone(empty.avg_volume_20d)
        self.assertIsNone(empty.volatility_60d)

        single = compute_price_volume_summary(
            "AAPL",
            [
                OhlcvBar(
                    trade_date=date(2026, 11, 20),
                    high=105.0,
                    low=95.0,
                    close=100.0,
                    volume=500_000,
                )
            ],
        )
        self.assertEqual(single.observation_count, 1)
        self.assertEqual(single.latest_close, 100.0)
        self.assertIsNone(single.fifty_two_week_position)
        self.assertIsNone(single.return_1m)
        self.assertIsNone(single.max_drawdown_1m)
        self.assertIsNone(single.avg_volume_20d)
        self.assertIsNone(single.volatility_60d)

        # 15 trading days (~21 calendar days): enough for 10D volume, insufficient for 1M/20D/60D.
        short_bars = [
            OhlcvBar(trade_date=d, close=100.0 + i, volume=100_000)
            for i, d in enumerate(_trading_dates(date(2026, 11, 1), 15))
        ]
        short = compute_price_volume_summary("AAPL", short_bars)
        self.assertEqual(short.observation_count, 15)
        self.assertIsNotNone(short.fifty_two_week_position)
        self.assertIsNone(short.return_1m)
        self.assertIsNone(short.max_drawdown_1m)
        self.assertEqual(short.avg_volume_10d, 100_000.0)
        self.assertIsNone(short.avg_volume_20d)
        self.assertIsNone(short.avg_volume_60d)
        self.assertIsNone(short.volatility_60d)
        self.assertIsNone(short.volatility_252d)

        # 5 trading days: insufficient even for 10D average volume.
        tiny_bars = short_bars[:5]
        tiny = compute_price_volume_summary("AAPL", tiny_bars)
        self.assertIsNone(tiny.avg_volume_10d)

    def test_handles_trading_halts_missing_days_and_exact_drawdown(self) -> None:
        # Sparse bars with a 20-day halt gap inside the 1M window.
        bars = [
            OhlcvBar(trade_date=date(2026, 9, 1), close=100.0, volume=100),
            OhlcvBar(trade_date=date(2026, 9, 25), close=120.0, volume=150),
            OhlcvBar(trade_date=date(2026, 10, 1), close=125.0, volume=200),
            # 20-day halt gap before next bar
            OhlcvBar(trade_date=date(2026, 10, 22), close=90.0, volume=300),
            OhlcvBar(trade_date=date(2026, 11, 1), close=108.0, volume=250),
        ]

        summary = compute_price_volume_summary("HALT", bars)

        # 1M cutoff is 2026-10-02 -> anchor is 2026-10-01 (close=125.0).
        self.assertAlmostEqual(summary.return_1m or 0.0, (108.0 - 125.0) / 125.0)
        # Peak in 1M window is 125.0, trough is 90.0 -> drawdown = -35 / 125 = -0.28.
        self.assertAlmostEqual(summary.max_drawdown_1m or 0.0, (90.0 - 125.0) / 125.0)
        # Total span is 61 days -> 3M / 6M / 1Y unavailable.
        self.assertIsNone(summary.return_3m)
        self.assertIsNone(summary.return_6m)
        self.assertIsNone(summary.return_1y)

    def test_handles_flat_prices_and_zero_volumes_safely(self) -> None:
        dates = _trading_dates(date(2026, 6, 1), 65)
        bars = [
            OhlcvBar(
                trade_date=d,
                open=50.0,
                high=50.0,
                low=50.0,
                close=50.0,
                volume=0,
            )
            for d in dates
        ]

        summary = compute_price_volume_summary("FLAT", bars)

        self.assertIsNone(summary.fifty_two_week_position)
        self.assertEqual(summary.return_1m, 0.0)
        self.assertEqual(summary.max_drawdown_1m, 0.0)
        self.assertEqual(summary.avg_volume_20d, 0.0)
        self.assertEqual(summary.avg_volume_60d, 0.0)
        self.assertIsNone(summary.latest_volume_to_20d_avg)
        self.assertIsNone(summary.volume_ratio_20d_to_60d)
        self.assertEqual(summary.volatility_60d, 0.0)

    def test_rejects_blank_ticker(self) -> None:
        with self.assertRaisesRegex(ValueError, "non-empty"):
            compute_price_volume_summary("  ", [])


class OptionsSentimentMetricsTest(unittest.TestCase):
    def test_select_option_expirations_picks_weekly_friday_and_30d_skipping_0dte_and_dailies(
        self,
    ) -> None:
        # Monday with daily expirations (like SPY/QQQ): skips 0DTE Mon & Tue-Thu dailies,
        # picks Fri 2026-12-04 for weekly and 2026-12-31 (31 DTE) for monthly_30d.
        mon_selected = select_option_expirations(
            [
                "2026-11-27",
                "2026-11-30",
                "bad-date",
                "2026-12-01",
                "2026-12-02",
                "2026-12-03",
                "2026-12-04",
                "2026-12-11",
                "2026-12-18",
                "2026-12-31",
                "2027-01-15",
            ],
            reference_date=date(2026, 11, 30),
        )
        self.assertEqual(
            mon_selected,
            SelectedOptionExpirations(
                weekly=date(2026, 12, 4),
                monthly_30d=date(2026, 12, 31),
            ),
        )

        # Thursday normal week: Friday (1 DTE) is still current week and not 0DTE.
        thu_selected = select_option_expirations(
            ["2026-12-03", "2026-12-04", "2026-12-11", "2027-01-01", "2027-01-15"],
            reference_date=date(2026, 12, 3),
        )
        self.assertEqual(
            thu_selected,
            SelectedOptionExpirations(
                weekly=date(2026, 12, 4),
                monthly_30d=date(2027, 1, 1),
            ),
        )

        # Friday (0DTE excluded) and weekend (Sat/Sun): rolls to upcoming Friday,
        # skipping Monday daily contracts like 2026-11-30.
        for ref_date in (date(2026, 11, 27), date(2026, 11, 28), date(2026, 11, 29)):
            with self.subTest(reference_date=ref_date):
                selected = select_option_expirations(
                    [
                        "2026-11-27",
                        "2026-11-30",
                        "2026-12-01",
                        "2026-12-04",
                        "2026-12-11",
                        "2026-12-18",
                        "2026-12-31",
                        "2027-01-15",
                    ],
                    reference_date=ref_date,
                )
                self.assertEqual(
                    selected,
                    SelectedOptionExpirations(
                        weekly=date(2026, 12, 4),
                        monthly_30d=date(2026, 12, 31),
                    ),
                )

    def test_select_option_expirations_handles_holidays_monthly_only_ties_and_bounds(
        self,
    ) -> None:
        # Holiday-shortened week (e.g. Good Friday 2026-04-03 closed; expiry on Thu 2026-04-02).
        mon_holiday = select_option_expirations(
            ["2026-03-30", "2026-04-01", "2026-04-02", "2026-04-10", "2026-05-01"],
            reference_date=date(2026, 3, 30),
        )
        self.assertEqual(
            mon_holiday,
            SelectedOptionExpirations(
                weekly=date(2026, 4, 2),
                monthly_30d=date(2026, 5, 1),
            ),
        )
        # On holiday-shifted expiration Thursday itself, 0DTE is skipped -> rolls to next week.
        thu_holiday = select_option_expirations(
            ["2026-04-02", "2026-04-10", "2026-05-01"],
            reference_date=date(2026, 4, 2),
        )
        self.assertEqual(
            thu_holiday,
            SelectedOptionExpirations(
                weekly=date(2026, 4, 10),
                monthly_30d=date(2026, 5, 1),
            ),
        )

        # Monthly-only stock outside expiration week: weekly is None, monthly_30d selected.
        monthly_only = select_option_expirations(
            ["2026-12-18", "2027-01-15", "2027-02-19"],
            reference_date=date(2026, 11, 29),
        )
        self.assertEqual(
            monthly_only,
            SelectedOptionExpirations(
                weekly=None,
                monthly_30d=date(2026, 12, 18),
            ),
        )

        # Monthly-only stock during expiration week: distinct weekly & next-month 30d.
        monthly_exp_week = select_option_expirations(
            ["2026-12-18", "2027-01-15", "2027-02-19"],
            reference_date=date(2026, 12, 14),
        )
        self.assertEqual(
            monthly_exp_week,
            SelectedOptionExpirations(
                weekly=date(2026, 12, 18),
                monthly_30d=date(2027, 1, 15),
            ),
        )

        # Equidistant from 30 DTE (25 DTE vs 35 DTE): deterministically prefers >= 30 DTE.
        tie = select_option_expirations(
            ["2026-12-24", "2027-01-03"],
            reference_date=date(2026, 11, 29),
        )
        self.assertEqual(
            tie,
            SelectedOptionExpirations(weekly=None, monthly_30d=date(2027, 1, 3)),
        )

        # Only short-dated (< 14 DTE): weekly selected, monthly_30d is None.
        short_only = select_option_expirations(
            ["2026-12-04", "2026-12-11"],
            reference_date=date(2026, 11, 29),
        )
        self.assertEqual(
            short_only,
            SelectedOptionExpirations(weekly=date(2026, 12, 4), monthly_30d=None),
        )

        # Only 0DTE/past or far-dated (> 60 DTE): both None.
        self.assertEqual(
            select_option_expirations(
                ["2026-11-27", "2026-11-28"],
                reference_date=date(2026, 11, 28),
            ),
            SelectedOptionExpirations(),
        )
        self.assertEqual(
            select_option_expirations(
                ["2027-03-19"],
                reference_date=date(2026, 11, 28),
            ),
            SelectedOptionExpirations(),
        )

    def test_compute_options_sentiment_aggregates_weekly_and_monthly_30d(self) -> None:
        weekly_calls = [
            OptionContract(
                strike=230.0,
                implied_volatility=0.32,
                open_interest=1000,
                volume=200,
            ),
            OptionContract(
                strike=235.0,
                implied_volatility=0.28,
                open_interest=3000,
                volume=800,
            ),
        ]
        weekly_puts = [
            OptionContract(
                strike=235.0,
                implied_volatility=0.30,
                open_interest=2000,
                volume=500,
            ),
            OptionContract(
                strike=240.0,
                implied_volatility=0.35,
                open_interest=1000,
                volume=100,
            ),
        ]
        monthly_calls = [
            OptionContract(
                strike=235.0,
                implied_volatility=0.24,
                open_interest=5000,
                volume=1000,
            ),
        ]
        monthly_puts = [
            OptionContract(
                strike=235.0,
                implied_volatility=0.26,
                open_interest=4000,
                volume=700,
            ),
        ]
        as_of = datetime(2026, 11, 28, 21, 0, tzinfo=timezone.utc)
        ref_date = date(2026, 11, 28)

        summary = compute_options_sentiment(
            "aapl",
            "https://finance.yahoo.com/quote/AAPL",
            weekly=(date(2026, 12, 4), weekly_calls, weekly_puts),
            monthly_30d=(date(2026, 12, 31), monthly_calls, monthly_puts),
            underlying_price=235.2,
            as_of=as_of,
            reference_date=ref_date,
        )

        self.assertIsNotNone(summary)
        assert summary is not None
        self.assertEqual(summary.ticker, "AAPL")
        self.assertEqual(summary.underlying_price, 235.2)
        self.assertEqual(summary.as_of, as_of)

        assert summary.weekly is not None
        self.assertEqual(summary.weekly.expiration_date, date(2026, 12, 4))
        self.assertEqual(summary.weekly.days_to_expiration, 6)
        self.assertAlmostEqual(summary.weekly.atm_implied_volatility or 0.0, 0.29)
        self.assertAlmostEqual(summary.weekly.put_call_oi_ratio or 0.0, 3000 / 4000)
        self.assertAlmostEqual(summary.weekly.put_call_volume_ratio or 0.0, 600 / 1000)
        self.assertEqual(summary.weekly.call_open_interest, 4000)
        self.assertEqual(summary.weekly.put_open_interest, 3000)
        self.assertEqual(summary.weekly.total_open_interest, 7000)
        self.assertEqual(summary.weekly.total_volume, 1600)

        assert summary.monthly_30d is not None
        self.assertEqual(summary.monthly_30d.expiration_date, date(2026, 12, 31))
        self.assertEqual(summary.monthly_30d.days_to_expiration, 33)
        self.assertAlmostEqual(summary.monthly_30d.atm_implied_volatility or 0.0, 0.25)
        self.assertAlmostEqual(summary.monthly_30d.put_call_oi_ratio or 0.0, 0.8)
        self.assertAlmostEqual(summary.monthly_30d.put_call_volume_ratio or 0.0, 0.7)

    def test_compute_options_sentiment_handles_empty_or_zero_denominators(self) -> None:
        self.assertIsNone(
            compute_options_sentiment(
                "AAPL",
                "https://finance.yahoo.com/quote/AAPL",
                weekly=(date(2026, 12, 4), [], []),
                monthly_30d=None,
                underlying_price=235.0,
            )
        )

        # Calls have zero OI/volume, puts have valid OI and tiny bogus IV.
        exp_summary = compute_options_expiration_summary(
            date(2026, 12, 18),
            [OptionContract(strike=235.0, implied_volatility=1e-6, open_interest=0, volume=0)],
            [OptionContract(strike=235.0, implied_volatility=math.nan, open_interest=500, volume=10)],
            underlying_price=None,
            reference_date=date(2026, 11, 28),
        )
        self.assertIsNotNone(exp_summary)
        assert exp_summary is not None
        self.assertEqual(exp_summary.days_to_expiration, 20)
        self.assertIsNone(exp_summary.atm_implied_volatility)
        self.assertIsNone(exp_summary.put_call_oi_ratio)
        self.assertIsNone(exp_summary.put_call_volume_ratio)
        self.assertEqual(exp_summary.total_open_interest, 500)


if __name__ == "__main__":
    unittest.main()
