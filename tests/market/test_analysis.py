from __future__ import annotations

import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from stockagent.data.errors import NoDataError, ProviderRateLimitError
from stockagent.market import MarketQuoteSnapshot, analysis


class MarketAnalysisTest(unittest.TestCase):
    def setUp(self) -> None:
        analysis._fetch_market_quote_cached.cache_clear()

    def tearDown(self) -> None:
        analysis._fetch_market_quote_cached.cache_clear()

    def test_fetch_market_quote_normalizes_ticker_and_caches_by_uppercase_symbol(
        self,
    ) -> None:
        snapshot = MarketQuoteSnapshot(
            ticker="AAPL",
            source_url="https://finance.yahoo.com/quote/AAPL",
            price=235.5,
            market_cap=3_550_000_000_000.0,
            currency="USD",
            as_of=datetime(2026, 11, 28, 21, 0, tzinfo=timezone.utc),
        )

        with patch("stockagent.data.providers.YahooMarketDataProvider") as provider_type:
            provider_type.return_value.fetch_quote.return_value = snapshot

            first = analysis.fetch_market_quote(" aapl ")
            second = analysis.fetch_market_quote("AAPL")

        self.assertIs(first, snapshot)
        self.assertIs(second, snapshot)
        provider_type.return_value.fetch_quote.assert_called_once_with("AAPL")

    def test_fetch_market_quote_rejects_blank_ticker(self) -> None:
        with self.assertRaisesRegex(ValueError, "non-empty"):
            analysis.fetch_market_quote("   ")

    def test_fetch_market_quote_raises_no_data_error_when_provider_returns_none(
        self,
    ) -> None:
        with patch("stockagent.data.providers.YahooMarketDataProvider") as provider_type:
            provider_type.return_value.fetch_quote.return_value = None

            with self.assertRaises(NoDataError) as raised:
                analysis.fetch_market_quote("empty")

        self.assertEqual(raised.exception.ticker, "EMPTY")
        self.assertEqual(raised.exception.provider, "yahoo")

    def test_fetch_market_quote_propagates_provider_errors(self) -> None:
        error = ProviderRateLimitError("Rate limited for 'NVDA' from yahoo: 429")
        with patch("stockagent.data.providers.YahooMarketDataProvider") as provider_type:
            provider_type.return_value.fetch_quote.side_effect = error

            with self.assertRaises(ProviderRateLimitError) as raised:
                analysis.fetch_market_quote("nvda")

        self.assertIs(raised.exception, error)


if __name__ == "__main__":
    unittest.main()
