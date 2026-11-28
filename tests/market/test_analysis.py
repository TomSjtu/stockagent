from __future__ import annotations

import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

from stockagent.data.errors import NoDataError, ProviderRateLimitError
from stockagent.market import (
    ConsensusEstimate,
    MarketQuoteSnapshot,
    OhlcvBar,
    OptionsExpirationSummary,
    OptionsSentimentSummary,
    PeerValuation,
    analysis,
)


class MarketAnalysisTest(unittest.TestCase):
    def setUp(self) -> None:
        self._clear_caches()

    def tearDown(self) -> None:
        self._clear_caches()

    @staticmethod
    def _clear_caches() -> None:
        analysis._fetch_market_quote_cached.cache_clear()
        analysis._fetch_peer_valuation_cached.cache_clear()
        analysis._analyze_price_volume_cached.cache_clear()
        analysis._fetch_consensus_estimates_cached.cache_clear()
        analysis._fetch_options_sentiment_cached.cache_clear()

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

    def test_fetch_peer_valuation_normalizes_deduplicates_and_caches(self) -> None:
        peers = [
            PeerValuation(
                ticker="MSFT",
                source_url="https://finance.yahoo.com/quote/MSFT",
                market_cap=3_100_000_000_000.0,
            ),
            PeerValuation(
                ticker="GOOGL",
                source_url="https://finance.yahoo.com/quote/GOOGL",
                market_cap=2_200_000_000_000.0,
            ),
        ]

        with patch("stockagent.data.providers.YahooMarketDataProvider") as provider_type:
            provider_type.return_value.fetch_peer_quotes.return_value = peers

            first = analysis.fetch_peer_valuation([" msft ", "googl", "MSFT"])
            second = analysis.fetch_peer_valuation(["MSFT", "GOOGL"])

        self.assertEqual(first, tuple(peers))
        self.assertIs(first, second)
        provider_type.return_value.fetch_peer_quotes.assert_called_once_with(
            ("MSFT", "GOOGL")
        )

    def test_analyze_price_volume_computes_pure_summary_and_caches(self) -> None:
        bars = [
            OhlcvBar(trade_date=date(2026, 10, 1), close=100.0, volume=1_000_000),
            OhlcvBar(trade_date=date(2026, 11, 1), close=120.0, volume=1_200_000),
        ]

        with patch("stockagent.data.providers.YahooMarketDataProvider") as provider_type:
            provider_type.return_value.fetch_price_history.return_value = bars

            first = analysis.analyze_price_volume(" aapl ")
            second = analysis.analyze_price_volume("AAPL")

        self.assertIs(first, second)
        self.assertEqual(first.ticker, "AAPL")
        self.assertAlmostEqual(first.return_1m or 0.0, 0.2)
        provider_type.return_value.fetch_price_history.assert_called_once_with("AAPL")

    def test_fetch_consensus_estimates_caches_and_raises_on_none(self) -> None:
        consensus = ConsensusEstimate(
            ticker="AAPL",
            source_url="https://finance.yahoo.com/quote/AAPL",
            forward_pe=28.4,
            target_mean_price=255.0,
        )

        with patch("stockagent.data.providers.YahooMarketDataProvider") as provider_type:
            provider_type.return_value.fetch_consensus.return_value = consensus

            first = analysis.fetch_consensus_estimates(" aapl ")
            second = analysis.fetch_consensus_estimates("AAPL")

        self.assertIs(first, consensus)
        self.assertIs(second, consensus)
        provider_type.return_value.fetch_consensus.assert_called_once_with("AAPL")

        self._clear_caches()
        with patch("stockagent.data.providers.YahooMarketDataProvider") as provider_type:
            provider_type.return_value.fetch_consensus.return_value = None
            with self.assertRaises(NoDataError):
                analysis.fetch_consensus_estimates("EMPTY")

    def test_fetch_options_sentiment_caches_summary_and_none(self) -> None:
        summary = OptionsSentimentSummary(
            ticker="AAPL",
            source_url="https://finance.yahoo.com/quote/AAPL",
            weekly=OptionsExpirationSummary(
                expiration_date=date(2026, 12, 4),
                days_to_expiration=6,
                atm_implied_volatility=0.28,
                put_call_oi_ratio=0.9,
            ),
            monthly_30d=OptionsExpirationSummary(
                expiration_date=date(2026, 12, 31),
                days_to_expiration=33,
                atm_implied_volatility=0.25,
                put_call_oi_ratio=0.8,
            ),
        )

        with patch("stockagent.data.providers.YahooMarketDataProvider") as provider_type:
            provider_type.return_value.fetch_options_summary.return_value = summary

            first = analysis.fetch_options_sentiment(" aapl ")
            second = analysis.fetch_options_sentiment("AAPL")

        self.assertIs(first, summary)
        self.assertIs(second, summary)
        provider_type.return_value.fetch_options_summary.assert_called_once_with("AAPL")

        with patch("stockagent.data.providers.YahooMarketDataProvider") as provider_type:
            provider_type.return_value.fetch_options_summary.return_value = None

            none_first = analysis.fetch_options_sentiment("BRKA")
            none_second = analysis.fetch_options_sentiment("brka")

        self.assertIsNone(none_first)
        self.assertIsNone(none_second)
        provider_type.return_value.fetch_options_summary.assert_called_once_with("BRKA")


if __name__ == "__main__":
    unittest.main()
