from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache

from stockagent.data.errors import NoDataError
from stockagent.market.metrics import compute_price_volume_summary
from stockagent.market.models import (
    ConsensusEstimate,
    MarketQuoteSnapshot,
    OptionsSentimentSummary,
    PeerValuation,
    PriceVolumeSummary,
)


def fetch_market_quote(ticker: str) -> MarketQuoteSnapshot:
    """Fetch a normalized market quote snapshot from the process-local cache."""
    normalized_ticker = _normalize_ticker(ticker)
    return _fetch_market_quote_cached(normalized_ticker)


def fetch_peer_valuation(
    tickers: Sequence[str],
) -> tuple[PeerValuation, ...]:
    """Fetch comparable peer valuations from the process-local cache."""
    normalized_tickers = _normalize_tickers(tickers)
    return _fetch_peer_valuation_cached(normalized_tickers)


def analyze_price_volume(ticker: str) -> PriceVolumeSummary:
    """Fetch daily OHLCV history and compute pure-Python price/volume metrics."""
    normalized_ticker = _normalize_ticker(ticker)
    return _analyze_price_volume_cached(normalized_ticker)


def fetch_consensus_estimates(ticker: str) -> ConsensusEstimate:
    """Fetch Wall Street consensus estimates from the process-local cache."""
    normalized_ticker = _normalize_ticker(ticker)
    return _fetch_consensus_estimates_cached(normalized_ticker)


def fetch_options_sentiment(ticker: str) -> OptionsSentimentSummary | None:
    """Fetch near-term US options sentiment summary (or None when unavailable)."""
    normalized_ticker = _normalize_ticker(ticker)
    return _fetch_options_sentiment_cached(normalized_ticker)


@lru_cache(maxsize=32)
def _fetch_market_quote_cached(normalized_ticker: str) -> MarketQuoteSnapshot:
    """Fetch one normalized ticker quote through the process-local provider cache."""
    from stockagent.data.providers import YahooMarketDataProvider

    provider = YahooMarketDataProvider()
    quote = provider.fetch_quote(normalized_ticker)
    if quote is None:
        raise NoDataError(
            ticker=normalized_ticker,
            provider="yahoo",
            detail="provider returned no market quote",
        )
    return quote


@lru_cache(maxsize=32)
def _fetch_peer_valuation_cached(
    normalized_tickers: tuple[str, ...],
) -> tuple[PeerValuation, ...]:
    """Fetch comparable peer valuations through the process-local provider cache."""
    from stockagent.data.providers import YahooMarketDataProvider

    provider = YahooMarketDataProvider()
    return tuple(provider.fetch_peer_quotes(normalized_tickers))


@lru_cache(maxsize=32)
def _analyze_price_volume_cached(normalized_ticker: str) -> PriceVolumeSummary:
    """Fetch daily bars and compute pure-Python summary through the process-local cache."""
    from stockagent.data.providers import YahooMarketDataProvider

    provider = YahooMarketDataProvider()
    bars = provider.fetch_price_history(normalized_ticker)
    return compute_price_volume_summary(normalized_ticker, bars)


@lru_cache(maxsize=32)
def _fetch_consensus_estimates_cached(
    normalized_ticker: str,
) -> ConsensusEstimate:
    """Fetch Wall Street consensus estimates through the process-local provider cache."""
    from stockagent.data.providers import YahooMarketDataProvider

    provider = YahooMarketDataProvider()
    consensus = provider.fetch_consensus(normalized_ticker)
    if consensus is None:
        raise NoDataError(
            ticker=normalized_ticker,
            provider="yahoo",
            detail="provider returned no consensus estimate",
        )
    return consensus


@lru_cache(maxsize=32)
def _fetch_options_sentiment_cached(
    normalized_ticker: str,
) -> OptionsSentimentSummary | None:
    """Fetch near-term options sentiment summary through the process-local cache."""
    from stockagent.data.providers import YahooMarketDataProvider

    provider = YahooMarketDataProvider()
    return provider.fetch_options_summary(normalized_ticker)


def _normalize_ticker(ticker: str) -> str:
    normalized = ticker.strip().upper()
    if not normalized:
        raise ValueError("ticker must be a non-empty string")
    return normalized


def _normalize_tickers(tickers: Sequence[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    normalized: list[str] = []
    for raw_ticker in tickers:
        if not isinstance(raw_ticker, str):
            continue
        cleaned = raw_ticker.strip().upper()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        normalized.append(cleaned)
    if not normalized:
        raise ValueError("tickers must contain at least one non-empty ticker")
    return tuple(normalized)
