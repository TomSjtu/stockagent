from __future__ import annotations

from functools import lru_cache

from stockagent.data.errors import NoDataError
from stockagent.market.models import MarketQuoteSnapshot


def fetch_market_quote(ticker: str) -> MarketQuoteSnapshot:
    """Fetch a normalized market quote snapshot from the process-local cache."""
    normalized_ticker = ticker.strip().upper()
    if not normalized_ticker:
        raise ValueError("ticker must be a non-empty string")
    return _fetch_market_quote_cached(normalized_ticker)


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
