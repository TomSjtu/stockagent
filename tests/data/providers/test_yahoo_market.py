from __future__ import annotations

import math
import unittest
from datetime import datetime, timezone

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


if __name__ == "__main__":
    unittest.main()
