from __future__ import annotations

import math
import unittest
from datetime import date, datetime, timezone

from stockagent.data.errors import (
    NoDataError,
    ProviderRateLimitError,
    ProviderResponseError,
)
from stockagent.data.providers import MarketDataProvider, YahooMarketDataProvider


class _FakeHttpResponse:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code


class _FakeHttpError(Exception):
    def __init__(self, status_code: int, message: str = "http error") -> None:
        super().__init__(message)
        self.response = _FakeHttpResponse(status_code)


class YFRateLimitError(Exception):
    pass


class YahooMarketDataProviderTest(unittest.TestCase):
    def test_fetch_quote_normalizes_full_payload(self) -> None:
        raw_payload = {
            "regularMarketPrice": 235.5,
            "marketCap": 3_550_000_000_000,
            "currency": "usd",
            "regularMarketTime": 1_764_352_800,
            "exchange": "NMS",
            "regularMarketVolume": 48_123_456,
            "fiftyTwoWeekHigh": 250.0,
            "fiftyTwoWeekLow": 164.08,
            "beta": 1.24,
            "trailingPE": 33.8,
            "forwardPE": 28.4,
            "priceToBook": 51.2,
            "enterpriseToEbitda": 25.1,
        }
        seen_tickers: list[str] = []

        def fetcher(ticker: str) -> dict[str, object]:
            seen_tickers.append(ticker)
            return raw_payload

        provider: MarketDataProvider = YahooMarketDataProvider(quote_fetcher=fetcher)
        quote = provider.fetch_quote(" aapl ")

        self.assertEqual(seen_tickers, ["AAPL"])
        self.assertEqual(quote.ticker, "AAPL")
        self.assertEqual(quote.source_url, "https://finance.yahoo.com/quote/AAPL")
        self.assertEqual(quote.price, 235.5)
        self.assertEqual(quote.market_cap, 3_550_000_000_000.0)
        self.assertEqual(quote.currency, "USD")
        self.assertEqual(
            quote.as_of,
            datetime.fromtimestamp(1_764_352_800, tz=timezone.utc),
        )
        self.assertIsNotNone(quote.as_of.tzinfo)
        self.assertEqual(quote.exchange, "NMS")
        self.assertEqual(quote.regular_market_volume, 48_123_456)
        self.assertEqual(quote.fifty_two_week_high, 250.0)
        self.assertEqual(quote.fifty_two_week_low, 164.08)
        self.assertEqual(quote.beta, 1.24)
        self.assertEqual(quote.trailing_pe, 33.8)
        self.assertEqual(quote.forward_pe, 28.4)
        self.assertEqual(quote.price_to_book, 51.2)
        self.assertEqual(quote.enterprise_to_ebitda, 25.1)

    def test_fetch_quote_preserves_missing_and_sanitizes_invalid_values(self) -> None:
        raw_payload = {
            "regularMarketPrice": math.nan,
            "currentPrice": 180.25,
            "marketCap": -100.0,
            "currency": "  ",
            "regularMarketTime": None,
            "regularMarketVolume": -10,
            "fiftyTwoWeekHigh": math.inf,
            "fiftyTwoWeekLow": 0.0,
            "beta": math.nan,
            "trailingPE": -math.inf,
            "forwardPE": "not-a-number",
            "priceToBook": True,
            "enterpriseToEbitda": None,
        }
        provider = YahooMarketDataProvider(quote_fetcher=lambda _ticker: raw_payload)

        quote = provider.fetch_quote("BRK-B")

        self.assertEqual(quote.ticker, "BRK-B")
        self.assertEqual(quote.source_url, "https://finance.yahoo.com/quote/BRK-B")
        self.assertEqual(quote.price, 180.25)
        self.assertIsNone(quote.market_cap)
        self.assertIsNone(quote.currency)
        self.assertIsNone(quote.as_of)
        self.assertIsNone(quote.exchange)
        self.assertIsNone(quote.regular_market_volume)
        self.assertIsNone(quote.fifty_two_week_high)
        self.assertIsNone(quote.fifty_two_week_low)
        self.assertIsNone(quote.beta)
        self.assertIsNone(quote.trailing_pe)
        self.assertIsNone(quote.forward_pe)
        self.assertIsNone(quote.price_to_book)
        self.assertIsNone(quote.enterprise_to_ebitda)

    def test_fetch_quote_normalizes_iso_and_naive_datetime_to_utc(self) -> None:
        iso_provider = YahooMarketDataProvider(
            quote_fetcher=lambda _ticker: {
                "regularMarketPrice": 100.0,
                "regularMarketTime": "2026-11-28T16:00:00Z",
            }
        )
        naive_provider = YahooMarketDataProvider(
            quote_fetcher=lambda _ticker: {
                "regularMarketPrice": 100.0,
                "regularMarketTime": datetime(2026, 11, 28, 16, 0, 0),
            }
        )

        iso_quote = iso_provider.fetch_quote("MSFT")
        naive_quote = naive_provider.fetch_quote("MSFT")

        expected = datetime(2026, 11, 28, 16, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(iso_quote.as_of, expected)
        self.assertEqual(naive_quote.as_of, expected)

    def test_fetch_quote_raises_no_data_for_empty_or_unusable_payloads(self) -> None:
        cases = [
            None,
            {},
            {"regularMarketPrice": 0, "marketCap": -5},
            {"regularMarketPrice": math.nan, "marketCap": math.inf},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                provider = YahooMarketDataProvider(quote_fetcher=lambda _t, p=payload: p)
                with self.assertRaises(NoDataError) as raised:
                    provider.fetch_quote("NVDA")
                self.assertEqual(raised.exception.ticker, "NVDA")
                self.assertEqual(raised.exception.provider, "yahoo")

    def test_fetch_quote_rejects_blank_ticker(self) -> None:
        provider = YahooMarketDataProvider(quote_fetcher=lambda _ticker: {})

        with self.assertRaisesRegex(ValueError, "non-empty"):
            provider.fetch_quote("   ")

    def test_fetch_quote_maps_rate_limit_errors(self) -> None:
        errors = [
            YFRateLimitError("Too Many Requests"),
            _FakeHttpError(429, "HTTP 429"),
            RuntimeError("rate limit exceeded"),
        ]
        for exc in errors:
            with self.subTest(exc=type(exc).__name__):
                def failing_fetcher(_ticker: str, error: Exception = exc) -> dict[str, object]:
                    raise error

                provider = YahooMarketDataProvider(quote_fetcher=failing_fetcher)
                with self.assertRaises(ProviderRateLimitError):
                    provider.fetch_quote("AAPL")

    def test_fetch_quote_wraps_unexpected_errors_and_non_mapping_as_response_error(
        self,
    ) -> None:
        def failing_fetcher(_ticker: str) -> dict[str, object]:
            raise RuntimeError("socket reset")

        provider = YahooMarketDataProvider(quote_fetcher=failing_fetcher)
        with self.assertRaises(ProviderResponseError) as raised:
            provider.fetch_quote("AAPL")
        self.assertEqual(raised.exception.ticker, "AAPL")
        self.assertEqual(raised.exception.provider, "yahoo")
        self.assertIn("socket reset", str(raised.exception))

        bad_shape_provider = YahooMarketDataProvider(
            quote_fetcher=lambda _ticker: ["not", "a", "mapping"]  # type: ignore[arg-type, return-value]
        )
        with self.assertRaises(ProviderResponseError):
            bad_shape_provider.fetch_quote("AAPL")

    def test_fetch_peer_quotes_normalizes_peers_and_degrades_single_failure(
        self,
    ) -> None:
        payloads = {
            "MSFT": {
                "shortName": "Microsoft Corporation",
                "currency": "usd",
                "marketCap": 3_100_000_000_000,
                "trailingPE": 34.2,
                "forwardPE": 29.5,
                "priceToBook": 11.4,
                "priceToSalesTrailing12Months": 12.6,
                "enterpriseToEbitda": 23.1,
                "regularMarketTime": 1_764_352_800,
            },
            "GOOGL": {
                "longName": "Alphabet Inc.",
                "currency": "USD",
                "marketCap": 2_200_000_000_000,
                "trailingPE": 22.8,
                "forwardPE": 19.7,
                "priceToBook": 6.8,
                "priceToSalesTrailing12Months": 6.4,
                "enterpriseToEbitda": 15.2,
            },
        }
        seen_tickers: list[str] = []

        def fetcher(ticker: str) -> dict[str, object]:
            seen_tickers.append(ticker)
            if ticker == "BADTICKER":
                raise RuntimeError("404 not found")
            return payloads[ticker]

        provider = YahooMarketDataProvider(quote_fetcher=fetcher)
        results = provider.fetch_peer_quotes(
            [" msft ", "BADTICKER", "MSFT", " ", "googl"]
        )

        self.assertEqual(seen_tickers, ["MSFT", "BADTICKER", "GOOGL"])
        self.assertEqual([item.ticker for item in results], ["MSFT", "BADTICKER", "GOOGL"])
        self.assertTrue(results[0].is_available)
        self.assertEqual(results[0].company_name, "Microsoft Corporation")
        self.assertEqual(results[0].price_to_sales, 12.6)
        self.assertFalse(results[1].is_available)
        self.assertIn("404 not found", results[1].error or "")
        self.assertIsNone(results[1].market_cap)
        self.assertTrue(results[2].is_available)
        self.assertEqual(results[2].company_name, "Alphabet Inc.")

    def test_fetch_peer_quotes_rejects_empty_ticker_list(self) -> None:
        provider = YahooMarketDataProvider(quote_fetcher=lambda _ticker: {})
        with self.assertRaisesRegex(ValueError, "non-empty"):
            provider.fetch_peer_quotes(["", "   "])

    def test_fetch_price_history_normalizes_and_sorts_bars(self) -> None:
        raw_rows = [
            {
                "date": "2026-11-26",
                "open": 232.0,
                "high": 236.0,
                "low": 231.0,
                "close": 235.5,
                "volume": 40_000_000,
            },
            {
                "date": "2026-11-25",
                "open": 230.0,
                "high": 233.0,
                "low": 229.0,
                "close": 231.5,
                "volume": 35_000_000,
            },
            {
                "date": "2026-11-24",
                "close": math.nan,
                "volume": 100,
            },
        ]

        provider = YahooMarketDataProvider(
            quote_fetcher=lambda _t: {},
            history_fetcher=lambda _t, _p: raw_rows,
        )
        bars = provider.fetch_price_history("aapl")

        self.assertEqual(len(bars), 2)
        self.assertEqual(bars[0].trade_date, date(2026, 11, 25))
        self.assertEqual(bars[1].trade_date, date(2026, 11, 26))
        self.assertEqual(bars[1].close, 235.5)

    def test_fetch_price_history_maps_empty_and_rate_limit_errors(self) -> None:
        empty_provider = YahooMarketDataProvider(
            quote_fetcher=lambda _t: {},
            history_fetcher=lambda _t, _p: [],
        )
        with self.assertRaises(NoDataError):
            empty_provider.fetch_price_history("AAPL")

        rate_limited_provider = YahooMarketDataProvider(
            quote_fetcher=lambda _t: {},
            history_fetcher=lambda _t, _p: (_ for _ in ()).throw(
                YFRateLimitError("Too Many Requests")
            ),
        )
        with self.assertRaises(ProviderRateLimitError):
            rate_limited_provider.fetch_price_history("AAPL")

    def test_fetch_consensus_normalizes_estimates_and_degrades_rating_breakdown(
        self,
    ) -> None:
        raw_info = {
            "currency": "usd",
            "regularMarketTime": 1_764_352_800,
            "forwardPE": 28.4,
            "targetMeanPrice": 255.0,
            "targetMedianPrice": 258.0,
            "targetHighPrice": 290.0,
            "targetLowPrice": 210.0,
            "numberOfAnalystOpinions": 38,
            "recommendationMean": 2.1,
            "recommendationKey": "buy",
        }
        provider = YahooMarketDataProvider(
            quote_fetcher=lambda _t: raw_info,
            recommendations_fetcher=lambda _t: {
                "strongBuy": 12,
                "buy": 18,
                "hold": 6,
                "sell": 2,
                "strongSell": 0,
            },
        )
        consensus = provider.fetch_consensus("aapl")

        self.assertEqual(consensus.ticker, "AAPL")
        self.assertEqual(consensus.currency, "USD")
        self.assertEqual(consensus.forward_pe, 28.4)
        self.assertEqual(consensus.target_mean_price, 255.0)
        self.assertEqual(consensus.target_low_price, 210.0)
        self.assertEqual(consensus.target_high_price, 290.0)
        self.assertEqual(consensus.analyst_count, 38)
        self.assertEqual(consensus.recommendation_key, "buy")
        self.assertIsNotNone(consensus.rating_distribution)
        assert consensus.rating_distribution is not None
        self.assertEqual(consensus.rating_distribution.total, 38)

        degraded_provider = YahooMarketDataProvider(
            quote_fetcher=lambda _t: raw_info,
            recommendations_fetcher=lambda _t: (_ for _ in ()).throw(
                RuntimeError("recommendations endpoint failed")
            ),
        )
        degraded = degraded_provider.fetch_consensus("AAPL")
        self.assertEqual(degraded.target_mean_price, 255.0)
        self.assertIsNone(degraded.rating_distribution)

    def test_fetch_options_summary_fetches_weekly_and_30d_skipping_0dte_and_dailies(
        self,
    ) -> None:
        requested_expirations: list[str] = []
        quote_calls = 0

        def quote_fetcher(_ticker: str) -> dict[str, object]:
            nonlocal quote_calls
            quote_calls += 1
            return {
                "regularMarketPrice": 235.5,
                "regularMarketTime": 1_764_352_800,
            }

        chains_by_expiration = {
            "2026-12-04": {
                "calls": [
                    {
                        "strike": 235.0,
                        "impliedVolatility": 0.28,
                        "openInterest": 2000,
                        "volume": 500,
                    }
                ],
                "puts": [
                    {
                        "strike": 235.0,
                        "impliedVolatility": 0.30,
                        "openInterest": 1500,
                        "volume": 300,
                    }
                ],
            },
            "2026-12-31": {
                "calls": [
                    {
                        "strike": 235.0,
                        "impliedVolatility": 0.24,
                        "openInterest": 4000,
                        "volume": 1000,
                    }
                ],
                "puts": [
                    {
                        "strike": 235.0,
                        "impliedVolatility": 0.26,
                        "openInterest": 3600,
                        "volume": 800,
                    }
                ],
            },
        }

        def chain_fetcher(_ticker: str, expiration: str) -> dict[str, object]:
            requested_expirations.append(expiration)
            return chains_by_expiration[expiration]

        provider = YahooMarketDataProvider(
            quote_fetcher=quote_fetcher,
            expirations_fetcher=lambda _t: (
                "2026-11-28",
                "2026-11-30",
                "2026-12-04",
                "2026-12-18",
                "2026-12-31",
                "2027-01-15",
            ),
            option_chain_fetcher=chain_fetcher,
            today_provider=lambda: date(2026, 11, 28),
        )
        summary = provider.fetch_options_summary("aapl")

        self.assertEqual(requested_expirations, ["2026-12-04", "2026-12-31"])
        self.assertEqual(quote_calls, 1)
        self.assertIsNotNone(summary)
        assert summary is not None
        self.assertEqual(summary.ticker, "AAPL")
        assert summary.weekly is not None
        self.assertEqual(summary.weekly.expiration_date, date(2026, 12, 4))
        self.assertEqual(summary.weekly.days_to_expiration, 6)
        self.assertAlmostEqual(summary.weekly.atm_implied_volatility or 0.0, 0.29)
        self.assertAlmostEqual(summary.weekly.put_call_oi_ratio or 0.0, 0.75)
        self.assertAlmostEqual(summary.weekly.put_call_volume_ratio or 0.0, 0.6)
        assert summary.monthly_30d is not None
        self.assertEqual(summary.monthly_30d.expiration_date, date(2026, 12, 31))
        self.assertEqual(summary.monthly_30d.days_to_expiration, 33)
        self.assertAlmostEqual(summary.monthly_30d.atm_implied_volatility or 0.0, 0.25)
        self.assertAlmostEqual(summary.monthly_30d.put_call_oi_ratio or 0.0, 0.9)
        self.assertAlmostEqual(summary.monthly_30d.put_call_volume_ratio or 0.0, 0.8)

    def test_fetch_options_summary_degrades_single_tenor_independently(self) -> None:
        def partial_chain(_ticker: str, expiration: str) -> dict[str, object]:
            if expiration == "2026-12-04":
                raise RuntimeError("weekly chain temporarily unavailable")
            return {
                "calls": [
                    {
                        "strike": 100.0,
                        "impliedVolatility": 0.22,
                        "openInterest": 1000,
                        "volume": 200,
                    }
                ],
                "puts": [
                    {
                        "strike": 100.0,
                        "impliedVolatility": 0.24,
                        "openInterest": 1100,
                        "volume": 250,
                    }
                ],
            }

        provider = YahooMarketDataProvider(
            quote_fetcher=lambda _t: {"regularMarketPrice": 100.0},
            expirations_fetcher=lambda _t: ("2026-12-04", "2026-12-31"),
            option_chain_fetcher=partial_chain,
            today_provider=lambda: date(2026, 11, 28),
        )
        summary = provider.fetch_options_summary("MSFT")

        self.assertIsNotNone(summary)
        assert summary is not None
        self.assertIsNone(summary.weekly)
        assert summary.monthly_30d is not None
        self.assertEqual(summary.monthly_30d.expiration_date, date(2026, 12, 31))
        self.assertAlmostEqual(summary.monthly_30d.atm_implied_volatility or 0.0, 0.23)

    def test_fetch_options_summary_gracefully_returns_none_when_unavailable(
        self,
    ) -> None:
        chain_called = False

        def unexpected_chain(_ticker: str, _expiration: str) -> dict[str, object]:
            nonlocal chain_called
            chain_called = True
            return {}

        # No expirations at all
        no_options = YahooMarketDataProvider(
            quote_fetcher=lambda _t: {"regularMarketPrice": 100.0},
            expirations_fetcher=lambda _t: (),
            option_chain_fetcher=unexpected_chain,
            today_provider=lambda: date(2026, 11, 28),
        )
        self.assertIsNone(no_options.fetch_options_summary("BRKA"))
        self.assertFalse(chain_called)

        # Only 0DTE expiration
        zero_dte_only = YahooMarketDataProvider(
            quote_fetcher=lambda _t: {"regularMarketPrice": 100.0},
            expirations_fetcher=lambda _t: ("2026-11-28",),
            option_chain_fetcher=unexpected_chain,
            today_provider=lambda: date(2026, 11, 28),
        )
        self.assertIsNone(zero_dte_only.fetch_options_summary("BRKA"))
        self.assertFalse(chain_called)

        # Options endpoint error degrades to None
        error_options = YahooMarketDataProvider(
            quote_fetcher=lambda _t: {"regularMarketPrice": 100.0},
            expirations_fetcher=lambda _t: (_ for _ in ()).throw(
                RuntimeError("options unsupported")
            ),
            today_provider=lambda: date(2026, 11, 28),
        )
        self.assertIsNone(error_options.fetch_options_summary("0700.HK"))

        # Empty chain degrades to None
        empty_chain = YahooMarketDataProvider(
            quote_fetcher=lambda _t: {"regularMarketPrice": 100.0},
            expirations_fetcher=lambda _t: ("2026-12-18",),
            option_chain_fetcher=lambda _t, _e: {"calls": [], "puts": []},
            today_provider=lambda: date(2026, 11, 28),
        )
        self.assertIsNone(empty_chain.fetch_options_summary("SMALL"))


if __name__ == "__main__":
    unittest.main()
